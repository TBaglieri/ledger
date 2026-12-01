"""I-01: the throwaway database helper creates, migrates and drops a uniquely named DB."""

import psycopg
import pytest

from ledger.db.testing import admin_url, throwaway_database


def _exists(name: str) -> bool:
    with psycopg.connect(admin_url(), autocommit=True) as c:
        row = c.execute("select 1 from pg_database where datname=%s", (name,)).fetchone()
        return row is not None


def test_throwaway_database_lifecycle() -> None:
    with throwaway_database() as url:
        name = url.rsplit("/", 1)[1]
        assert name.startswith("ledger_t_")
        assert _exists(name)
        with psycopg.connect(url) as c:
            assert c.execute("select count(*) from accounts").fetchone() == (0,)
    assert not _exists(name)


def test_two_throwaway_databases_are_distinct() -> None:
    with throwaway_database() as a, throwaway_database() as b:
        assert a != b


def test_cr08_fixture_load_never_constructs_a_live_llm_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CR-08 (A8): even with a key in the environment, the fixture load is offline."""
    import ledger.ingest.llm_fallback as llm

    def no_live_client(self: object) -> None:
        raise AssertionError("loaded_db_url constructed a live Anthropic client")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-key")
    monkeypatch.setattr(llm.AnthropicLLMClient, "__init__", no_live_client)
    with throwaway_database(load_fixtures=True) as url, psycopg.connect(url) as c:
        assert c.execute("select count(*) from statements").fetchone() == (6,)
        assert c.execute(
            "select count(*) from provenance where extraction_method = 'llm'"
        ).fetchone() == (0,)


def test_cr08_fixture_load_fails_on_load_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """CR-08 (A8): a partial fixture load must fail loudly, and the database is still dropped."""
    import ledger.ingest.loader as loader

    names: list[str] = []

    def partial_load(directory: object, url: str, **_: object) -> loader.LoadSummary:
        names.append(url.rsplit("/", 1)[1])
        return loader.LoadSummary(files_loaded=5, errors=["x.pdf: boom"])

    monkeypatch.setattr(loader, "load_directory", partial_load)
    with pytest.raises(RuntimeError, match="boom"):
        with throwaway_database(load_fixtures=True):
            pass
    (name,) = names
    assert not _exists(name)
