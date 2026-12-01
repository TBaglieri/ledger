"""Extraction accuracy: parsed output vs fixtures/truth (I-08).

Matching: a parsed record matches the truth record of the same kind at the same location
(page, line_or_row); balances match by role (opening/closing). Each (record, field) pair is
one cell:
- precision(field) = correct cells / parsed records   (wrong values and spurious records hurt)
- recall(field)    = correct cells / truth records    (wrong values and missed records hurt)
Per method: precision groups by the parsed record's extraction_method, recall by the truth
record's extraction_hint. A record is correct when every compared field is correct.

Run: `uv run python -m ledger.ingest.accuracy` → reports/extraction_accuracy.md
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from ledger.ingest.models import ParsedBalance, ParsedHolding, ParsedStatement, ParsedTransaction

REPO_ROOT = Path(__file__).resolve().parents[2]

TXN_FIELDS = (
    "date",
    "date_raw",
    "timestamp_utc",
    "timestamp_raw",
    "type",
    "symbol",
    "description",
    "quantity",
    "price",
    "amount",
    "currency",
    "fee",
    "fee_currency",
    "counterparty_account_id",
    "split_ratio",
    "raw_text",
)
HOLDING_FIELDS = (
    "as_of",
    "symbol",
    "description",
    "quantity",
    "price",
    "market_value",
    "cost_basis",
    "currency",
    "asset_class",
    "raw_text",
)
BALANCE_FIELDS = ("amount", "currency", "as_of", "raw_text")
DECIMAL_FIELDS = {"quantity", "price", "amount", "fee", "market_value", "cost_basis"}


@dataclass(frozen=True)
class Cell:
    source_file: str
    kind: str  # transaction | holding | balance
    record: str  # truth id, balance role, or "parsed@page:line" for spurious records
    location: tuple[int | None, int]
    field: str
    truth_hint: str | None  # None: parsed record with no truth counterpart
    parsed_method: str | None  # None: truth record that was not parsed
    expected: Any
    got: Any
    correct: bool


def _shape(value: Any) -> Any:
    """Parsed value → the truth JSON representation."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return value.isoformat()
    return value


def _equal(field: str, expected: Any, got: Any) -> bool:
    if expected is None or got is None:
        return expected is None and got is None
    if field in DECIMAL_FIELDS:
        try:
            return Decimal(str(expected)) == Decimal(str(got))
        except InvalidOperation:
            return False
    return expected == got


def _parsed_value(rec: ParsedTransaction | ParsedHolding | ParsedBalance, field: str) -> Any:
    if field == "raw_text":
        return rec.provenance.raw_text
    return _shape(getattr(rec, field, None))


def _loc(rec: Any) -> tuple[int | None, int]:
    return (rec.provenance.page, rec.provenance.line_or_row)


def _by_parsed_loc(records: Iterable[Any]) -> dict[Any, Any]:
    """Parsed records keyed by location. The first record at a location is the one compared
    with truth; any further one gets its own key (page, line, n), so it counts as spurious
    instead of silently replacing the first (CR-07)."""
    out: dict[Any, Any] = {}
    for r in records:
        key: tuple[Any, ...] = _loc(r)
        n = 0
        while key in out:
            n += 1
            key = (*_loc(r), n)
        out[key] = r
    return out


def _compare(
    src: str,
    kind: str,
    fields: Sequence[str],
    truth: dict[Any, dict],
    parsed: dict[Any, Any],
) -> list[Cell]:
    cells = []
    for key in list(truth) + [k for k in parsed if k not in truth]:
        t, p = truth.get(key), parsed.get(key)
        if t is not None:
            loc_d = t["location"]
            loc = (loc_d["page"], loc_d["line_or_row"])
            name = t.get("id", str(key))
        else:
            loc = _loc(p)
            name = f"parsed@{loc[0]}:{loc[1]}" + (f"#{key[2] + 1}" if len(key) > 2 else "")
        for f in fields:
            exp = t.get(f) if t is not None else None
            got = _parsed_value(p, f) if p is not None else None
            cells.append(
                Cell(
                    src,
                    kind,
                    name,
                    loc,
                    f,
                    t["extraction_hint"] if t is not None else None,
                    p.provenance.extraction_method if p is not None else None,
                    exp,
                    got,
                    t is not None and p is not None and _equal(f, exp, got),
                )
            )
    return cells


def compare_statement(truth: dict, stmt: ParsedStatement) -> list[Cell]:
    src = truth["source_file"]

    def by_loc(records: Iterable[dict]) -> dict[Any, dict]:
        return {(r["location"]["page"], r["location"]["line_or_row"]): r for r in records}

    cells = _compare(
        src,
        "transaction",
        TXN_FIELDS,
        by_loc(truth["transactions"]),
        _by_parsed_loc(stmt.transactions),
    )
    cells += _compare(
        src,
        "holding",
        HOLDING_FIELDS,
        by_loc(truth["holdings"]),
        _by_parsed_loc(stmt.holdings),
    )
    tb = {k: truth[k] for k in ("opening_balance", "closing_balance") if truth.get(k)}
    pb = {
        k: v
        for k, v in (
            ("opening_balance", stmt.opening_balance),
            ("closing_balance", stmt.closing_balance),
        )
        if v is not None
    }
    cells += _compare(src, "balance", BALANCE_FIELDS, tb, pb)
    return cells


def _ratio(n: int, d: int) -> Decimal | None:
    return Decimal(n) / Decimal(d) if d else None


@dataclass(frozen=True)
class FieldMetric:
    kind: str
    field: str
    correct: int
    parsed: int
    truth: int

    @property
    def precision(self) -> Decimal | None:
        return _ratio(self.correct, self.parsed)

    @property
    def recall(self) -> Decimal | None:
        return _ratio(self.correct, self.truth)


def field_metrics(cells: Iterable[Cell]) -> list[FieldMetric]:
    acc: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    for c in cells:
        a = acc[(c.kind, c.field)]
        a[0] += c.correct
        a[1] += c.parsed_method is not None
        a[2] += c.truth_hint is not None
    return [FieldMetric(k, f, *v) for (k, f), v in acc.items()]


@dataclass(frozen=True)
class MethodMetric:
    method: str
    records_parsed: int  # parsed records with this extraction_method
    records_correct: int  # ... of which fully correct
    records_truth: int  # truth records with this extraction_hint
    truth_correct: int  # ... of which fully correct
    cells_parsed: int
    cells_parsed_correct: int
    cells_truth: int
    cells_truth_correct: int

    @property
    def record_precision(self) -> Decimal | None:
        return _ratio(self.records_correct, self.records_parsed)

    @property
    def record_recall(self) -> Decimal | None:
        return _ratio(self.truth_correct, self.records_truth)

    @property
    def field_precision(self) -> Decimal | None:
        return _ratio(self.cells_parsed_correct, self.cells_parsed)

    @property
    def field_recall(self) -> Decimal | None:
        return _ratio(self.cells_truth_correct, self.cells_truth)


def method_metrics(cells: Iterable[Cell]) -> list[MethodMetric]:
    records: dict[tuple[str, str, str], list[Cell]] = defaultdict(list)
    cells = list(cells)
    for c in cells:
        records[(c.source_file, c.kind, c.record)].append(c)
    out = []
    for m in ("rule", "llm"):
        rp = [r for r in records.values() if r[0].parsed_method == m]
        rt = [r for r in records.values() if r[0].truth_hint == m]
        cp = [c for c in cells if c.parsed_method == m]
        ct = [c for c in cells if c.truth_hint == m]
        out.append(
            MethodMetric(
                m,
                len(rp),
                sum(all(c.correct for c in r) for r in rp),
                len(rt),
                sum(all(c.correct for c in r) for r in rt),
                len(cp),
                sum(c.correct for c in cp),
                len(ct),
                sum(c.correct for c in ct),
            )
        )
    return out


# ---------------------------------------------------------------- report


def _pct(x: Decimal | None) -> str:
    return "n/a" if x is None else f"{(x * 100).quantize(Decimal('0.1'))}%"


def _fmt(v: Any) -> str:
    s = "∅" if v is None else str(v)
    return "`" + s.replace("\n", "⏎").replace("|", "\\|").replace("`", "'") + "`"


def render_report(
    cells: list[Cell],
    *,
    files: Sequence[str],
    notes: Sequence[str] = (),
    llm_measured: bool = True,
) -> str:
    lines = [
        "# Extraction accuracy",
        "",
        "Generated by `uv run python -m ledger.ingest.accuracy` (do not edit by hand). Parsed "
        "output of every statement in `fixtures/statements/` is compared field by field with "
        "`fixtures/truth/`. Records are matched by location (page, line); balances by role.",
        "",
        "- **Precision** = correct values / values the parser produced "
        "(wrong values and spurious records count against it).",
        "- **Recall** = correct values / values in the truth "
        "(wrong values and missed records count against it).",
        "- Per method: precision groups by the parsed record's `extraction_method`, recall by "
        "the truth record's `extraction_hint`.",
        "",
        f"Files compared: {len(files)}. Truth records: "
        f"{len({(c.source_file, c.kind, c.record) for c in cells if c.truth_hint})}. "
        f"Parsed records: "
        f"{len({(c.source_file, c.kind, c.record) for c in cells if c.parsed_method})}.",
        "",
    ]
    for n in notes:
        lines.append(f"> {n}")
    if notes:
        lines.append("")
    return "\n".join(lines) + "\n" + render_body(cells, files, llm_measured=llm_measured)


NOT_MEASURED = "not measured (no API key)"


def render_body(cells: list[Cell], files: Sequence[str], *, llm_measured: bool = True) -> str:
    """Per-method, per-field, per-file tables and the mismatch list (## headings)."""
    fm = sorted(field_metrics(cells), key=lambda m: (m.kind, m.field))
    mm = method_metrics(cells)
    lines: list[str] = [
        "## Per method",
        "",
        "| Method | Records parsed | Record precision | Truth records | Record recall "
        "| Field precision | Field recall |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    unmeasured: list[str] = []
    for m in mm:
        if m.method == "llm" and not llm_measured and m.records_parsed == 0:
            unmeasured = sorted(
                {f"`{Path(c.source_file).name}` {c.record}" for c in cells if c.truth_hint == "llm"}
            )
            lines.append(
                f"| llm | 0 | {NOT_MEASURED} | {m.records_truth} | {NOT_MEASURED} | "
                f"{NOT_MEASURED} | {NOT_MEASURED} |"
            )
            continue
        lines.append(
            f"| {m.method} | {m.records_parsed} | {_pct(m.record_precision)} "
            f"({m.records_correct}/{m.records_parsed}) | {m.records_truth} | "
            f"{_pct(m.record_recall)} ({m.truth_correct}/{m.records_truth}) | "
            f"{_pct(m.field_precision)} | {_pct(m.field_recall)} |"
        )
    if unmeasured:
        lines += [
            "",
            "The LLM fallback could not run (no `ANTHROPIC_API_KEY`, no cached result), so "
            "llm-method accuracy is not measured. Records needing it, reported as "
            "`llm_unavailable` instead of being guessed: " + ", ".join(unmeasured) + ".",
        ]
    lines += [
        "",
        "## Per field",
        "",
        "| Kind | Field | Correct | Parsed | Truth | Precision | Recall |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for f in fm:
        lines.append(
            f"| {f.kind} | {f.field} | {f.correct} | {f.parsed} | {f.truth} | "
            f"{_pct(f.precision)} | {_pct(f.recall)} |"
        )
    lines += [
        "",
        "## Per file",
        "",
        "| File | Truth records | Parsed records | Fully correct |",
        "|---|---:|---:|---:|",
    ]
    recs: dict[tuple[str, str, str], list[Cell]] = defaultdict(list)
    for c in cells:
        recs[(c.source_file, c.kind, c.record)].append(c)
    for f in files:
        rs = [r for k, r in recs.items() if k[0] == f]
        lines.append(
            f"| `{f}` | {sum(1 for r in rs if r[0].truth_hint)} | "
            f"{sum(1 for r in rs if r[0].parsed_method)} | "
            f"{sum(all(c.correct for c in r) for r in rs)} |"
        )

    def where(c: Cell) -> str:
        return f"`{Path(c.source_file).name}` | {c.location[0] or ''} | {c.location[1]}"

    order = sorted(
        recs.items(), key=lambda kv: (kv[0][0], kv[1][0].location[0] or 0, kv[1][0].location[1])
    )
    missed = [r for _, r in order if r[0].parsed_method is None]
    spurious = [r for _, r in order if r[0].truth_hint is None]
    wrong = [
        c for _, r in order if r[0].parsed_method and r[0].truth_hint for c in r if not c.correct
    ]
    lines += [
        "",
        f"## Mismatches ({len(missed)} missed records, {len(spurious)} spurious records, "
        f"{len(wrong)} wrong values)",
        "",
    ]
    if not (missed or spurious or wrong):
        lines.append("None: every value matches the truth.")
    if missed:
        lines += [
            "### Missed records (in truth, not extracted)",
            "",
            "| File | Page | Line | Record | Kind | Hint | Truth raw_text |",
            "|---|---:|---:|---|---|---|---|",
        ]
        for r in missed:
            raw = next((c.expected for c in r if c.field == "raw_text"), None)
            lines.append(
                f"| {where(r[0])} | {r[0].record} | {r[0].kind} | {r[0].truth_hint} | {_fmt(raw)} |"
            )
        lines.append("")
    if spurious:
        lines += [
            "### Spurious records (extracted, not in truth)",
            "",
            "| File | Page | Line | Kind | Method | raw_text |",
            "|---|---:|---:|---|---|---|",
        ]
        for r in spurious:
            raw = next((c.got for c in r if c.field == "raw_text"), None)
            lines.append(f"| {where(r[0])} | {r[0].kind} | {r[0].parsed_method} | {_fmt(raw)} |")
        lines.append("")
    if wrong:
        lines += [
            "### Wrong values",
            "",
            "| File | Page | Line | Record | Field | Hint | Method | Expected | Got |",
            "|---|---:|---:|---|---|---|---|---|---|",
        ]
        for c in wrong:
            lines.append(
                f"| {where(c)} | {c.record} | {c.field} | {c.truth_hint} | {c.parsed_method} | "
                f"{_fmt(c.expected)} | {_fmt(c.got)} |"
            )
    return "\n".join(lines) + "\n"


FROZEN_START = "<!-- holdout-first-run:start (frozen by I-10/D-24: never edit or regenerate) -->"
FROZEN_END = "<!-- holdout-first-run:end -->"


def _demote(md: str) -> str:
    """Push every heading one level down (## → ###) to nest a body under a section."""
    return "\n".join("#" + ln if ln.startswith("##") else ln for ln in md.split("\n"))


def _counts(cells: list[Cell], files: Sequence[str]) -> str:
    t = len({(c.source_file, c.kind, c.record) for c in cells if c.truth_hint})
    p = len({(c.source_file, c.kind, c.record) for c in cells if c.parsed_method})
    return f"Files compared: {len(files)}. Truth records: {t}. Parsed records: {p}."


def extract_frozen_block(report: str) -> str | None:
    start, end = report.find(FROZEN_START), report.find(FROZEN_END)
    if start < 0 or end < 0:
        return None
    return report[start : end + len(FROZEN_END)]


Evaluation = tuple[list[Cell], list[str], list[str]]  # cells, files, parse errors


def render_full(
    dev_cells: list[Cell],
    dev_files: Sequence[str],
    notes: Sequence[str],
    *,
    holdout: Evaluation | None,
    frozen: str | None,
    commit: str,
    run_date: str,
    llm_measured: bool = True,
) -> str:
    """Dev report, then the held-out section: the frozen first-run block (created from this
    run's held-out results only when none exists yet) and the current held-out results."""
    out = render_report(dev_cells, files=dev_files, notes=notes, llm_measured=llm_measured)
    if holdout is None and frozen is None:
        return out
    parts = [
        "",
        "## Held-out set (D-24)",
        "",
        "Statements in `fixtures/holdout/` use the same institution layouts as the dev set but "
        "were never used to develop the parsers. The first-run block below was recorded the "
        "first time the parsers saw these files and is never overwritten; later results "
        "appear under *Current*.",
        "",
    ]
    if frozen is None:
        assert holdout is not None
        cells, files, errors = holdout
        err = "".join(f"> Parse error: {e}\n" for e in errors)
        body = _demote(render_body(cells, files, llm_measured=llm_measured))
        frozen = (
            f"{FROZEN_START}\n### First run (frozen): code commit `{commit}`, {run_date}\n\n"
            f"{_counts(cells, files)}\n\n{err}{body}{FROZEN_END}"
        )
    parts.append(frozen)
    if holdout is not None:
        cells, files, errors = holdout
        err = "".join(f"> Parse error: {e}\n" for e in errors)
        parts += [
            "",
            f"### Current (after fixes): code commit `{commit}`, {run_date}",
            "",
            _counts(cells, files),
            "",
            err + _demote(render_body(cells, files, llm_measured=llm_measured)),
        ]
    else:
        parts += ["", "_Run with `--holdout` for current held-out numbers._", ""]
    return out + "\n".join(parts)


def _empty_statement(src: str) -> ParsedStatement:
    from ledger.ingest.models import ParsedAccount

    return ParsedStatement(
        source_file=src,
        file_type="pdf",
        institution="",
        parser="none",
        account=ParsedAccount("?", "?", "USD", "brokerage"),
        period_start=None,
        period_end=None,
        timezone=None,
    )


EXTRA_SETS = (("Fidelity CSV (Phase C)", "fixtures/fidelity/"),)


def render_extra_section(
    evaluation: Evaluation, *, title: str, folder: str, llm_measured: bool = True
) -> str:
    """A section for a format added after the held-out run (its own synthetic set + truth)."""
    cells, files, errors = evaluation
    err = "".join(f"> Parse error: {e}\n" for e in errors)
    return "\n".join(
        [
            "",
            f"## Additional formats: {title}",
            "",
            f"Synthetic statements and hand-verified truth in `{folder}`. These formats were "
            "added after the held-out run, so this is a development score, not a blind one.",
            "",
            _counts(cells, files),
            "",
            err + _demote(render_body(cells, files, llm_measured=llm_measured)),
        ]
    )


def evaluate(truth_dir: Path, llm: Any) -> Evaluation:
    """Parse every statement that has a truth file in `truth_dir` and compare. A file that
    fails to parse counts as entirely missed (and is listed), it never aborts the report."""
    from ledger.ingest.loader import parse_file
    from ledger.ingest.registry import default_registry

    registry = default_registry()
    cells: list[Cell] = []
    files: list[str] = []
    errors: list[str] = []
    for tf in sorted(p for p in truth_dir.glob("*.json") if p.name != "schema.json"):
        truth = json.loads(tf.read_text())
        src = truth["source_file"]
        files.append(src)
        path = REPO_ROOT / src
        if not path.exists():  # truth may name the dev-style path; look next to truth_dir
            path = truth_dir.parent / "statements" / Path(src).name
        try:
            stmt = parse_file(path, registry, llm)
        except Exception as e:
            errors.append(f"{path.name}: {type(e).__name__}: {e}")
            stmt = _empty_statement(src)
        cells += compare_statement(truth, stmt)
    return cells, files, errors


def _git_commit() -> str:
    import subprocess

    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", "ledger/ingest"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        return sha + ("+uncommitted-ingest-changes" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    from datetime import date as _date

    from ledger.ingest.llm_fallback import LLMFallback

    ap = argparse.ArgumentParser(prog="python -m ledger.ingest.accuracy")
    ap.add_argument("--holdout", action="store_true", help="also evaluate fixtures/holdout/")
    args = ap.parse_args(argv)

    llm = LLMFallback.from_env()
    notes: list[str] = []
    if llm.client is None:
        notes.append(
            "ANTHROPIC_API_KEY is not set: sections needing the LLM fallback were only "
            "extracted if cached in `.cache/llm/`; the rest count as recall misses (D-02)."
        )
    notes.append(
        "Fields are compared exactly. For prose (llm) records the truth `description` is a "
        "human summary, so an LLM description rarely matches it word for word; judge llm "
        "records on the numeric and date fields."
    )
    dev_cells, dev_files, dev_errors = evaluate(REPO_ROOT / "fixtures" / "truth", llm)
    notes += [f"Parse error: {e}" for e in dev_errors]
    out = REPO_ROOT / "reports" / "extraction_accuracy.md"
    frozen = extract_frozen_block(out.read_text()) if out.exists() else None
    holdout = evaluate(REPO_ROOT / "fixtures" / "holdout" / "truth", llm) if args.holdout else None
    extras = [
        (title, folder, evaluate(REPO_ROOT / folder / "truth", llm))
        for title, folder in EXTRA_SETS
    ]
    out.write_text(
        render_full(
            dev_cells,
            dev_files,
            notes,
            holdout=holdout,
            frozen=frozen,
            commit=_git_commit(),
            run_date=_date.today().isoformat(),
            llm_measured=llm.client is not None,
        )
        + "".join(
            render_extra_section(ev, title=t, folder=f, llm_measured=llm.client is not None)
            for t, f, ev in extras
        )
    )
    labelled = [("dev", dev_cells), ("holdout", holdout[0] if holdout else None)]
    labelled += [(f, ev[0]) for _, f, ev in extras]
    for label, cells in labelled:
        if cells is None:
            continue
        for m in method_metrics(cells):
            print(
                f"{label} {m.method}: record precision {_pct(m.record_precision)}, "
                f"record recall {_pct(m.record_recall)}"
            )
    if holdout and frozen is None:
        print("held-out first run recorded (frozen from now on)")
    print(f"wrote {out.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
