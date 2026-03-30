from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from mimir.models import CandidateSpec, Manifest
from mimir.simpleyaml import YamlError, loads


class ManifestError(ValueError):
    """Raised when the Mimir manifest is invalid."""


def load_manifest(path: Path) -> Manifest:
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"Manifest file not found: {path}") from exc

    try:
        loaded = loads(raw_text)
    except YamlError as exc:
        raise ManifestError(f"Invalid manifest YAML: {exc}") from exc

    if not isinstance(loaded, Mapping):
        raise ManifestError("Manifest root must be a mapping/object")

    data = dict(loaded)
    _reject_unknown_keys(
        data,
        {
            "version",
            "run_id",
            "mode",
            "baseline_label",
            "baseline_snapshot_relpath",
            "candidates",
        },
        "root",
    )
    version = _require_int(data, "version", "root")
    if version != 1:
        raise ManifestError(f"Unsupported manifest version: {version!r}")
    run_id = _require_str(data, "run_id", "root")
    mode = _require_str(data, "mode", "root")
    if mode != "analytics":
        raise ManifestError("root.mode must be 'analytics'")
    baseline_label = _require_label(data, "baseline_label", "root")
    baseline_snapshot_relpath = _require_relpath(
        data, "baseline_snapshot_relpath", "root"
    )

    candidates_raw = data.get("candidates")
    if not isinstance(candidates_raw, list) or not candidates_raw:
        raise ManifestError("root.candidates must be a non-empty list")

    candidates: list[CandidateSpec] = []
    seen_labels: set[str] = {baseline_label}
    for index, raw in enumerate(candidates_raw):
        if not isinstance(raw, Mapping):
            raise ManifestError(f"root.candidates[{index}] must be a mapping/object")
        item = dict(raw)
        _reject_unknown_keys(item, {"label", "snapshot_relpath"}, f"root.candidates[{index}]")
        label = _require_label(item, "label", f"root.candidates[{index}]")
        if label in seen_labels:
            raise ManifestError(f"Duplicate candidate label: {label}")
        seen_labels.add(label)
        candidates.append(
            CandidateSpec(
                label=label,
                snapshot_relpath=_require_relpath(
                    item, "snapshot_relpath", f"root.candidates[{index}]"
                ),
            )
        )

    return Manifest(
        run_id=run_id,
        mode=mode,
        baseline_label=baseline_label,
        baseline_snapshot_relpath=baseline_snapshot_relpath,
        candidates=tuple(candidates),
    )


def _require_label(data: dict[str, object], key: str, path: str) -> str:
    value = _require_str(data, key, path)
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
    if any(ch not in allowed for ch in value):
        raise ManifestError(f"{path}.{key} contains unsupported characters")
    return value


def _require_relpath(data: dict[str, object], key: str, path: str) -> str:
    value = _require_str(data, key, path)
    if value.startswith("/") or ":" in value:
        raise ManifestError(f"{path}.{key} must be a safe relative path")
    parts = Path(value).parts
    if not parts or any(part in {"..", ""} for part in parts):
        raise ManifestError(f"{path}.{key} must stay within /input/snapshots")
    return value


def _reject_unknown_keys(data: dict[str, object], allowed: set[str], path: str) -> None:
    for key in data:
        if key not in allowed:
            raise ManifestError(f"Unknown manifest key: {path}.{key}")


def _require_str(data: dict[str, object], key: str, path: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{path}.{key} must be a non-empty string")
    return value.strip()


def _require_int(data: dict[str, object], key: str, path: str) -> int:
    value = data.get(key)
    if not isinstance(value, int):
        raise ManifestError(f"{path}.{key} must be an integer")
    return value
