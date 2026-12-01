"""Loads parsed statements into Postgres with one provenance row per stored value-row.

Idempotency: each source file is replaced wholesale inside one transaction. Deleting its
source_files row cascades to its provenance, statements, transactions, holdings and
file-level issues; then everything is inserted again. Accounts and securities are upserted.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, fields, is_dataclass, replace
from pathlib import Path

import psycopg

from ledger.db import app_database_url, as_user, database_url, demo_user_id, libpq_url
from ledger.ingest.llm_fallback import LLMFallback, apply_llm_fallback
from ledger.ingest.models import ParsedStatement, Provenance
from ledger.ingest.registry import ParserRegistry, default_registry
from ledger.validate.engine import run_validation

STATEMENT_SUFFIXES = (".pdf", ".csv")


@dataclass
class LoadSummary:
    files_loaded: int = 0
    rows_by_method: Counter[str] = field(default_factory=Counter)
    rows_by_table: Counter[str] = field(default_factory=Counter)
    issues_by_check: Counter[str] = field(default_factory=Counter)
    validation_by_check: Counter[str] = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)

    def render(self) -> str:
        out = [f"Loaded {self.files_loaded} file(s)."]
        out.append(
            "Rows by table: " + ", ".join(f"{k}={v}" for k, v in sorted(self.rows_by_table.items()))
        )
        out.append(
            "Rows by extraction method: "
            + (", ".join(f"{k}={v}" for k, v in sorted(self.rows_by_method.items())) or "none")
        )
        out.append(
            "Ingest issues: "
            + (", ".join(f"{k}={v}" for k, v in sorted(self.issues_by_check.items())) or "none")
        )
        out.append(
            "Validation issues: "
            + (", ".join(f"{k}={v}" for k, v in sorted(self.validation_by_check.items())) or "none")
        )
        for e in self.errors:
            out.append(f"ERROR: {e}")
        return "\n".join(out)


def find_statement_files(directory: Path, suffixes: Iterable[str]) -> list[Path]:
    directory = Path(directory)
    root = directory / "statements" if (directory / "statements").is_dir() else directory
    sfx = {s.lower() for s in suffixes}
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in sfx and not p.name.startswith(".")
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _insert_prov(cur: psycopg.Cursor, source_file_id: int, p: Provenance) -> int:
    row = cur.execute(
        "insert into provenance (source_file_id, source_file, page, line_or_row,"
        " extraction_method, raw_text, llm_model) values (%s,%s,%s,%s,%s,%s,%s) returning id",
        (
            source_file_id,
            p.source_file,
            p.page,
            p.line_or_row,
            p.extraction_method,
            p.raw_text,
            p.llm_model,
        ),
    ).fetchone()
    assert row is not None
    return row[0]


def _security_id(
    cur: psycopg.Cursor,
    cache: dict[str, int],
    symbol: str | None,
    *,
    name: str | None = None,
    asset_class: str | None = None,
    currency: str | None = None,
) -> int | None:
    if not symbol:
        return None
    if symbol not in cache:
        shared = cur.execute(
            "select id from securities where symbol = %s and user_id is null", (symbol,)
        ).fetchone()
        if shared is not None:  # the reference master: shared by every user, never edited
            cache[symbol] = shared[0]
            return cache[symbol]
        # A symbol outside the master belongs to the current user (RLS: invisible to others).
        row = cur.execute(
            "insert into securities (symbol, name, asset_class, currency) values (%s,%s,%s,%s)"
            " on conflict (user_id, symbol) do update set"
            "  name = coalesce(securities.name, excluded.name),"
            "  asset_class = coalesce(securities.asset_class, excluded.asset_class),"
            "  currency = coalesce(securities.currency, excluded.currency)"
            " returning id",
            (symbol, name, asset_class, currency),
        ).fetchone()
        assert row is not None
        cache[symbol] = row[0]
    return cache[symbol]


def store_statement(
    conn: psycopg.Connection, stmt: ParsedStatement, *, sha256: str, file_format: str
) -> Counter[str]:
    """Replace everything previously loaded from stmt.source_file. Returns rows by method."""
    return store_statements(conn, [stmt], sha256=sha256, file_format=file_format)


def store_statements(
    conn: psycopg.Connection, stmts: list[ParsedStatement], *, sha256: str, file_format: str
) -> Counter[str]:
    """Replace everything previously loaded from one source file, which may hold several
    accounts' statements (e.g. a Fidelity all-accounts export). One transaction."""
    if not stmts:
        raise ValueError("no statements to store")
    src = stmts[0].source_file
    if any(s.source_file != src for s in stmts):
        raise ValueError("statements from one file must share its source_file")
    by_method: Counter[str] = Counter()
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("delete from source_files where path = %s", (src,))
        sf_row = cur.execute(
            "insert into source_files (path, sha256, parser, file_format) values (%s,%s,%s,%s)"
            " returning id",
            (src, sha256, stmts[0].parser, file_format),
        ).fetchone()
        assert sf_row is not None
        sf = sf_row[0]
        for stmt in stmts:
            _store_one(cur, sf, stmt, by_method)
    return by_method


def _store_one(
    cur: psycopg.Cursor, sf: int, stmt: ParsedStatement, by_method: Counter[str]
) -> None:
    if True:  # keeps the original block's indentation; one statement under source file `sf`
        a = stmt.account
        acct_row = cur.execute(
            "insert into accounts (institution, account_number, account_name, account_type,"
            " base_currency) values (%s,%s,%s,%s,%s)"
            " on conflict (user_id, institution, account_number) do update set"
            "  account_name = excluded.account_name, account_type = excluded.account_type,"
            "  base_currency = excluded.base_currency returning id",
            (stmt.institution, a.account_id, a.name, a.account_type, a.base_currency),
        ).fetchone()
        assert acct_row is not None
        acct = acct_row[0]

        acct_prov = _insert_prov(cur, sf, a.provenance) if a.provenance else None
        ob, cb = stmt.opening_balance, stmt.closing_balance
        ob_prov = _insert_prov(cur, sf, ob.provenance) if ob else None
        cb_prov = _insert_prov(cur, sf, cb.provenance) if cb else None
        for b in (ob, cb):
            if b:
                by_method[b.provenance.extraction_method] += 1
        currency = (ob or cb).currency if (ob or cb) else a.base_currency  # type: ignore[union-attr]
        st_row = cur.execute(
            "insert into statements (source_file_id, account_id, period_start, period_end,"
            " currency, opening_balance, closing_balance, opening_as_of, closing_as_of,"
            " opening_provenance_id, closing_provenance_id, account_provenance_id, timezone)"
            " values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id",
            (
                sf,
                acct,
                stmt.period_start,
                stmt.period_end,
                currency,
                ob.amount if ob else None,
                cb.amount if cb else None,
                ob.as_of if ob else None,
                cb.as_of if cb else None,
                ob_prov,
                cb_prov,
                acct_prov,
                stmt.timezone,
            ),
        ).fetchone()
        assert st_row is not None
        st = st_row[0]

        secs: dict[str, int] = {}
        for h in stmt.holdings:
            _security_id(
                cur,
                secs,
                h.symbol,
                name=h.description,
                asset_class=h.asset_class,
                currency=h.currency,
            )
        for t in stmt.transactions:
            prov = _insert_prov(cur, sf, t.provenance)
            by_method[t.provenance.extraction_method] += 1
            cur.execute(
                "insert into transactions (account_id, statement_id, provenance_id, security_id,"
                " txn_date, timestamp_utc, date_raw, timestamp_raw, txn_type, description,"
                " quantity, price, amount, fee, fee_currency, currency, counterparty_account_id,"
                " split_ratio) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    acct,
                    st,
                    prov,
                    _security_id(cur, secs, t.symbol),
                    t.date,
                    t.timestamp_utc,
                    t.date_raw,
                    t.timestamp_raw,
                    t.type,
                    t.description,
                    t.quantity,
                    t.price,
                    t.amount,
                    t.fee,
                    t.fee_currency,
                    t.currency,
                    t.counterparty_account_id,
                    t.split_ratio,
                ),
            )
        for h in stmt.holdings:
            prov = _insert_prov(cur, sf, h.provenance)
            by_method[h.provenance.extraction_method] += 1
            cur.execute(
                "insert into holdings_snapshots (account_id, statement_id, provenance_id,"
                " security_id, as_of, quantity, price, market_value, cost_basis, currency,"
                " description) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    acct,
                    st,
                    prov,
                    secs[h.symbol],
                    h.as_of,
                    h.quantity,
                    h.price,
                    h.market_value,
                    h.cost_basis,
                    h.currency,
                    h.description,
                ),
            )
        for i in stmt.issues:
            cur.execute(
                "insert into validation_issues (check_name, severity, message, source_file_id,"
                " account_id, statement_id, details) values (%s,%s,%s,%s,%s,%s,%s)",
                (
                    i.check_name,
                    i.severity,
                    i.message,
                    sf,
                    acct,
                    st,
                    json.dumps(
                        {
                            **i.details,
                            "source_file": i.source_file,
                            "page": i.page,
                            "line_or_row": i.line_or_row,
                            "raw_text": i.raw_text,
                        }
                    ),
                ),
            )


def load_reference_securities(conn: psycopg.Connection, path: Path) -> int:
    """Upsert the securities master (a JSON list, or {"securities": [...]}) and mark it."""
    data = json.loads(Path(path).read_text())
    rows = data["securities"] if isinstance(data, dict) else data
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("update securities set in_reference_master = false where user_id is null")
        for r in rows:
            cur.execute(
                "insert into securities (symbol, name, asset_class, currency,"
                " in_reference_master, user_id) values (%s,%s,%s,%s,true,null)"
                " on conflict (symbol) where user_id is null do update set name = excluded.name,"
                "  asset_class = excluded.asset_class, currency = excluded.currency,"
                "  in_reference_master = true",
                (r["symbol"], r.get("name"), r.get("asset_class"), r.get("currency")),
            )
    return len(rows)


def _renamed(obj: object, old: str, new: str) -> object:
    """Copy of a parsed dataclass tree with every `source_file == old` set to `new`."""
    if isinstance(obj, list):
        return [_renamed(x, old, new) for x in obj]
    if isinstance(obj, tuple):
        return tuple(_renamed(x, old, new) for x in obj)
    if is_dataclass(obj) and not isinstance(obj, type):
        changes = {}
        for f in fields(obj):
            v = getattr(obj, f.name)
            if f.name == "source_file" and v == old:
                changes[f.name] = new
            elif isinstance(v, (list, tuple)) or (is_dataclass(v) and not isinstance(v, type)):
                changes[f.name] = _renamed(v, old, new)
        return replace(obj, **changes) if changes else obj
    return obj


def load_file(
    path: Path,
    *,
    user_id: int,
    url: str | None = None,
    display_name: str | None = None,
    llm: LLMFallback | None = None,
    registry: ParserRegistry | None = None,
) -> LoadSummary:
    """Parse one file and store it as `user_id` under `display_name` (uploads, linked
    sources), then re-run validation for that user. Connects as the app role by default."""
    registry = registry or default_registry()
    llm = llm or LLMFallback.from_env()
    summary = LoadSummary()
    path = Path(path)
    try:
        stmts = parse_file_many(path, registry, llm)
    except Exception as e:
        summary.errors.append(f"{display_name or path.name}: {type(e).__name__}: {e}")
        return summary
    if display_name:
        stmts = [_renamed(s, s.source_file, display_name) for s in stmts]  # type: ignore[misc]
    with psycopg.connect(libpq_url(url or app_database_url())) as conn:
        as_user(conn, user_id)
        try:
            by_method = store_statements(
                conn, stmts, sha256=_sha256(path), file_format=path.suffix.lstrip(".").lower()
            )
        except Exception as e:
            summary.errors.append(f"{display_name or path.name}: could not store: {e}")
            return summary
        summary.files_loaded = 1
        summary.rows_by_method.update(by_method)
        _count_statements(summary, stmts)
        summary.validation_by_check = run_validation(conn)
    return summary


def _count_statements(summary: LoadSummary, stmts: list[ParsedStatement]) -> None:
    for stmt in stmts:
        summary.rows_by_table["transactions"] += len(stmt.transactions)
        summary.rows_by_table["holdings_snapshots"] += len(stmt.holdings)
        summary.rows_by_table["statements"] += 1
        summary.issues_by_check.update(i.check_name for i in stmt.issues)


def parse_file_many(
    path: Path, registry: ParserRegistry, llm: LLMFallback | None
) -> list[ParsedStatement]:
    """Every statement in the file (one per account), LLM fallback applied to each."""
    stmts = registry.parser_for(path).parse_many(Path(path))
    for stmt in stmts:
        if stmt.unparsed_sections and llm is not None:
            apply_llm_fallback(stmt, llm)
    return stmts


def parse_file(path: Path, registry: ParserRegistry, llm: LLMFallback | None) -> ParsedStatement:
    stmt = registry.parse(path)
    if stmt.unparsed_sections and llm is not None:
        apply_llm_fallback(stmt, llm)
    return stmt


def load_directory(
    directory: Path,
    url: str | None = None,
    *,
    registry: ParserRegistry | None = None,
    llm: LLMFallback | None = None,
    suffixes: Iterable[str] = STATEMENT_SUFFIXES,
    repo_root: Path | None = None,  # accepted for ledger.db.testing; paths are derived
    validate: bool = True,
    user_id: int | None = None,
) -> LoadSummary:
    """Load every statement under `directory` as `user_id` (default: the demo user).

    `url` must be the owner's URL: the shared securities master is loaded first, then the
    connection switches to the RLS-bound role for everything the user owns (D-40)."""
    registry = registry or default_registry()
    llm = llm or LLMFallback.from_env()
    summary = LoadSummary()
    with psycopg.connect(libpq_url(url or database_url())) as conn:
        master = Path(directory) / "reference" / "securities.json"
        if master.exists():
            load_reference_securities(conn, master)
        uid = user_id if user_id is not None else demo_user_id(conn)
        conn.commit()
        as_user(conn, uid)
        for path in find_statement_files(directory, suffixes):
            try:
                stmts = parse_file_many(path, registry, llm)
            except Exception as e:  # report and continue with the other files
                summary.errors.append(f"{path}: {type(e).__name__}: {e}")
                continue
            try:
                # store_statements runs in its own transaction: an error rolls back this file
                # only; earlier files stay committed and later files still load.
                by_method = store_statements(
                    conn, stmts, sha256=_sha256(path), file_format=path.suffix.lstrip(".").lower()
                )
            except Exception as e:  # any error: this file is rolled back, the rest still load
                summary.errors.append(f"{path}: could not store: {type(e).__name__}: {e}")
                continue
            summary.files_loaded += 1
            summary.rows_by_method.update(by_method)
            _count_statements(summary, stmts)
        if validate:
            summary.validation_by_check = run_validation(conn)
    summary.rows_by_method = Counter(dict(summary.rows_by_method))
    return summary
