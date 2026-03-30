from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Iterable

from mimir.models import FieldSig, MethodSig, RelationSig, SnapshotModel, TypeInfo


@dataclass(frozen=True)
class TypeAlignment:
    baseline_fqn: str
    candidate_fqn: str
    score: float


def compare_snapshots(
    baseline: SnapshotModel,
    candidate: SnapshotModel,
    *,
    baseline_label: str,
    candidate_label: str,
) -> dict[str, object]:
    exact_components = _exact_components(baseline, candidate)
    exact_similarity = _weighted_score(
        exact_components,
        {
            "packages": 0.10,
            "types": 0.25,
            "fields": 0.15,
            "methods": 0.20,
            "relations": 0.30,
        },
    )
    alignments = _align_types(baseline, candidate)
    fuzzy_components = _fuzzy_components(baseline, candidate, alignments)
    fuzzy_similarity = _weighted_score(
        fuzzy_components,
        {
            "matched_type_coverage": 0.30,
            "field_preservation": 0.15,
            "method_preservation": 0.20,
            "relation_preservation": 0.25,
            "name_package_retention": 0.10,
        },
    )

    package_diff = _package_diff(baseline, candidate)
    type_diff = _type_diff(baseline, candidate, alignments)
    field_diff = _field_diff(baseline, candidate, alignments)
    method_diff = _method_diff(baseline, candidate, alignments)
    relation_diff = _relation_diff(baseline, candidate, alignments)
    diff_counts = {
        "missing_packages": len(package_diff["missing"]),
        "added_packages": len(package_diff["added"]),
        "missing_types": len(type_diff["missing"]),
        "added_types": len(type_diff["added"]),
        "likely_renamed_or_moved_types": len(type_diff["likely_renamed_or_moved"]),
        "missing_fields": len(field_diff["missing"]),
        "added_fields": len(field_diff["added"]),
        "changed_fields": len(field_diff["changed"]),
        "missing_methods": len(method_diff["missing"]),
        "added_methods": len(method_diff["added"]),
        "changed_methods": len(method_diff["changed"]),
        "missing_relations": len(relation_diff["missing"]),
        "added_relations": len(relation_diff["added"]),
        "changed_relations": len(relation_diff["changed"]),
    }
    top_mismatches = _top_mismatches(
        package_diff, type_diff, field_diff, method_diff, relation_diff
    )
    return {
        "schema_version": "uml_model_diff.v1",
        "baseline_label": baseline_label,
        "candidate_label": candidate_label,
        "exact_similarity": round(exact_similarity, 6),
        "fuzzy_similarity": round(fuzzy_similarity, 6),
        "component_scores": {
            "exact": {key: round(value, 6) for key, value in exact_components.items()},
            "fuzzy": {key: round(value, 6) for key, value in fuzzy_components.items()},
        },
        "diff_counts": diff_counts,
        "package_diff": package_diff,
        "type_diff": type_diff,
        "field_diff": field_diff,
        "method_diff": method_diff,
        "relation_diff": relation_diff,
        "top_mismatches": top_mismatches,
    }


def _exact_components(
    baseline: SnapshotModel, candidate: SnapshotModel
) -> dict[str, float]:
    baseline_types = {
        (item.fqn, item.kind, item.visibility, item.outer_type_fqn)
        for item in baseline.types
    }
    candidate_types = {
        (item.fqn, item.kind, item.visibility, item.outer_type_fqn)
        for item in candidate.types
    }
    baseline_fields = {item for item in baseline.fields}
    candidate_fields = {item for item in candidate.fields}
    baseline_methods = {item for item in baseline.methods}
    candidate_methods = {item for item in candidate.methods}
    baseline_relations = {item for item in baseline.relations}
    candidate_relations = {item for item in candidate.relations}
    return {
        "packages": _f1(set(baseline.packages), set(candidate.packages)),
        "types": _f1(baseline_types, candidate_types),
        "fields": _f1(baseline_fields, candidate_fields),
        "methods": _f1(baseline_methods, candidate_methods),
        "relations": _f1(baseline_relations, candidate_relations),
    }


def _align_types(
    baseline: SnapshotModel, candidate: SnapshotModel
) -> list[TypeAlignment]:
    scored_pairs: list[TypeAlignment] = []
    for baseline_type in baseline.types:
        for candidate_type in candidate.types:
            score = _type_match_score(baseline, candidate, baseline_type, candidate_type)
            if score >= 0.55:
                scored_pairs.append(
                    TypeAlignment(
                        baseline_fqn=baseline_type.fqn,
                        candidate_fqn=candidate_type.fqn,
                        score=score,
                    )
                )
    scored_pairs.sort(
        key=lambda item: (-item.score, item.baseline_fqn, item.candidate_fqn)
    )
    used_baseline: set[str] = set()
    used_candidate: set[str] = set()
    alignments: list[TypeAlignment] = []
    for alignment in scored_pairs:
        if alignment.baseline_fqn in used_baseline:
            continue
        if alignment.candidate_fqn in used_candidate:
            continue
        used_baseline.add(alignment.baseline_fqn)
        used_candidate.add(alignment.candidate_fqn)
        alignments.append(alignment)
    return alignments


def _type_match_score(
    baseline: SnapshotModel,
    candidate: SnapshotModel,
    baseline_type: TypeInfo,
    candidate_type: TypeInfo,
) -> float:
    field_shape_score = _f1(
        {item.shape() for item in baseline.fields_by_owner.get(baseline_type.fqn, ())},
        {item.shape() for item in candidate.fields_by_owner.get(candidate_type.fqn, ())},
    )
    method_shape_score = _f1(
        {item.shape() for item in baseline.methods_by_owner.get(baseline_type.fqn, ())},
        {item.shape() for item in candidate.methods_by_owner.get(candidate_type.fqn, ())},
    )
    relation_score = _counter_overlap(
        baseline.relation_counts_by_type.get(baseline_type.fqn, Counter()),
        candidate.relation_counts_by_type.get(candidate_type.fqn, Counter()),
    )
    return (
        (0.15 if baseline_type.kind == candidate_type.kind else 0.0)
        + 0.20 * _string_similarity(baseline_type.simple_name, candidate_type.simple_name)
        + 0.10 * _package_prefix_similarity(
            baseline_type.package_name, candidate_type.package_name
        )
        + 0.20 * field_shape_score
        + 0.25 * method_shape_score
        + 0.10 * relation_score
    )


def _fuzzy_components(
    baseline: SnapshotModel,
    candidate: SnapshotModel,
    alignments: list[TypeAlignment],
) -> dict[str, float]:
    matched_type_coverage = _coverage_score(
        len(alignments), len(baseline.types), len(candidate.types)
    )
    field_preservation = _preservation_score(
        baseline, candidate, alignments, item_kind="field"
    )
    method_preservation = _preservation_score(
        baseline, candidate, alignments, item_kind="method"
    )
    relation_preservation = _relation_preservation_score(
        baseline, candidate, alignments
    )
    if alignments:
        name_package_retention = sum(
            (
                0.6
                * _string_similarity(
                    baseline.types_by_fqn[item.baseline_fqn].simple_name,
                    candidate.types_by_fqn[item.candidate_fqn].simple_name,
                )
                + 0.4
                * _package_prefix_similarity(
                    baseline.types_by_fqn[item.baseline_fqn].package_name,
                    candidate.types_by_fqn[item.candidate_fqn].package_name,
                )
            )
            for item in alignments
        ) / len(alignments)
    else:
        name_package_retention = 1.0 if not baseline.types and not candidate.types else 0.0
    return {
        "matched_type_coverage": matched_type_coverage,
        "field_preservation": field_preservation,
        "method_preservation": method_preservation,
        "relation_preservation": relation_preservation,
        "name_package_retention": name_package_retention,
    }


def _preservation_score(
    baseline: SnapshotModel,
    candidate: SnapshotModel,
    alignments: list[TypeAlignment],
    *,
    item_kind: str,
) -> float:
    baseline_items: set[tuple[object, ...]] = set()
    candidate_items: set[tuple[object, ...]] = set()
    for alignment in alignments:
        baseline_owner = alignment.baseline_fqn
        candidate_owner = alignment.candidate_fqn
        if item_kind == "field":
            baseline_values = baseline.fields_by_owner.get(baseline_owner, ())
            candidate_values = candidate.fields_by_owner.get(candidate_owner, ())
        else:
            baseline_values = baseline.methods_by_owner.get(baseline_owner, ())
            candidate_values = candidate.methods_by_owner.get(candidate_owner, ())
        baseline_items.update((baseline_owner, *item.without_owner()) for item in baseline_values)
        candidate_items.update((baseline_owner, *item.without_owner()) for item in candidate_values)
    return _f1(baseline_items, candidate_items)


def _relation_preservation_score(
    baseline: SnapshotModel,
    candidate: SnapshotModel,
    alignments: list[TypeAlignment],
) -> float:
    candidate_to_baseline = {
        item.candidate_fqn: item.baseline_fqn for item in alignments
    }
    baseline_relations = {relation.exact_key() for relation in baseline.relations}
    candidate_relations = {
        _normalized_relation_key(relation, candidate_to_baseline)
        for relation in candidate.relations
    }
    return _f1(baseline_relations, candidate_relations)


def _normalized_relation_key(
    relation: RelationSig, candidate_to_baseline: dict[str, str]
) -> tuple[object, ...]:
    return (
        relation.kind,
        candidate_to_baseline.get(
            relation.from_type_fqn, f"candidate:{relation.from_type_fqn}"
        ),
        candidate_to_baseline.get(
            relation.to_type_fqn, f"candidate:{relation.to_type_fqn}"
        ),
        relation.from_member,
        relation.to_member,
        relation.label,
        relation.from_multiplicity,
        relation.to_multiplicity,
    )


def _package_diff(baseline: SnapshotModel, candidate: SnapshotModel) -> dict[str, list[str]]:
    baseline_packages = set(baseline.packages)
    candidate_packages = set(candidate.packages)
    return {
        "missing": sorted(baseline_packages - candidate_packages),
        "added": sorted(candidate_packages - baseline_packages),
    }


def _type_diff(
    baseline: SnapshotModel,
    candidate: SnapshotModel,
    alignments: list[TypeAlignment],
) -> dict[str, list[dict[str, object]]]:
    matched_baseline = {item.baseline_fqn for item in alignments}
    matched_candidate = {item.candidate_fqn for item in alignments}
    renamed_or_moved = []
    for alignment in alignments:
        if alignment.baseline_fqn == alignment.candidate_fqn:
            continue
        baseline_type = baseline.types_by_fqn[alignment.baseline_fqn]
        candidate_type = candidate.types_by_fqn[alignment.candidate_fqn]
        renamed_or_moved.append(
            {
                "baseline_fqn": baseline_type.fqn,
                "candidate_fqn": candidate_type.fqn,
                "match_score": round(alignment.score, 6),
                "renamed": baseline_type.simple_name != candidate_type.simple_name,
                "moved": baseline_type.package_name != candidate_type.package_name,
            }
        )
    return {
        "missing": [{"fqn": item.fqn} for item in baseline.types if item.fqn not in matched_baseline],
        "added": [{"fqn": item.fqn} for item in candidate.types if item.fqn not in matched_candidate],
        "likely_renamed_or_moved": renamed_or_moved,
    }


def _field_diff(
    baseline: SnapshotModel,
    candidate: SnapshotModel,
    alignments: list[TypeAlignment],
) -> dict[str, list[dict[str, object]]]:
    missing: list[dict[str, object]] = []
    added: list[dict[str, object]] = []
    changed: list[dict[str, object]] = []
    for alignment in alignments:
        baseline_fields = {
            item.name: item for item in baseline.fields_by_owner.get(alignment.baseline_fqn, ())
        }
        candidate_fields = {
            item.name: item for item in candidate.fields_by_owner.get(alignment.candidate_fqn, ())
        }
        shared_names = set(baseline_fields) & set(candidate_fields)
        changed_names = {
            name
            for name in shared_names
            if baseline_fields[name].without_owner() != candidate_fields[name].without_owner()
        }
        for name in sorted(changed_names):
            changed.append(
                {
                    "owner_fqn": alignment.baseline_fqn,
                    "name": name,
                    "baseline": _field_payload(baseline_fields[name]),
                    "candidate": _field_payload(candidate_fields[name]),
                }
            )
        for name, field in baseline_fields.items():
            if name not in candidate_fields:
                missing.append(_field_payload(field))
        for name, field in candidate_fields.items():
            if name not in baseline_fields:
                payload = _field_payload(field)
                payload["owner_fqn"] = alignment.baseline_fqn
                added.append(payload)
    return {
        "missing": missing,
        "added": added,
        "changed": changed,
    }


def _method_diff(
    baseline: SnapshotModel,
    candidate: SnapshotModel,
    alignments: list[TypeAlignment],
) -> dict[str, list[dict[str, object]]]:
    missing: list[dict[str, object]] = []
    added: list[dict[str, object]] = []
    changed: list[dict[str, object]] = []
    for alignment in alignments:
        baseline_methods = {
            item.match_key(): item
            for item in baseline.methods_by_owner.get(alignment.baseline_fqn, ())
        }
        candidate_methods = {
            item.match_key(): item
            for item in candidate.methods_by_owner.get(alignment.candidate_fqn, ())
        }
        shared_keys = set(baseline_methods) & set(candidate_methods)
        changed_keys = {
            key
            for key in shared_keys
            if baseline_methods[key].without_owner() != candidate_methods[key].without_owner()
        }
        for key in sorted(changed_keys):
            changed.append(
                {
                    "owner_fqn": alignment.baseline_fqn,
                    "name": key[0],
                    "baseline": _method_payload(baseline_methods[key]),
                    "candidate": _method_payload(candidate_methods[key]),
                }
            )
        for key, method in baseline_methods.items():
            if key not in candidate_methods:
                missing.append(_method_payload(method))
        for key, method in candidate_methods.items():
            if key not in baseline_methods:
                payload = _method_payload(method)
                payload["owner_fqn"] = alignment.baseline_fqn
                added.append(payload)
    return {
        "missing": missing,
        "added": added,
        "changed": changed,
    }


def _relation_diff(
    baseline: SnapshotModel,
    candidate: SnapshotModel,
    alignments: list[TypeAlignment],
) -> dict[str, list[dict[str, object]]]:
    candidate_to_baseline = {
        item.candidate_fqn: item.baseline_fqn for item in alignments
    }
    baseline_by_key = {relation.exact_key(): relation for relation in baseline.relations}
    candidate_normalized = {
        _normalized_relation_key(relation, candidate_to_baseline): relation
        for relation in candidate.relations
    }
    changed: list[dict[str, object]] = []
    missing: list[dict[str, object]] = []
    added: list[dict[str, object]] = []

    baseline_by_base = {relation.base_key(): relation for relation in baseline.relations}
    candidate_by_base = {
        _normalized_relation_base_key(relation, candidate_to_baseline): relation
        for relation in candidate.relations
    }
    for key in sorted(set(baseline_by_base) & set(candidate_by_base)):
        baseline_relation = baseline_by_base[key]
        candidate_relation = candidate_by_base[key]
        if baseline_relation.exact_key() != _normalized_relation_key(
            candidate_relation, candidate_to_baseline
        ):
            changed.append(
                {
                    "baseline": _relation_payload(baseline_relation),
                    "candidate": _relation_payload(candidate_relation),
                }
            )

    for key, relation in baseline_by_key.items():
        if key not in candidate_normalized:
            if relation.base_key() in candidate_by_base:
                continue
            missing.append(_relation_payload(relation))
    for normalized_key, relation in candidate_normalized.items():
        if normalized_key not in baseline_by_key:
            if _normalized_relation_base_key(relation, candidate_to_baseline) in baseline_by_base:
                continue
            added.append(_relation_payload(relation))
    return {
        "missing": missing,
        "added": added,
        "changed": changed,
    }


def _normalized_relation_base_key(
    relation: RelationSig, candidate_to_baseline: dict[str, str]
) -> tuple[object, ...]:
    return (
        relation.kind,
        candidate_to_baseline.get(
            relation.from_type_fqn, f"candidate:{relation.from_type_fqn}"
        ),
        candidate_to_baseline.get(
            relation.to_type_fqn, f"candidate:{relation.to_type_fqn}"
        ),
        relation.from_member,
        relation.to_member,
    )


def _top_mismatches(
    package_diff: dict[str, list[str]],
    type_diff: dict[str, list[dict[str, object]]],
    field_diff: dict[str, list[dict[str, object]]],
    method_diff: dict[str, list[dict[str, object]]],
    relation_diff: dict[str, list[dict[str, object]]],
) -> list[dict[str, object]]:
    mismatches: list[dict[str, object]] = []
    for package_name in package_diff["missing"]:
        mismatches.append({"category": "package", "severity": 0.35, "detail": f"Missing package {package_name}"})
    for item in type_diff["missing"]:
        mismatches.append({"category": "type", "severity": 1.0, "detail": f"Missing type {item['fqn']}"})
    for item in type_diff["added"]:
        mismatches.append({"category": "type", "severity": 0.9, "detail": f"Added type {item['fqn']}"})
    for item in type_diff["likely_renamed_or_moved"]:
        mismatches.append(
            {
                "category": "type",
                "severity": round(1.0 - float(item["match_score"]), 6),
                "detail": f"Likely moved or renamed {item['baseline_fqn']} -> {item['candidate_fqn']}",
            }
        )
    for item in relation_diff["missing"]:
        mismatches.append(
            {
                "category": "relation",
                "severity": 0.8,
                "detail": f"Missing relation {item['from_type_fqn']} -> {item['to_type_fqn']} ({item['kind']})",
            }
        )
    for item in method_diff["changed"]:
        mismatches.append(
            {
                "category": "method",
                "severity": 0.65,
                "detail": f"Changed method {item['owner_fqn']}::{item['name']}",
            }
        )
    for item in field_diff["changed"]:
        mismatches.append(
            {
                "category": "field",
                "severity": 0.55,
                "detail": f"Changed field {item['owner_fqn']}::{item['name']}",
            }
        )
    mismatches.sort(key=lambda item: (-float(item["severity"]), str(item["detail"])))
    return mismatches[:20]


def _field_payload(field: FieldSig) -> dict[str, object]:
    return {
        "owner_fqn": field.owner_fqn,
        "name": field.name,
        "type": field.type,
        "visibility": field.visibility,
        "modifiers": list(field.modifiers),
        "read_only": field.read_only,
    }


def _method_payload(method: MethodSig) -> dict[str, object]:
    return {
        "owner_fqn": method.owner_fqn,
        "name": method.name,
        "parameter_types": list(method.parameter_types),
        "return_type": method.return_type,
        "visibility": method.visibility,
        "modifiers": list(method.modifiers),
        "constructor": method.constructor,
        "thrown_exceptions": list(method.thrown_exceptions),
        "generic_arity": method.generic_arity,
    }


def _relation_payload(relation: RelationSig) -> dict[str, object]:
    return {
        "kind": relation.kind,
        "from_type_fqn": relation.from_type_fqn,
        "to_type_fqn": relation.to_type_fqn,
        "from_member": relation.from_member,
        "to_member": relation.to_member,
        "label": relation.label,
        "from_multiplicity": relation.from_multiplicity,
        "to_multiplicity": relation.to_multiplicity,
    }


def _weighted_score(
    components: dict[str, float], weights: dict[str, float]
) -> float:
    return sum(components[name] * weight for name, weight in weights.items())


def _f1(left: Iterable[object], right: Iterable[object]) -> float:
    left_set = set(left)
    right_set = set(right)
    if not left_set and not right_set:
        return 1.0
    intersection = len(left_set & right_set)
    denominator = len(left_set) + len(right_set)
    if denominator == 0:
        return 1.0
    return (2.0 * intersection) / denominator


def _counter_overlap(left: Counter[str], right: Counter[str]) -> float:
    if not left and not right:
        return 1.0
    keys = set(left) | set(right)
    overlap = sum(min(left.get(key, 0), right.get(key, 0)) for key in keys)
    total = sum(left.values()) + sum(right.values())
    if total == 0:
        return 1.0
    return (2.0 * overlap) / total


def _string_similarity(left: str, right: str) -> float:
    if left == right:
        return 1.0
    return SequenceMatcher(a=left, b=right).ratio()


def _package_prefix_similarity(left: str, right: str) -> float:
    left_parts = [part for part in left.split(".") if part]
    right_parts = [part for part in right.split(".") if part]
    if not left_parts and not right_parts:
        return 1.0
    common = 0
    for left_part, right_part in zip(left_parts, right_parts):
        if left_part != right_part:
            break
        common += 1
    return common / max(len(left_parts), len(right_parts), 1)


def _coverage_score(matches: int, baseline_total: int, candidate_total: int) -> float:
    denominator = baseline_total + candidate_total
    if denominator == 0:
        return 1.0
    return (2.0 * matches) / denominator
