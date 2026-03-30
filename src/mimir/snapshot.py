from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from mimir.models import FieldSig, MethodSig, RelationSig, SnapshotModel, TypeInfo


class SnapshotError(ValueError):
    """Raised when a UML snapshot is invalid."""


def load_snapshot(path: Path) -> SnapshotModel:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SnapshotError(f"Snapshot file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise SnapshotError(f"Invalid snapshot JSON: {path} ({exc})") from exc

    if not isinstance(loaded, Mapping):
        raise SnapshotError(f"Snapshot root must be a JSON object: {path}")

    schema_version = _require_str(loaded, "schema_version")
    if schema_version != "uml_model_snapshot.v1":
        raise SnapshotError(f"Unsupported snapshot schema version: {schema_version}")

    model_name = _require_str(loaded, "model_name")
    packages = tuple(sorted(_string_list(loaded.get("packages"), "packages")))
    types = tuple(_parse_types(loaded.get("types")))
    fields = frozenset(_parse_fields(loaded.get("fields")))
    methods = frozenset(_parse_methods(loaded.get("methods")))
    relations = frozenset(_parse_relations(loaded.get("relations")))
    return SnapshotModel(
        schema_version=schema_version,
        model_name=model_name,
        packages=packages,
        types=types,
        fields=fields,
        methods=methods,
        relations=relations,
    )


def _parse_types(value: object) -> list[TypeInfo]:
    if not isinstance(value, list):
        raise SnapshotError("types must be a list")
    result: list[TypeInfo] = []
    for entry in value:
        if not isinstance(entry, Mapping):
            raise SnapshotError("types entries must be objects")
        generics_raw = entry.get("generics")
        if not isinstance(generics_raw, list):
            raise SnapshotError("types[].generics must be a list")
        generics: list[tuple[str, str | None]] = []
        for generic in generics_raw:
            if not isinstance(generic, Mapping):
                raise SnapshotError("types[].generics[] must be an object")
            identifier = _require_str(generic, "identifier")
            bounds = generic.get("bounds")
            if bounds is not None and not isinstance(bounds, str):
                raise SnapshotError("types[].generics[].bounds must be a string or null")
            generics.append((identifier, bounds))
        result.append(
            TypeInfo(
                fqn=_require_str(entry, "fqn"),
                simple_name=_require_str(entry, "simple_name"),
                package_name=_optional_str(entry, "package_name") or "",
                kind=_require_str(entry, "kind"),
                visibility=_require_str(entry, "visibility"),
                outer_type_fqn=_optional_str(entry, "outer_type_fqn"),
                generics=tuple(generics),
            )
        )
    return sorted(result, key=lambda item: item.fqn)


def _parse_fields(value: object) -> list[FieldSig]:
    if not isinstance(value, list):
        raise SnapshotError("fields must be a list")
    result: list[FieldSig] = []
    for entry in value:
        if not isinstance(entry, Mapping):
            raise SnapshotError("fields entries must be objects")
        result.append(
            FieldSig(
                owner_fqn=_require_str(entry, "owner_fqn"),
                name=_require_str(entry, "name"),
                type=_require_str(entry, "type"),
                visibility=_require_str(entry, "visibility"),
                modifiers=tuple(sorted(_string_list(entry.get("modifiers"), "modifiers"))),
                read_only=_require_bool(entry, "read_only"),
            )
        )
    return result


def _parse_methods(value: object) -> list[MethodSig]:
    if not isinstance(value, list):
        raise SnapshotError("methods must be a list")
    result: list[MethodSig] = []
    for entry in value:
        if not isinstance(entry, Mapping):
            raise SnapshotError("methods entries must be objects")
        result.append(
            MethodSig(
                owner_fqn=_require_str(entry, "owner_fqn"),
                name=_require_str(entry, "name"),
                parameter_types=tuple(_string_list(entry.get("parameter_types"), "parameter_types")),
                return_type=_require_str(entry, "return_type"),
                visibility=_require_str(entry, "visibility"),
                modifiers=tuple(sorted(_string_list(entry.get("modifiers"), "modifiers"))),
                constructor=_require_bool(entry, "constructor"),
                thrown_exceptions=tuple(sorted(_string_list(entry.get("thrown_exceptions"), "thrown_exceptions"))),
                generic_arity=_require_int(entry, "generic_arity"),
            )
        )
    return result


def _parse_relations(value: object) -> list[RelationSig]:
    if not isinstance(value, list):
        raise SnapshotError("relations must be a list")
    result: list[RelationSig] = []
    for entry in value:
        if not isinstance(entry, Mapping):
            raise SnapshotError("relations entries must be objects")
        result.append(
            RelationSig(
                kind=_require_str(entry, "kind"),
                from_type_fqn=_require_str(entry, "from_type_fqn"),
                to_type_fqn=_require_str(entry, "to_type_fqn"),
                from_member=_optional_str(entry, "from_member"),
                to_member=_optional_str(entry, "to_member"),
                label=_optional_str(entry, "label"),
                from_multiplicity=_optional_str(entry, "from_multiplicity"),
                to_multiplicity=_optional_str(entry, "to_multiplicity"),
            )
        )
    return result


def _string_list(value: object, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise SnapshotError(f"{field} must be a list of strings")
    return list(value)


def _require_str(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise SnapshotError(f"{key} must be a string")
    return value


def _optional_str(data: Mapping[str, object], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise SnapshotError(f"{key} must be a string or null")
    return value


def _require_bool(data: Mapping[str, object], key: str) -> bool:
    value = data.get(key)
    if not isinstance(value, bool):
        raise SnapshotError(f"{key} must be a boolean")
    return value


def _require_int(data: Mapping[str, object], key: str) -> int:
    value = data.get(key)
    if not isinstance(value, int):
        raise SnapshotError(f"{key} must be an integer")
    return value
