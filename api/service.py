"""Turns ledger.analytics results into API models.

No portfolio math lives here (D-16): values, totals, valuation and exposure come from analytics.
This layer selects which dates to ask for, adds labels, and annotates refs with how they were
extracted and which validation issues touch them. The one exception is ``_portfolio_totals``:
on a single as-of date, a per-currency sum of the account totals analytics computed. It never
crosses currencies (D-14) or dates (D-33).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from api.backend import Backend, Row
from api.models import (
    Account,
    AccountHoldings,
    AccountSeries,
    CashBalance,
    CurrencySum,
    CurrencyTotal,
    ExposureBy,
    ExposureCurrency,
    ExposureGroup,
    ExposureResponse,
    ExtractionMethod,
    HoldingsResponse,
    PortfolioTotal,
    Position,
    Provenance,
    ProvenanceResponse,
    RefKind,
    RefMeta,
    SeriesPoint,
    Transaction,
    TransactionsResponse,
    UnpricedItem,
    ValidationIssue,
    ValueOverTime,
)

ASSET_CLASS_LABELS = {
    "equity": "Equity",
    "etf": "ETFs",
    "bond": "Bonds",
    "crypto": "Crypto",
    "cash": "Cash",
    "unclassified": "Unclassified",
}


# ---------- annotation ----------


def _meta(refs: list[str], table: dict[str, Row]) -> RefMeta:
    methods: set[str] = set()
    issues: set[int] = set()
    for r in refs:
        m = table.get(r)
        if m:
            methods.update(m["extraction_methods"])
            issues.update(m["issue_ids"])
    return RefMeta(extraction_methods=sorted(methods), issue_ids=sorted(issues))  # type: ignore[arg-type]


def _all_refs(p: Row) -> list[str]:
    return list(p.get("refs") or []) + ([p["price_ref"]] if p.get("price_ref") else [])


# ---------- accounts ----------


def accounts(backend: Backend) -> list[Account]:
    return [
        Account(
            id=a["account_id"],
            institution=a["institution"],
            account_number=a["account_number"],
            name=a["account_name"],
            account_type=a.get("account_type"),
            kind=a["kind"],
            base_currency=a["base_currency"],
            coverage_start=a["coverage_start"],
            coverage_end=a["coverage_end"],
            transaction_count=a["transaction_count"],
        )
        for a in backend.accounts()
    ]


# ---------- holdings ----------


def _account_holdings(h: Row, v: Row, meta: dict[str, Row]) -> AccountHoldings:
    derived = h["kind"] == "transaction_only"
    positions = [
        Position(
            symbol=p["symbol"],
            asset_class=p.get("asset_class"),
            quantity=p["quantity"],
            price=p.get("price"),
            value=p.get("value"),
            currency=p.get("currency"),
            cost_basis=p.get("cost_basis"),
            valuation_method=p.get("valuation_method"),
            status=p["status"],
            derived=derived,
            price_ref=p.get("price_ref"),
            price_date=p.get("price_date"),
            refs=p["refs"],
            meta=_meta(_all_refs(p), meta),
        )
        for p in h.get("positions", [])
    ]
    cash = [
        CashBalance(
            currency=c["currency"],
            amount=c["amount"],
            as_of=c.get("as_of"),
            derived=derived,
            refs=c["refs"],
            meta=_meta(c["refs"], meta),
        )
        for c in h.get("cash", [])
    ]
    return AccountHoldings(
        account_id=h["account_id"],
        institution=h["institution"],
        account_number=h["account_number"],
        name=h["account_name"],
        kind=h["kind"],
        date=h["date"],
        status=h["status"],
        coverage_start=h.get("coverage_start"),
        coverage_end=h.get("coverage_end"),
        snapshot_as_of=h.get("snapshot_as_of"),
        positions=positions,
        cash=cash,
        totals=[
            CurrencyTotal(
                currency=t["currency"],
                securities_value=t["securities_value"],
                cash=t["cash"],
                total=t["total"],
                refs=t["refs"],
            )
            for t in v.get("by_currency", [])
        ],
        unpriced=v.get("unpriced", []),
        complete=v.get("complete", False),
        excluded_undated=h.get("excluded_undated", []),
    )


def _portfolio_totals(accts: list[AccountHoldings], on: date) -> list[PortfolioTotal]:
    """Per-currency sum of account totals on one date. Only called in as_of mode (D-33)."""
    by_cur: dict[str, list[tuple[AccountHoldings, Decimal | None]]] = defaultdict(list)
    for a in accts:
        if a.status != "ok":
            continue
        for t in a.totals:
            by_cur[t.currency].append((a, t.total))
    out = []
    for cur in sorted(by_cur):
        entries = by_cur[cur]
        incomplete = sorted(
            {a.account_id for a, total in entries if total is None or not a.complete}
        )
        out.append(
            PortfolioTotal(
                currency=cur,
                total=sum((t for _, t in entries if t is not None), Decimal(0)),
                complete=not incomplete,
                account_ids=sorted({a.account_id for a, _ in entries}),
                incomplete_account_ids=incomplete,
                date=on,
            )
        )
    return out


def holdings(backend: Backend, on: date | None, account_id: int | None) -> HoldingsResponse:
    """`on=None` is "latest": each account at its own last covered date (coverage_end)."""
    pairs: list[tuple[Row, Row]] = []
    if on is None:
        for a in backend.accounts():
            if account_id is not None and a["account_id"] != account_id:
                continue
            if a["coverage_end"] is None:
                continue
            h = backend.holdings_on(a["coverage_end"], a["account_id"])[0]
            v = backend.account_values(a["coverage_end"], a["account_id"])[0]
            pairs.append((h, v))
    else:
        values = {v["account_id"]: v for v in backend.account_values(on, account_id)}
        pairs = [(h, values[h["account_id"]]) for h in backend.holdings_on(on, account_id)]

    refs = [
        r
        for h, _ in pairs
        for item in h.get("positions", []) + h.get("cash", [])
        for r in _all_refs(item)
    ]
    meta = backend.ref_meta(sorted(set(refs)))
    accts = [_account_holdings(h, v, meta) for h, v in pairs]
    return HoldingsResponse(
        mode="latest" if on is None else "as_of",
        date=on,
        accounts=accts,
        totals=[] if on is None else _portfolio_totals(accts, on),
        accounts_with_data=sum(1 for a in accts if a.status == "ok"),
        account_count=len(accts),
    )


# ---------- series ----------


def value_over_time(backend: Backend, account_id: int | None) -> ValueOverTime:
    names = {a["account_id"]: a for a in backend.accounts()}
    grouped: dict[tuple[int, str], list[Row]] = defaultdict(list)
    for r in backend.value_series(account_id):
        grouped[(r["account_id"], r["currency"])].append(r)
    series = []
    for (acct_id, cur), rows in sorted(grouped.items()):
        a = names[acct_id]
        series.append(
            AccountSeries(
                account_id=acct_id,
                institution=a["institution"],
                account_number=a["account_number"],
                name=a["account_name"],
                kind=a["kind"],
                derived=a["kind"] == "transaction_only",
                currency=cur,
                points=[
                    SeriesPoint(
                        date=r["date"],
                        securities_value=r["securities_value"],
                        cash=r["cash"],
                        total=r["total"],
                        complete=r["complete"],
                        refs=sorted(set(r["refs"])),
                    )
                    for r in sorted(rows, key=lambda r: r["date"])
                ],
            )
        )
    return ValueOverTime(series=series)


# ---------- exposure ----------


def default_exposure_date(backend: Backend) -> date | None:
    ends = [a["coverage_end"] for a in backend.accounts() if a["coverage_end"] is not None]
    return max(ends) if ends else None


def exposure(backend: Backend, by: ExposureBy, on: date) -> ExposureResponse:
    raw = backend.exposure(by, on)
    refs = sorted({r for c in raw["by_currency"] for g in c["groups"] for r in g["refs"]})
    meta = backend.ref_meta(refs)

    def label(key: str) -> str:
        if by == "asset_class":
            return ASSET_CLASS_LABELS.get(key, key.replace("_", " ").capitalize())
        return key

    return ExposureResponse(
        by=by,
        date=raw["date"],
        by_currency=[
            ExposureCurrency(
                currency=c["currency"],
                total=c["total"],
                groups=[
                    ExposureGroup(
                        key=g["key"],
                        label=label(g["key"]),
                        value=g["value"],
                        percent=g.get("percent"),
                        refs=sorted(set(g["refs"])),
                        meta=_meta(g["refs"], meta),
                    )
                    for g in c["groups"]
                ],
            )
            for c in raw["by_currency"]
        ],
        unpriced=[UnpricedItem(**u) for u in raw["unpriced"]],
        excluded_accounts=raw["excluded_accounts"],
    )


# ---------- transactions / issues / provenance ----------


def _issue_ids_by_ref(backend: Backend) -> dict[str, list[int]]:
    out: dict[str, list[int]] = defaultdict(list)
    for i in backend.validation_issues():
        if i.get("ref"):
            out[i["ref"]].append(i["id"])
    return out


def transactions(
    backend: Backend,
    *,
    account_id: int | None,
    symbol: str | None,
    txn_type: str | None,
    start: date | None,
    end: date | None,
    flagged: bool | None,
    method: ExtractionMethod | None,
    limit: int,
) -> TransactionsResponse:
    raw = backend.transactions(
        account_id=account_id,
        symbol=symbol,
        txn_type=txn_type,
        start=start,
        end=end,
        flagged_only=bool(flagged),
        limit=limit,
    )
    issues = _issue_ids_by_ref(backend)
    rows: list[Row] = raw["transactions"]
    totals: list[CurrencySum] | None = [CurrencySum(**t) for t in raw["totals_by_currency"]]
    count = raw["count"]
    # Filters analytics doesn't offer: applied here, and totals are withheld rather than wrong.
    if method is not None or flagged is False:
        rows = [
            t
            for t in rows
            if (method is None or t["extraction_method"] == method)
            and (flagged is not False or not t["issues"])
        ]
        totals = None
        count = len(rows)
    return TransactionsResponse(
        count=count,
        returned=len(rows),
        undated_excluded=raw["undated_excluded"],
        totals_by_currency=totals,
        transactions=[
            Transaction(
                id=t["id"],
                ref=t["ref"],
                account_id=t["account_id"],
                institution=t["institution"],
                account_number=t["account_number"],
                date=t["txn_date"],
                date_raw=t.get("date_raw"),
                timestamp_utc=(
                    t["timestamp_utc"].strftime("%Y-%m-%dT%H:%M:%SZ")
                    if t.get("timestamp_utc")
                    else None
                ),
                type=t["txn_type"],
                symbol=t.get("symbol"),
                description=t.get("description"),
                quantity=t.get("quantity"),
                price=t.get("price"),
                amount=t.get("amount"),
                currency=t["currency"],
                fee=t.get("fee"),
                fee_currency=t.get("fee_currency"),
                counterparty_account_id=t.get("counterparty_account_id"),
                split_ratio=t.get("split_ratio"),
                source_file=t["source_file"],
                page=t.get("page"),
                line_or_row=t["line_or_row"],
                extraction_method=t["extraction_method"],
                issue_ids=sorted(issues.get(t["ref"], [])),
            )
            for t in rows
        ],
    )


_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def validation_issues(
    backend: Backend, severity: str | None, check: str | None
) -> list[ValidationIssue]:
    out = []
    for i in backend.validation_issues():
        if severity and i["severity"] != severity:
            continue
        if check and i["check_name"] != check:
            continue
        details: Any = i.get("details") or {}
        out.append(
            ValidationIssue(
                id=i["id"],
                check=i["check_name"],
                severity=i["severity"],
                message=i["message"],
                details=details if isinstance(details, dict) else {"value": details},
                account_id=i.get("account_id"),
                institution=i.get("institution"),
                account_number=i.get("account_number"),
                ref=i.get("ref"),
                source_file=i.get("source_file"),
                page=i.get("page"),
                line_or_row=i.get("line_or_row"),
            )
        )
    out.sort(key=lambda i: (_SEVERITY_ORDER.get(i.severity, 9), i.check, i.id))
    return out


def provenance(backend: Backend, kind: RefKind, record_id: int) -> ProvenanceResponse | None:
    ref = f"{kind}:{record_id}"
    row = backend.trace(ref)
    if row is None:
        return None
    return ProvenanceResponse(
        ref=ref,
        kind=kind,
        id=record_id,
        provenance=Provenance(
            id=row["provenance_id"],
            source_file=row["source_file"],
            page=row["page"],
            line_or_row=row["line_or_row"],
            extraction_method=row["extraction_method"],
            llm_model=row.get("llm_model"),
            raw_text=row["raw_text"],
        ),
    )
