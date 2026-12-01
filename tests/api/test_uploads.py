"""MU-05: statement uploads, stored per user, and file cleanup on account deletion."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from ledger.db.testing import REPO_ROOT, throwaway_database
from ledger.storage import data_dir, user_dir
from ledger.users import main as users_cli

PW = "correct horse battery"
STATEMENTS = REPO_ROOT / "fixtures" / "statements"
BLUEFIN = next(STATEMENTS.glob("bluefin_*.csv"))
KESTREL = next(STATEMENTS.glob("kestrel_*.csv"))
NORTHBRIDGE = next(STATEMENTS.glob("northbridge_*.pdf"))


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    with throwaway_database() as u:
        yield u


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LEDGER_DATA_DIR", str(tmp_path / "private"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return tmp_path / "private"


_n = iter(range(10_000))


def _user(url: str) -> tuple[TestClient, int, str]:
    c = TestClient(create_app(auth_url=url, data_url=url))
    email = f"up{next(_n)}@example.com"
    r = c.post("/api/auth/register", json={"email": email, "password": PW})
    assert r.status_code == 201
    c.headers["X-Ledger-CSRF"] = c.cookies["ledger_csrf"]
    return c, r.json()["id"], email


def _upload(c: TestClient, *files: tuple[str, bytes]) -> list[dict]:
    r = c.post("/api/uploads", files=[("files", (name, body)) for name, body in files])
    assert r.status_code == 200, r.text
    return r.json()


def test_upload_csv_shows_its_transactions(url: str) -> None:
    c, uid, _ = _user(url)
    (res,) = _upload(c, (BLUEFIN.name, BLUEFIN.read_bytes()))
    assert res["status"] == "loaded", res
    assert res["transactions"] > 0
    tx = c.get("/api/transactions").json()
    assert tx["count"] == res["transactions"]
    src = c.get("/api/provenance", params={"ref": tx["transactions"][0]["ref"]}).json()[0]
    assert src["provenance"]["source_file"] == f"uploads/{BLUEFIN.name}"
    assert str(data_dir()) not in str(src)  # the disk path is never shown


def test_upload_pdf_and_several_at_once(url: str) -> None:
    c, _, _ = _user(url)
    res = _upload(
        c, (NORTHBRIDGE.name, NORTHBRIDGE.read_bytes()), (KESTREL.name, KESTREL.read_bytes())
    )
    assert [r["status"] for r in res] == ["loaded", "loaded"]
    assert len(c.get("/api/accounts").json()) == 2


def test_reupload_is_duplicate(url: str) -> None:
    c, _, _ = _user(url)
    _upload(c, (BLUEFIN.name, BLUEFIN.read_bytes()))
    (again,) = _upload(c, (BLUEFIN.name, BLUEFIN.read_bytes()))
    assert again["status"] == "duplicate"
    assert c.get("/api/transactions").json()["count"] > 0


def test_same_name_different_content_kept_apart(url: str) -> None:
    """Two different exports with the same file name must not overwrite each other."""
    c, _, _ = _user(url)
    full = BLUEFIN.read_bytes()
    shorter = b"".join(full.splitlines(keepends=True)[:-1])  # one row fewer
    (first,) = _upload(c, (BLUEFIN.name, shorter))
    (second,) = _upload(c, (BLUEFIN.name, full))
    assert first["status"] == second["status"] == "loaded"
    assert first["source_file"] != second["source_file"]
    files = {r["source_file"] for r in c.get("/api/transactions").json()["transactions"]}
    assert files == {first["source_file"], second["source_file"]}
    assert (
        c.get("/api/transactions").json()["count"] == first["transactions"] + second["transactions"]
    )


def test_wrong_type_and_too_big_are_rejected(url: str) -> None:
    c, uid, _ = _user(url)
    res = _upload(
        c,
        ("tool.exe", b"MZ\x90\x00"),
        ("fake.pdf", b"not a pdf at all"),
        ("huge.csv", b"a,b\n" + b"1,2\n" * (10 * 1024 * 1024 // 4 + 1)),
        ("mystery.csv", b"what,is,this\n1,2,3\n"),
    )
    assert [r["status"] for r in res] == ["rejected"] * 4
    assert "PDF and CSV" in res[0]["reason"]
    assert "not a PDF" in res[1]["reason"]
    assert "10 MB" in res[2]["reason"]
    assert "No parser" in res[3]["reason"]
    leftovers = [p for p in user_dir(uid, "uploads").rglob("*") if p.is_file()]
    assert leftovers == []  # rejected files are not kept
    assert c.get("/api/accounts").json() == []


def test_path_traversal_stays_in_user_dir(url: str, data: Path) -> None:
    c, uid, _ = _user(url)
    (res,) = _upload(c, ("../../" + BLUEFIN.name, BLUEFIN.read_bytes()))
    assert res["status"] == "loaded" and res["name"] == BLUEFIN.name
    files = [p for p in data.rglob("*") if p.is_file()]
    assert files and all(p.is_relative_to(user_dir(uid, "uploads")) for p in files)


def test_upload_needs_login_and_csrf(url: str) -> None:
    anon = TestClient(create_app(auth_url=url, data_url=url))
    assert anon.post("/api/uploads", files=[("files", ("a.csv", b"x"))]).status_code == 401
    c, _, _ = _user(url)
    del c.headers["X-Ledger-CSRF"]
    assert c.post("/api/uploads", files=[("files", ("a.csv", b"x"))]).status_code == 403


def test_account_deletion_removes_only_own_files(url: str) -> None:
    a, a_id, _ = _user(url)
    b, b_id, _ = _user(url)
    _upload(a, (BLUEFIN.name, BLUEFIN.read_bytes()))
    _upload(b, (BLUEFIN.name, BLUEFIN.read_bytes()))
    assert any(user_dir(a_id, "uploads").rglob("*.csv"))
    r = a.request("DELETE", "/api/auth/account", json={"password": PW})
    assert r.status_code == 204
    assert not user_dir(a_id, "uploads", create=False).exists()
    assert any(user_dir(b_id, "uploads").rglob("*.csv"))
    assert b.get("/api/transactions").json()["count"] > 0


def test_cli_delete_removes_files(url: str) -> None:
    c, uid, email = _user(url)
    _upload(c, (BLUEFIN.name, BLUEFIN.read_bytes()))
    assert users_cli(["--database-url", url, "delete", email, "--yes"]) == 0
    assert not user_dir(uid, "uploads", create=False).exists()
