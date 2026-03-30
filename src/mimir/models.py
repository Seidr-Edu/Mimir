from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CandidateSpec:
    label: str
    snapshot_relpath: str


@dataclass(frozen=True)
class Manifest:
    run_id: str
    mode: str
    baseline_label: str
    baseline_snapshot_relpath: str
    candidates: tuple[CandidateSpec, ...]


@dataclass(frozen=True)
class TypeInfo:
    fqn: str
    simple_name: str
    package_name: str
    kind: str
    visibility: str
    outer_type_fqn: str | None
    generics: tuple[tuple[str, str | None], ...]


@dataclass(frozen=True)
class FieldSig:
    owner_fqn: str
    name: str
    type: str
    visibility: str
    modifiers: tuple[str, ...]
    read_only: bool

    def without_owner(self) -> tuple[object, ...]:
        return (
            self.name,
            self.type,
            self.visibility,
            self.modifiers,
            self.read_only,
        )

    def shape(self) -> tuple[object, ...]:
        return (self.type, self.visibility, self.modifiers, self.read_only)


@dataclass(frozen=True)
class MethodSig:
    owner_fqn: str
    name: str
    parameter_types: tuple[str, ...]
    return_type: str
    visibility: str
    modifiers: tuple[str, ...]
    constructor: bool
    thrown_exceptions: tuple[str, ...]
    generic_arity: int

    def without_owner(self) -> tuple[object, ...]:
        return (
            self.name,
            self.parameter_types,
            self.return_type,
            self.visibility,
            self.modifiers,
            self.constructor,
            self.thrown_exceptions,
            self.generic_arity,
        )

    def match_key(self) -> tuple[object, ...]:
        return (self.name, self.parameter_types)

    def shape(self) -> tuple[object, ...]:
        return (
            self.parameter_types,
            self.return_type,
            self.visibility,
            self.modifiers,
            self.constructor,
            self.thrown_exceptions,
            self.generic_arity,
        )


@dataclass(frozen=True)
class RelationSig:
    kind: str
    from_type_fqn: str
    to_type_fqn: str
    from_member: str | None
    to_member: str | None
    label: str | None
    from_multiplicity: str | None
    to_multiplicity: str | None

    def exact_key(self) -> tuple[object, ...]:
        return (
            self.kind,
            self.from_type_fqn,
            self.to_type_fqn,
            self.from_member,
            self.to_member,
            self.label,
            self.from_multiplicity,
            self.to_multiplicity,
        )

    def base_key(self) -> tuple[object, ...]:
        return (
            self.kind,
            self.from_type_fqn,
            self.to_type_fqn,
            self.from_member,
            self.to_member,
        )


@dataclass
class SnapshotModel:
    schema_version: str
    model_name: str
    packages: tuple[str, ...]
    types: tuple[TypeInfo, ...]
    fields: frozenset[FieldSig]
    methods: frozenset[MethodSig]
    relations: frozenset[RelationSig]

    def __post_init__(self) -> None:
        self.types_by_fqn = {item.fqn: item for item in self.types}
        self.fields_by_owner = self._group_by_owner(self.fields)
        self.methods_by_owner = self._group_by_owner(self.methods)
        self.relation_counts_by_type = self._relation_counts()

    def _group_by_owner(self, items: frozenset[FieldSig] | frozenset[MethodSig]) -> dict[str, tuple[FieldSig | MethodSig, ...]]:
        grouped: dict[str, list[FieldSig | MethodSig]] = {}
        for item in items:
            grouped.setdefault(item.owner_fqn, []).append(item)
        return {
            owner: tuple(sorted(values, key=lambda value: repr(value)))
            for owner, values in grouped.items()
        }

    def _relation_counts(self) -> dict[str, Counter[str]]:
        grouped: dict[str, Counter[str]] = {}
        for relation in self.relations:
            grouped.setdefault(relation.from_type_fqn, Counter())[f"out:{relation.kind}"] += 1
            grouped.setdefault(relation.to_type_fqn, Counter())[f"in:{relation.kind}"] += 1
        return grouped


@dataclass(frozen=True)
class ServicePaths:
    run_dir: Path
    inputs_dir: Path
    outputs_dir: Path
    comparisons_dir: Path
    logs_dir: Path
    report_path: Path
    summary_path: Path
    aggregate_path: Path
    service_log_path: Path
