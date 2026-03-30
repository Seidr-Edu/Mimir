from __future__ import annotations

import unittest

from mimir.scoring import compare_snapshots
from mimir.snapshot import load_snapshot


def _snapshot(document: dict[str, object]):
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "model_snapshot.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return load_snapshot(path)


def _base_document() -> dict[str, object]:
    return {
        "schema_version": "uml_model_snapshot.v1",
        "model_name": "demo",
        "packages": ["demo.api", "demo.model"],
        "types": [
            {
                "fqn": "demo.api.Service",
                "simple_name": "Service",
                "package_name": "demo.api",
                "kind": "class",
                "visibility": "public",
                "outer_type_fqn": None,
                "generics": [],
            },
            {
                "fqn": "demo.model.User",
                "simple_name": "User",
                "package_name": "demo.model",
                "kind": "class",
                "visibility": "public",
                "outer_type_fqn": None,
                "generics": [],
            },
        ],
        "fields": [
            {
                "owner_fqn": "demo.api.Service",
                "name": "user",
                "type": "demo.model.User",
                "visibility": "private",
                "modifiers": [],
                "read_only": False,
            },
            {
                "owner_fqn": "demo.model.User",
                "name": "id",
                "type": "java.lang.String",
                "visibility": "private",
                "modifiers": [],
                "read_only": False,
            },
        ],
        "methods": [
            {
                "owner_fqn": "demo.api.Service",
                "name": "findUser",
                "parameter_types": ["java.lang.String"],
                "return_type": "demo.model.User",
                "visibility": "public",
                "modifiers": [],
                "constructor": False,
                "thrown_exceptions": [],
                "generic_arity": 0,
            }
        ],
        "relations": [
            {
                "kind": "association",
                "from_type_fqn": "demo.api.Service",
                "to_type_fqn": "demo.model.User",
                "from_member": None,
                "to_member": None,
                "label": "user",
                "from_multiplicity": None,
                "to_multiplicity": None,
            }
        ],
    }


class ScoringTest(unittest.TestCase):
    def test_identical_snapshots_score_one(self) -> None:
        baseline = _snapshot(_base_document())
        candidate = _snapshot(_base_document())

        result = compare_snapshots(
            baseline, candidate, baseline_label="original", candidate_label="candidate"
        )

        self.assertEqual(1.0, result["exact_similarity"])
        self.assertEqual(1.0, result["fuzzy_similarity"])
        self.assertEqual(0, result["diff_counts"]["missing_types"])

    def test_package_move_keeps_fuzzy_higher_than_exact(self) -> None:
        candidate_doc = _base_document()
        candidate_doc["packages"] = ["demo.moved", "demo.model"]
        candidate_doc["types"] = [
            {
                **candidate_doc["types"][0],
                "fqn": "demo.moved.Service",
                "package_name": "demo.moved",
            },
            candidate_doc["types"][1],
        ]
        candidate_doc["fields"] = [
            {
                **candidate_doc["fields"][0],
                "owner_fqn": "demo.moved.Service",
            },
            candidate_doc["fields"][1],
        ]
        candidate_doc["methods"] = [
            {
                **candidate_doc["methods"][0],
                "owner_fqn": "demo.moved.Service",
            }
        ]
        candidate_doc["relations"] = [
            {
                **candidate_doc["relations"][0],
                "from_type_fqn": "demo.moved.Service",
            }
        ]

        result = compare_snapshots(
            _snapshot(_base_document()),
            _snapshot(candidate_doc),
            baseline_label="original",
            candidate_label="candidate",
        )

        self.assertLess(result["exact_similarity"], result["fuzzy_similarity"])
        self.assertGreater(result["fuzzy_similarity"], 0.8)
        self.assertEqual(1, result["diff_counts"]["likely_renamed_or_moved_types"])

    def test_missing_field_affects_field_diff(self) -> None:
        candidate_doc = _base_document()
        candidate_doc["fields"] = candidate_doc["fields"][:1]

        result = compare_snapshots(
            _snapshot(_base_document()),
            _snapshot(candidate_doc),
            baseline_label="original",
            candidate_label="candidate",
        )

        self.assertEqual(1, result["diff_counts"]["missing_fields"])
        self.assertGreaterEqual(len(result["field_diff"]["missing"]), 1)

    def test_minor_candidate_scores_above_major_candidate(self) -> None:
        minor_doc = _base_document()
        minor_doc["fields"] = minor_doc["fields"][:1]

        major_doc = _base_document()
        major_doc["types"] = major_doc["types"][:1]
        major_doc["fields"] = major_doc["fields"][:1]
        major_doc["methods"] = []
        major_doc["relations"] = []
        major_doc["packages"] = ["demo.api"]

        baseline = _snapshot(_base_document())
        minor = compare_snapshots(
            baseline,
            _snapshot(minor_doc),
            baseline_label="original",
            candidate_label="minor",
        )
        major = compare_snapshots(
            baseline,
            _snapshot(major_doc),
            baseline_label="original",
            candidate_label="major",
        )

        self.assertGreater(minor["exact_similarity"], major["exact_similarity"])
        self.assertGreater(minor["fuzzy_similarity"], major["fuzzy_similarity"])


if __name__ == "__main__":
    unittest.main()
