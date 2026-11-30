"""F-02: the generator is deterministic and the committed files are its exact output."""

import subprocess
import sys
from pathlib import Path

from tests.fixtures.conftest import FIXTURES, ROOT

GENERATED = ["statements", "truth", "reference", "holdout", "README.md"]


def _tree(root: Path) -> dict[str, bytes]:
    out = {}
    for name in GENERATED:
        p = root / name
        files = [p] if p.is_file() else sorted(x for x in p.rglob("*") if x.is_file())
        for f in files:
            rel = f.relative_to(root).as_posix()
            if rel in ("truth/SCHEMA.md", "truth/schema.json"):
                continue  # hand-written contract, not generated
            out[rel] = f.read_bytes()
    return out


def _generate(out: Path) -> dict[str, bytes]:
    subprocess.run(
        [sys.executable, str(FIXTURES / "generate.py"), "--out", str(out)], check=True, cwd=ROOT
    )
    return _tree(out)


def test_determinism_two_runs_identical(tmp_path):
    a = _generate(tmp_path / "a")
    b = _generate(tmp_path / "b")
    assert a.keys() == b.keys()
    assert [k for k in a if a[k] != b[k]] == []


def test_determinism_committed_files_match_generator(tmp_path):
    fresh = _generate(tmp_path / "fresh")
    committed = _tree(FIXTURES)
    assert sorted(fresh) == sorted(committed)
    stale = [k for k in fresh if fresh[k] != committed[k]]
    assert stale == [], f"re-run `uv run python fixtures/generate.py`: {stale}"
