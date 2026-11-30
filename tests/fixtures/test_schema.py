"""F-01: every truth file validates against fixtures/truth/schema.json."""

import json

import jsonschema
import pytest

from tests.fixtures.conftest import (
    ROOT,
    TRUTH_DIR,
    every_truth,
    holdout_truth_paths,
    truth_paths,
)

REQUIRED_DOC_FIELDS = [
    "source_file",
    "institution",
    "account_id",
    "base_currency",
    "period",
    "opening_balance",
    "closing_balance",
    "transactions",
    "holdings",
    "expected_issues",
    "location",
    "page",
    "line_or_row",
    "raw_text",
    "extraction_hint",
    "timestamp_utc",
]


def test_schema_is_valid_json_schema(schema):
    jsonschema.Draft202012Validator.check_schema(schema)


def test_schema_doc_mentions_every_contract_field():
    doc = (TRUTH_DIR / "SCHEMA.md").read_text()
    missing = [f for f in REQUIRED_DOC_FIELDS if f not in doc]
    assert not missing, missing


@pytest.mark.parametrize(
    "path", truth_paths() + holdout_truth_paths(), ids=lambda p: p.relative_to(ROOT).as_posix()
)
def test_schema_truth_file_validates(path, schema):
    jsonschema.Draft202012Validator(schema).validate(json.loads(path.read_text()))


@pytest.mark.parametrize("t", every_truth(), ids=lambda t: t["source_file"])
def test_schema_ids_unique_and_issue_refs_resolve(t):
    if True:
        ids = [r["id"] for r in t["transactions"] + t["holdings"]]
        assert len(ids) == len(set(ids)), t["source_file"]
        known = set(ids) | {"closing_balance", "opening_balance"}
        for issue in t["expected_issues"]:
            assert issue["record_id"] in known, (t["source_file"], issue)
        for tx in t["transactions"]:
            if tx.get("duplicate_of"):
                assert tx["duplicate_of"] in ids


def test_schema_truth_files_exist_so_validation_is_not_vacuous():
    names = {p.name for p in truth_paths()}
    assert len(names) >= 6, names
    assert (TRUTH_DIR.parent / "reference" / "securities.json").is_file()
