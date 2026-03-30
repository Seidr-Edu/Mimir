from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from mimir.service import main


class ServiceTest(unittest.TestCase):
    def test_service_writes_reports_for_multiple_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run"
            snapshots_dir = run_dir / "inputs" / "snapshots"
            snapshots_dir.mkdir(parents=True, exist_ok=True)
            baseline_dir = snapshots_dir / "original"
            candidate_dir = snapshots_dir / "andvari_generated"
            baseline_dir.mkdir(parents=True, exist_ok=True)
            candidate_dir.mkdir(parents=True, exist_ok=True)
            baseline_doc = {
                "schema_version": "uml_model_snapshot.v1",
                "model_name": "demo",
                "packages": ["demo"],
                "types": [
                    {
                        "fqn": "demo.Sample",
                        "simple_name": "Sample",
                        "package_name": "demo",
                        "kind": "class",
                        "visibility": "public",
                        "outer_type_fqn": None,
                        "generics": [],
                    }
                ],
                "fields": [],
                "methods": [],
                "relations": [],
            }
            candidate_doc = dict(baseline_doc)
            (baseline_dir / "model_snapshot.json").write_text(
                json.dumps(baseline_doc), encoding="utf-8"
            )
            (candidate_dir / "model_snapshot.json").write_text(
                json.dumps(candidate_doc), encoding="utf-8"
            )
            manifest_path = run_dir / "config" / "manifest.yaml"
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "run_id: demo-run",
                        "mode: analytics",
                        "baseline_label: original",
                        "baseline_snapshot_relpath: original/model_snapshot.json",
                        "candidates:",
                        "  -",
                        "    label: andvari_generated",
                        "    snapshot_relpath: andvari_generated/model_snapshot.json",
                        "",
                    ]
                ),
                encoding="utf-8",
            )

            env = os.environ.copy()
            env["MIMIR_MANIFEST"] = str(manifest_path)
            previous = os.environ.copy()
            try:
                os.environ.update(env)
                exit_code = main([])
            finally:
                os.environ.clear()
                os.environ.update(previous)

            self.assertEqual(0, exit_code)
            report = json.loads(
                (run_dir / "outputs" / "run_report.json").read_text(encoding="utf-8")
            )
            self.assertEqual("passed", report["status"])
            self.assertIn("andvari_generated", report["diagram_comparisons"])
            diff_report = json.loads(
                (
                    run_dir
                    / "artifacts"
                    / "comparisons"
                    / "andvari_generated.json"
                ).read_text(encoding="utf-8")
            )
            self.assertEqual(1.0, diff_report["exact_similarity"])
            self.assertTrue((run_dir / "artifacts" / "comparisons" / "aggregate.json").is_file())


if __name__ == "__main__":
    unittest.main()
