"""Derived views computed in Python with Decimal (never floats, never in the LLM or the browser).

Rules that keep the numbers honest:
- A holding with no market value is excluded from sums and reported as such, never counted as 0.
- A date where an account with earlier history has no snapshot is marked incomplete.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

from api.models import (
    AccountValue,
    ExcludedHolding,
    ExposureBy,
    ExposureItem,
    ExposureResponse,
    Holding,
    HoldingsResponse,
    ValueOverTime,
    ValuePoint,
)
from api.repository import Repository

BASE_CURRENCY = "USD"
_WEIGHT_Q = Decimal("0.0001")

ASSET_CLASS_LABELS = {
    "equity": "US equity",
    "international_equity": "International equity",
    "bond": "Bonds",
    "crypto": "Crypto",
    "cash": "Cash",
    "unknown": "Unclassified",
}


def latest_snapshot_date(repo: Repository) -> date | None:
    rows = repo.list_snapshot_holdings()
    return max((h.as_of for h in rows), default=None)


def holdings_as_of(repo: Repository, as_of: date, account_id: int | None) -> HoldingsResponse:
    rows = repo.list_holdings_as_of(as_of, account_id)
    known = [h.market_value for h in rows if h.market_value is not None]
    missing = len(rows) - len(known)
    return HoldingsResponse(
        as_of=as_of,
        holdings=rows,
        total_value=sum(known, Decimal(0)) if rows else None,
        is_complete=missing == 0,
        missing_value_count=missing,
        currency=BASE_CURRENCY,
    )


def value_over_time(repo: Repository, account_id: int | None) -> ValueOverTime:
    rows = repo.list_snapshot_holdings(account_id)
    by_date: dict[date, list[Holding]] = defaultdict(list)
    first_seen: dict[int, date] = {}
    for h in rows:
        by_date[h.as_of].append(h)
        first_seen[h.account_id] = min(first_seen.get(h.account_id, h.as_of), h.as_of)

    points = []
    for d in sorted(by_date):
        holdings = by_date[d]
        per_account: dict[int, list[Holding]] = defaultdict(list)
        for h in holdings:
            per_account[h.account_id].append(h)
        accounts = []
        for acct_id in sorted(per_account):
            vals = [h.market_value for h in per_account[acct_id] if h.market_value is not None]
            accounts.append(
                AccountValue(account_id=acct_id, value=sum(vals, Decimal(0)) if vals else None)
            )
        missing_accounts = sorted(
            a for a, first in first_seen.items() if first < d and a not in per_account
        )
        missing_values = sum(1 for h in holdings if h.market_value is None)
        points.append(
            ValuePoint(
                date=d,
                value=sum((a.value for a in accounts if a.value is not None), Decimal(0)),
                accounts=accounts,
                is_complete=not missing_accounts and missing_values == 0,
                missing_account_ids=missing_accounts,
                missing_value_count=missing_values,
                has_llm_values=any(h.extraction_method == "llm" for h in holdings),
                issue_ids=sorted({i for h in holdings for i in h.issue_ids}),
            )
        )
    return ValueOverTime(currency=BASE_CURRENCY, points=points)


def exposure(repo: Repository, by: ExposureBy, as_of: date) -> ExposureResponse:
    rows = repo.list_holdings_as_of(as_of)
    account_names = {a.id: a.name for a in repo.list_accounts()}
    groups: dict[str, list[Holding]] = defaultdict(list)
    labels: dict[str, str] = {}
    excluded = []
    for h in rows:
        if h.market_value is None:
            excluded.append(
                ExcludedHolding(
                    holding_id=h.id,
                    symbol=h.symbol,
                    reason="No market value on the statement (unknown price)",
                )
            )
            continue
        if by == "asset_class":
            key, label = h.asset_class, ASSET_CLASS_LABELS[h.asset_class]
        elif by == "security":
            key, label = h.symbol, h.security_name
        else:
            key, label = str(h.account_id), account_names.get(h.account_id, str(h.account_id))
        groups[key].append(h)
        labels[key] = label

    values = {
        k: sum((h.market_value or Decimal(0) for h in g), Decimal(0)) for k, g in groups.items()
    }  # noqa: E501
    total = sum(values.values(), Decimal(0))
    items = [
        ExposureItem(
            key=k,
            label=labels[k],
            value=v,
            weight=(v / total).quantize(_WEIGHT_Q, ROUND_HALF_EVEN) if total else Decimal(0),
            holding_ids=[h.id for h in groups[k]],
            has_llm_values=any(h.extraction_method == "llm" for h in groups[k]),
            issue_ids=sorted({i for h in groups[k] for i in h.issue_ids}),
        )
        for k, v in values.items()
    ]
    items.sort(key=lambda i: (-i.value, i.key))
    return ExposureResponse(
        as_of=as_of, by=by, currency=BASE_CURRENCY, total=total, items=items, excluded=excluded
    )
