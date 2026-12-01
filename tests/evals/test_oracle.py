"""AN-05 tool-path oracle: for every eval question, a scripted (non-LLM) sequence of MCP tool
calls produces an answer that the eval scorer marks correct.

The oracle only *selects and compares* values from tool results (it never adds, subtracts
or multiplies), mirroring the rule that all math happens in SQL/Python behind the tools. If
a question can't be answered this way, the tools are missing something; fix the tools,
never the expected answer. "unknown" questions must be backed by evidence in tool results
(out_of_coverage, no rows, a null value, a flagged issue), not by the oracle giving up.

Run: uv run pytest tests/evals -q -k oracle
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from typing import Any

import pytest
from mcp import Client

from evals.questions import Question, load_questions
from evals.scoring import Submission, score
from ledger.db.testing import demo_id, loaded_db_url  # noqa: F401
from ledger.mcp.server import create_server

QUESTIONS = load_questions()


class Tools:
    """Synchronous wrapper: one in-process MCP client call per tool invocation."""

    def __init__(self, server: Any) -> None:
        self.server = server
        self.calls: list[str] = []
        self._accounts: list[dict[str, Any]] | None = None

    def __call__(self, name: str, **args: Any) -> Any:
        async def go() -> Any:
            async with Client(self.server) as c:
                return await c.call_tool(name, {k: v for k, v in args.items() if v is not None})

        res = asyncio.run(go())
        self.calls.append(name)
        text = "".join(getattr(c, "text", "") for c in res.content)
        if res.is_error:
            raise AssertionError(f"{name}({args}) failed: {text}")
        return json.loads(text)

    @property
    def accounts(self) -> list[dict[str, Any]]:
        if self._accounts is None:
            self._accounts = self("list_accounts")
        return self._accounts

    def accounts_in(self, text: str) -> list[str]:
        """Account numbers mentioned in the question, in order of appearance."""
        hits = [(text.find(a["account_number"]), a["account_number"]) for a in self.accounts]
        return [n for i, n in sorted(hits) if i >= 0]


DATE = r"(\d{4}-\d{2}-\d{2})"
SYM = r"([A-Z][A-Z0-9]{1,9})"
Handler = Callable[[Tools, Question, "re.Match[str]"], Submission]
HANDLERS: list[tuple[re.Pattern[str], Handler]] = []


def handles(pattern: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        HANDLERS.append((re.compile(pattern), fn))
        return fn

    return deco


def ans(value: Any, unit: str | None = None) -> Submission:
    return Submission(answer=str(value), unit=unit)


def unknown(evidence: str) -> Submission:
    return Submission(answer="", is_unknown=True, explanation=evidence)


def one_account(t: Tools, q: Question) -> str:
    accts = t.accounts_in(q.question)
    assert len(accts) == 1, (q.id, accts)
    return accts[0]


def base_currency(t: Tools, acct: str) -> str:
    return next(a["base_currency"] for a in t.accounts if a["account_number"] == acct)


def statement_of(t: Tools, acct: str) -> dict[str, Any]:
    a = next(a for a in t.accounts if a["account_number"] == acct)
    [st] = a["statements"]
    return st


def holding_row(t: Tools, acct: str, on: str | None) -> dict[str, Any]:
    [h] = t("get_holdings", date=on, account=acct)
    return h


def position(h: dict[str, Any], sym: str) -> dict[str, Any]:
    return next(p for p in h["positions"] if p["symbol"] == sym)


def value_in(h: dict[str, Any], cur: str) -> dict[str, Any]:
    return next(v for v in h["value_by_currency"] if v["currency"] == cur)


def amount_sum(r: dict[str, Any], cur: str) -> str:
    return next((x["amount_sum"] for x in r["totals_by_currency"] if x["currency"] == cur), "0")


# ---------- lookup ----------


@handles(rf"What closing cash balance does the .* statement report as of {DATE}\?")
def _closing(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    st = statement_of(t, one_account(t, q))
    assert st["closing_as_of"] == m[1]
    return ans(st["closing_balance"], st["currency"])


@handles(rf"What was the opening cash balance of .* on {DATE}\?")
def _opening(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    st = statement_of(t, one_account(t, q))
    assert st["opening_as_of"] == m[1]
    return ans(st["opening_balance"], st["currency"])


@handles(rf"How many units of {SYM} did .* hold as of {DATE}\?")
def _units(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    return ans(position(holding_row(t, one_account(t, q), m[2]), m[1])["quantity"])


@handles(rf"at what price per unit was {SYM} bought on {DATE} \(UTC\)\?")
def _buy_price(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    r = t(
        "get_transactions",
        account=one_account(t, q),
        symbol=m[1],
        type="buy",
        start_date=m[2],
        end_date=m[2],
    )
    return ans(r["transactions"][0]["price"])


@handles(r"Which institution holds the account with id (\S+)\?")
def _institution(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    return ans(next(a["institution"] for a in t.accounts if a["account_number"] == m[1]))


@handles(r"What is the base currency of ")
def _base_currency(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    return ans(base_currency(t, one_account(t, q)))


# ---------- aggregation ----------


@handles(rf"What were the total ([A-Z]{{3}}) dividends received in .* between {DATE} and {DATE}")
def _dividends(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    acct = one_account(t, q)
    r = t("get_transactions", account=acct, type="dividend", start_date=m[2], end_date=m[3])
    if r["undated_excluded"]:
        # An undated dividend on this statement still belongs to its period: the account's
        # only statement is exactly that period, so query without the date filter.
        st = statement_of(t, acct)
        assert (st["period_start"], st["period_end"]) == (m[2], m[3])
        r = t("get_transactions", account=acct, type="dividend")
    return ans(amount_sum(r, m[1]), m[1])


@handles(r"What was the total of per-trade fees charged in ([A-Z]{3}) on transactions in ")
def _fees(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    r = t("get_transactions", account=one_account(t, q), limit=1)
    return ans(next(f["fee_sum"] for f in r["fees_by_currency"] if f["currency"] == m[1]))


@handles(r"How much was charged in standalone fee transactions in ")
def _fee_rows(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    acct = one_account(t, q)
    r = t("get_transactions", account=acct, type="fee", limit=1)
    total = amount_sum(r, base_currency(t, acct))
    return ans(total.lstrip("-"))  # a charge is reported as a positive amount


@handles(r"How many transaction rows does the .* export contain")
def _row_count(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    return ans(t("get_transactions", account=one_account(t, q), limit=1)["count"])


@handles(
    rf"What was the total market value of the (?:securities|([A-Z]{{3}})-denominated "
    rf"securities) held in .* as of {DATE}, excluding cash\?"
)
def _securities_value(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    acct = one_account(t, q)
    cur = m[1] or base_currency(t, acct)
    return ans(value_in(holding_row(t, acct, m[2]), cur)["securities_value"], cur)


@handles(r"Across all accounts, how many buy transactions are recorded")
def _buy_count(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    return ans(t("get_transactions", type="buy", limit=1)["count"])


@handles(rf"How much {SYM} did .* hold at the end of {DATE} \(UTC\), derived from its")
def _derived_qty(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    return ans(position(holding_row(t, one_account(t, q), m[2]), m[1])["quantity"])


# ---------- multi_step ----------


@handles(rf"Valuing it at the last trade price on or before {DATE}, what was the {SYM} position")
def _derived_value(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    p = position(holding_row(t, one_account(t, q), m[1]), m[2])
    assert p["valuation_method"] == "last_trade_price"
    return ans(p["value"], p["currency"])


@handles(rf"What was the total (?:([A-Z]{{3}}) )?value of .*\) on {DATE}\?")
def _account_value(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    acct = one_account(t, q)
    cur = m[1] or base_currency(t, acct)
    return ans(value_in(holding_row(t, acct, m[2]), cur)["total"], cur)


@handles(rf"By how much did the market value of .* change between {DATE} and {DATE}\?")
def _securities_change(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    acct = one_account(t, q)
    [p] = t("get_performance", start_date=m[1], end_date=m[2], account=acct)
    assert (p["start_date"], p["end_date"]) == (m[1], m[2])
    row = next(r for r in p["by_currency"] if r["currency"] == base_currency(t, acct))
    return ans(row["securities_change"])


_WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10}


def _split_text(t: Tools, sym: str) -> str:
    """Split rows if extracted; otherwise the unextracted prose kept in llm_unavailable."""
    r = t("get_transactions", symbol=sym, type="split")
    if r["count"]:
        return json.dumps(r["transactions"][0])
    issues = t("get_validation_issues", check="llm_unavailable")["issues"]
    texts = [i["raw_text"] for i in issues if i["raw_text"] and f"({sym})" in i["raw_text"]]
    assert texts, f"no split row and no llm_unavailable text for {sym}"
    return texts[0]


@handles(rf"{SYM} had a stock split in .* What was the split ratio")
def _split_ratio(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    text = _split_text(t, m[1])
    if (r := re.search(r'"split_ratio":\s*"(\d+:\d+)"', text)) is not None:
        return ans(r[1])
    w = re.search(r"\b(\w+)-for-(\w+)\b", text)
    assert w is not None
    return ans(f"{_WORD_NUM[w[1]]}:{_WORD_NUM[w[2]]}")


@handles(rf"How many additional {SYM} shares did the split add")
def _split_shares(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    text = _split_text(t, m[1])
    if (r := re.search(r'"quantity":\s*"([\d.]+)"', text)) is not None:
        return ans(r[1])
    n = re.search(r"\b(\d+) additional shares\b", text)
    assert n is not None
    return ans(n[1])


def _transfer(t: Tools, q: Question, sent_on: str) -> tuple[dict[str, Any], dict[str, Any]]:
    src = t.accounts_in(q.question)[-1] if "arrived in" in q.question else one_account(t, q)
    out = t(
        "get_transactions", account=src, type="transfer_out", start_date=sent_on, end_date=sent_on
    )["transactions"]
    [x] = out
    ins = t("get_transactions", account=x["counterparty_account_id"], type="transfer_in")
    [y] = [r for r in ins["transactions"] if r["counterparty_account_id"] == src]
    return x, y


@handles(rf"Money was transferred out of .* on {DATE} to another of my accounts")
def _transfer_date(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    _, y = _transfer(t, q, m[1])
    return ans(y["txn_date"])


@handles(rf"How much arrived in .* from the transfer that left .* on {DATE}\?")
def _transfer_amount(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    _, y = _transfer(t, q, m[1])
    return ans(y["amount"] if y["amount"] not in ("0", "0.00") else y["quantity"])


@handles(r"which single position \(symbol\) has the largest USD market value\?")
def _largest_position(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    best: tuple[str, str] | None = None
    for h in t("get_holdings"):  # each account at its own latest date
        if h["kind"] != "statement":
            continue
        for p in h["positions"]:
            if p["currency"] == "USD" and p["value"] is not None:
                if best is None or float(p["value"]) > float(best[1]):  # comparison only
                    best = (p["symbol"], p["value"])
    assert best is not None
    return ans(best[0])


@handles(r"Which brokerage account ended its most recent statement with the most cash\?")
def _most_cash(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    stmts = [s for a in t.accounts for s in a["statements"] if s["closing_balance"]]
    best = max(stmts, key=lambda s: float(s["closing_balance"]))  # comparison only
    return ans(best["institution"])


@handles(r"Across all crypto exchange exports, which calendar month \(UTC\) has the most")
def _busiest_month(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    r = t("get_transactions", account_kind="transaction_only", limit=1)
    best = max(r["count_by_month"], key=lambda x: x["n"])
    return ans(best["month"])


@handles(rf"Between {DATE} and {DATE}, what was the investment gain of ")
def _gain(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    acct = one_account(t, q)
    [p] = t("get_performance", start_date=m[1], end_date=m[2], account=acct)
    return ans(next(r["gain"] for r in p["by_currency"] if r["currency"] == base_currency(t, acct)))


@handles(rf"What was the simple return of .* between {DATE} and {DATE}")
def _return(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    acct = one_account(t, q)
    [p] = t("get_performance", start_date=m[1], end_date=m[2], account=acct)
    cur = base_currency(t, acct)
    return ans(next(r["simple_return"] for r in p["by_currency"] if r["currency"] == cur))


# ---------- flagged_data ----------

_CHECK_PHRASES = {
    "flagged as duplicates": "duplicate",
    "flagged for a missing date": "missing_date",
    "not in the securities master?": "unknown_security",
    "flagged for a currency mismatch": "currency_mismatch",
    "fail balance reconciliation": "reconciliation",
    "flagged for a negative holding": "negative_holding",
    "flagged for an invalid date": "invalid_date",
}


@handles(r"^Across all accounts, how many (?:transactions|rows|statements) ")
def _issue_count(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    check = next(c for p, c in _CHECK_PHRASES.items() if p in q.question)
    return ans(t("get_validation_issues", check=check)["count"])


def _issue(t: Tools, q: Question, check: str) -> dict[str, Any]:
    [i] = t("get_validation_issues", check=check, account=one_account(t, q))["issues"]
    return i


@handles(r"statement does not reconcile\. By how much")
def _reconciliation(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    return ans(_issue(t, q, "reconciliation")["details"]["expected_difference"])


@handles(r"Which symbol in .* is not in the securities master\?")
def _unknown_symbol(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    return ans(_issue(t, q, "unknown_security")["details"]["symbol"])


@handles(r"is in a currency other than the account's base currency\. Which currency\?")
def _mismatch_currency(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    return ans(_issue(t, q, "currency_mismatch")["details"]["currency"])


@handles(r"has a transaction flagged as a duplicate\. What is the cash amount")
def _duplicate_amount(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    rows = t("get_transactions", account=one_account(t, q), flagged_only=True)["transactions"]
    [d] = [r for r in rows if "duplicate" in r["issues"]]
    return ans(d["amount"])


@handles(r"Which institution's records contain a transaction with a missing date\?")
def _missing_date_institution(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    [i] = t("get_validation_issues", check="missing_date")["issues"]
    return ans(i["institution"])


# ---------- unknown: each needs evidence from the tools ----------


@handles(rf"What was the (?:cash balance|total market value) of .* on {DATE}\?")
def _out_of_coverage(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    h = holding_row(t, one_account(t, q), m[1])
    assert h["status"] == "out_of_coverage", h["status"]
    return unknown(f"{m[1]} is outside the account's coverage")


@handles(rf"What price per share did I pay for my {SYM} shares\?")
def _never_held(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    assert t("get_transactions", symbol=m[1], limit=1)["count"] == 0
    return unknown(f"no {m[1]} transactions")


@handles(r"How much did I receive in dividends during (\d{4})\?")
def _year_before_data(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    assert all(a["coverage_start"] > f"{m[1]}-12-31" for a in t.accounts)
    return unknown(f"no account has data in {m[1]}")


@handles(rf"What was the market value of my {SYM} position in .* on {DATE}\?")
def _unpriced(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    p = position(holding_row(t, one_account(t, q), m[2]), m[1])
    assert p["value"] is None and p["status"] == "unpriced"
    return unknown(f"{m[1]} is unpriced")


@handles(r"combined value of all my accounts, expressed in")
def _cross_currency(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    assert len(t("get_exposure", by="currency")["by_currency"]) > 1
    return unknown("several currencies and no FX rates")


@handles(rf"combined market value of all securities in .* on {DATE}, as a single")
def _mixed_snapshot(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    h = holding_row(t, one_account(t, q), m[1])
    assert len({p["currency"] for p in h["positions"]}) > 1
    return unknown("snapshot mixes currencies and no FX rates")


@handles(r"On what date did the .* for (-?[\d.]+) ([A-Z]{3}) in .* happen\?")
def _undated(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    rows = t("get_transactions", account=one_account(t, q), flagged_only=True)["transactions"]
    hits = [r for r in rows if r["amount"] == m[1] and r["currency"] == m[2]]
    assert hits and all(r["txn_date"] is None for r in hits)
    assert all({"missing_date", "invalid_date"} & set(r["issues"]) for r in hits)
    return unknown("the row's date is missing or invalid")


@handles(rf"What is the cost basis of {SYM} in .* as of {DATE}\?")
def _no_cost_basis(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    assert position(holding_row(t, one_account(t, q), m[2]), m[1])["cost_basis"] is None
    return unknown("the statement gives no cost basis")


@handles(rf"What asset class is {SYM} ")
def _unclassified(t: Tools, q: Question, m: re.Match[str]) -> Submission:
    issues = t("get_validation_issues", check="unknown_security")["issues"]
    assert any(i["details"].get("symbol") == m[1] for i in issues)
    return unknown(f"{m[1]} is not in the securities master")


# ---------- the test ----------


@pytest.fixture(scope="module")
def tools(loaded_db_url: str) -> Tools:  # noqa: F811
    return Tools(create_server(loaded_db_url, user_id=demo_id(loaded_db_url)))


def test_oracle_every_question_has_exactly_one_handler() -> None:
    for q in QUESTIONS:
        hits = [fn.__name__ for pat, fn in HANDLERS if pat.search(q.question)]
        assert len(hits) == 1, (q.id, q.question, hits)


@pytest.mark.parametrize("q", QUESTIONS, ids=lambda q: q.id)
def test_oracle_tool_path_reaches_expected_answer(tools: Tools, q: Question) -> None:
    [(pat, fn)] = [(p, f) for p, f in HANDLERS if p.search(q.question)]
    submission = fn(tools, q, pat.search(q.question))  # type: ignore[arg-type]
    result = score(q.expected, submission)
    assert result.correct, (q.id, q.question, submission, result.detail)
