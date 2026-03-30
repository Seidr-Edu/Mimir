from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from mimir.manifest import ManifestError, load_manifest
from mimir.models import Manifest, ServicePaths
from mimir.scoring import compare_snapshots
from mimir.snapshot import SnapshotError, load_snapshot

SERVICE_SCHEMA_VERSION = "mimir_service_report.v1"


class ServiceFailure(RuntimeError):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


def main(argv: list[str] | None = None) -> int:
    _ = argv
    manifest_env = os.environ.get("MIMIR_MANIFEST")
    if manifest_env is not None:
        manifest_path = Path(manifest_env)
        run_dir = Path(os.environ.get("MIMIR_RUN_DIR", str(manifest_path.parent.parent)))
    else:
        run_dir = Path(os.environ.get("MIMIR_RUN_DIR", "/run"))
        manifest_path = run_dir / "config" / "manifest.yaml"
    started_at = _timestamp_utc()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    paths = _build_service_paths(run_dir)
    try:
        _prepare_reporting_runtime(paths)
    except OSError as exc:
        print(
            f"error: {run_dir} is not writable; cannot emit service report ({exc})",
            file=sys.stderr,
        )
        return 1

    logger = _configure_logger(paths.service_log_path)
    logger.info("mimir service starting")
    logger.info("manifest path: %s", manifest_path)

    try:
        _ensure_runtime_layout(paths)
        manifest = load_manifest(manifest_path)
        run_id = manifest.run_id
        diagram_comparisons = _run_comparisons(paths, manifest)
        finished_at = _timestamp_utc()
        _write_json(
            paths.aggregate_path,
            {
                "schema_version": "uml_model_comparison_aggregate.v1",
                "run_id": manifest.run_id,
                "baseline_label": manifest.baseline_label,
                "comparisons": diagram_comparisons,
            },
        )
        report = {
            "service_schema_version": SERVICE_SCHEMA_VERSION,
            "run_id": manifest.run_id,
            "status": "passed",
            "reason": None,
            "status_detail": None,
            "mode": manifest.mode,
            "comparison_count": len(diagram_comparisons),
            "diagram_comparisons": diagram_comparisons,
            "artifacts": {
                "comparison_dir": str(paths.comparisons_dir),
                "aggregate_path": str(paths.aggregate_path),
                "logs_dir": str(paths.logs_dir),
            },
            "started_at": started_at,
            "finished_at": finished_at,
        }
        _write_json(paths.report_path, report)
        paths.summary_path.write_text(_render_summary(report), encoding="utf-8")
        return 0
    except ManifestError as exc:
        failure = ServiceFailure("invalid-manifest", str(exc))
        logger.error("%s", failure.message)
    except SnapshotError as exc:
        failure = ServiceFailure("invalid-snapshot", str(exc))
        logger.error("%s", failure.message)
    except ServiceFailure as exc:
        failure = exc
        logger.error("%s", failure.message)
    except Exception as exc:  # pragma: no cover
        failure = ServiceFailure("service-error", str(exc))
        logger.exception("unexpected Mimir failure")

    finished_at = _timestamp_utc()
    report = {
        "service_schema_version": SERVICE_SCHEMA_VERSION,
        "run_id": run_id,
        "status": "error",
        "reason": failure.reason,
        "status_detail": failure.message,
        "mode": "analytics",
        "comparison_count": 0,
        "diagram_comparisons": {},
        "artifacts": {
            "comparison_dir": str(paths.comparisons_dir),
            "aggregate_path": str(paths.aggregate_path),
            "logs_dir": str(paths.logs_dir),
        },
        "started_at": started_at,
        "finished_at": finished_at,
    }
    _write_json(paths.report_path, report)
    paths.summary_path.write_text(_render_summary(report), encoding="utf-8")
    return 0


def _run_comparisons(paths: ServicePaths, manifest: Manifest) -> dict[str, object]:
    snapshots_root = paths.inputs_dir
    baseline_path = _resolve_input_path(
        snapshots_root, manifest.baseline_snapshot_relpath
    )
    baseline = load_snapshot(baseline_path)
    comparisons: dict[str, object] = {}
    for candidate in manifest.candidates:
        candidate_path = _resolve_input_path(snapshots_root, candidate.snapshot_relpath)
        candidate_model = load_snapshot(candidate_path)
        comparison = compare_snapshots(
            baseline,
            candidate_model,
            baseline_label=manifest.baseline_label,
            candidate_label=candidate.label,
        )
        output_path = paths.comparisons_dir / f"{candidate.label}.json"
        _write_json(output_path, comparison)
        comparisons[candidate.label] = {
            "exact_similarity": comparison["exact_similarity"],
            "fuzzy_similarity": comparison["fuzzy_similarity"],
            "component_scores": comparison["component_scores"],
            "diff_counts": comparison["diff_counts"],
            "artifact_path": str(output_path),
        }
    return comparisons


def _resolve_input_path(root: Path, relpath: str) -> Path:
    resolved = (root / relpath).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise ServiceFailure("missing-input", f"Snapshot input not found: {relpath}") from exc
    if not resolved.is_file():
        raise ServiceFailure("missing-input", f"Snapshot input not found: {relpath}")
    return resolved


def _build_service_paths(run_dir: Path) -> ServicePaths:
    return ServicePaths(
        run_dir=run_dir,
        inputs_dir=run_dir / "inputs" / "snapshots",
        outputs_dir=run_dir / "outputs",
        comparisons_dir=run_dir / "artifacts" / "comparisons",
        logs_dir=run_dir / "artifacts" / "mimir" / "logs",
        report_path=run_dir / "outputs" / "run_report.json",
        summary_path=run_dir / "outputs" / "summary.md",
        aggregate_path=run_dir / "artifacts" / "comparisons" / "aggregate.json",
        service_log_path=run_dir / "artifacts" / "mimir" / "logs" / "service.log",
    )


def _prepare_reporting_runtime(paths: ServicePaths) -> None:
    _prepare_directory(paths.outputs_dir)


def _ensure_runtime_layout(paths: ServicePaths) -> None:
    for directory in (paths.comparisons_dir, paths.logs_dir):
        _prepare_directory(directory)


def _prepare_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix=".mimir-probe-", dir=path, delete=True):
        pass


def _configure_logger(path: Path) -> logging.Logger:
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("mimir.service")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    return logger


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _render_summary(report: dict[str, object]) -> str:
    lines = [
        "# Mimir Service Run Report",
        "",
        "| Field | Value |",
        "|-------|-------|",
        f"| run_id | {report['run_id']} |",
        f"| status | {report['status']} |",
        f"| reason | {report.get('reason') or ''} |",
        f"| comparison_count | {report['comparison_count']} |",
        "",
    ]
    comparisons = report.get("diagram_comparisons", {})
    if isinstance(comparisons, dict) and comparisons:
        lines.extend(
            [
                "## Comparisons",
                "",
                "| Label | Exact | Fuzzy |",
                "|-------|-------|-------|",
            ]
        )
        for label, entry in comparisons.items():
            if not isinstance(entry, dict):
                continue
            lines.append(
                f"| {label} | {entry.get('exact_similarity', '')} | {entry.get('fuzzy_similarity', '')} |"
            )
        lines.append("")
    return "\n".join(lines)


def _timestamp_utc() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
