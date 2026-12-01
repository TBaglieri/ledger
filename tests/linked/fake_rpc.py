"""A synthetic Solana wallet served by an httpx.MockTransport (no network).

Wallet history, oldest first (fees are 5000 lamports = 0.000005 SOL):
  1. 2026-11-01 receive 1 SOL from someone else (they pay the fee)
  2. 2026-11-02 send 10 USDC (we pay the fee)
  3. 2026-11-03 swap 0.5 SOL for 42 of an unknown token (we pay the fee)
  4. 2026-11-04 a failed transaction (we pay the fee only)
Balances after: 1.999985 SOL, 100.5 USDC, 42 unknown tokens (+ one empty token account).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from ledger.linked.solana import TOKEN_PROGRAM, USDC_MINT, b58encode

WALLET = b58encode(bytes(range(1, 33)))
SENDER = b58encode(bytes(range(101, 133)))
OTHER = b58encode(bytes(range(201, 233)))
ACCT_USDC = b58encode(bytes([7] * 32))
ACCT_X = b58encode(bytes([8] * 32))
ACCT_EMPTY = b58encode(bytes([9] * 32))
MINT_X = b58encode(bytes([42] * 32))
MINT_EMPTY = b58encode(bytes([43] * 32))
SIGS = [f"sig{i}" + "A" * 80 for i in range(1, 5)]  # placeholder signatures
FEE = 5000
LAMPORTS = 1_999_985_000


def _ts(day: int) -> int:
    return int(datetime(2026, 11, day, 15, 0, tzinfo=UTC).timestamp())


def _keys(*pubkeys: str) -> list[dict[str, Any]]:
    return [{"pubkey": k, "signer": i == 0, "writable": True} for i, k in enumerate(pubkeys)]


def _tok(index: int, mint: str, owner: str, ui: str, decimals: int = 6) -> dict[str, Any]:
    return {
        "accountIndex": index,
        "mint": mint,
        "owner": owner,
        "uiTokenAmount": {"uiAmountString": ui, "decimals": decimals},
    }


def _tx(sig: str, day: int, keys: list[str], pre: list[int], post: list[int], **meta: Any) -> dict:
    return {
        "slot": 300_000_000 + day,
        "blockTime": _ts(day),
        "meta": {
            "err": meta.get("err"),
            "fee": FEE,
            "preBalances": pre,
            "postBalances": post,
            "preTokenBalances": meta.get("pre_tok", []),
            "postTokenBalances": meta.get("post_tok", []),
        },
        "transaction": {"signatures": [sig], "message": {"accountKeys": _keys(*keys)}},
    }


TXS = {
    SIGS[0]: _tx(
        SIGS[0],
        1,
        [SENDER, WALLET],
        [9_000_000_000, 1_500_000_000],
        [9_000_000_000 - 1_000_000_000 - FEE, 2_500_000_000],
    ),
    SIGS[1]: _tx(
        SIGS[1],
        2,
        [WALLET, ACCT_USDC, OTHER],
        [2_500_000_000, 0, 0],
        [2_500_000_000 - FEE, 0, 0],
        pre_tok=[_tok(1, USDC_MINT, WALLET, "110.5"), _tok(2, USDC_MINT, OTHER, "0")],
        post_tok=[_tok(1, USDC_MINT, WALLET, "100.5"), _tok(2, USDC_MINT, OTHER, "10")],
    ),
    SIGS[2]: _tx(
        SIGS[2],
        3,
        [WALLET, ACCT_X],
        [2_499_995_000, 0],
        [2_499_995_000 - 500_000_000 - FEE, 0],
        post_tok=[_tok(1, MINT_X, WALLET, "42", 0)],
    ),
    SIGS[3]: _tx(
        SIGS[3],
        4,
        [WALLET],
        [1_999_990_000],
        [1_999_990_000 - FEE],
        err={"InstructionError": [0, "Custom"]},
    ),
}


def _token_account(pubkey: str, mint: str, ui: str, decimals: int) -> dict[str, Any]:
    info = {
        "mint": mint,
        "owner": WALLET,
        "tokenAmount": {"uiAmountString": ui, "decimals": decimals},
    }
    return {"pubkey": pubkey, "account": {"data": {"parsed": {"info": info}}}}


def result_for(method: str, params: list[Any]) -> Any:
    if method == "getBalance":
        return {"context": {"slot": 1}, "value": LAMPORTS}
    if method == "getTokenAccountsByOwner":
        if params[1]["programId"] != TOKEN_PROGRAM:
            return {"context": {"slot": 1}, "value": []}
        return {
            "context": {"slot": 1},
            "value": [
                _token_account(ACCT_USDC, USDC_MINT, "100.5", 6),
                _token_account(ACCT_X, MINT_X, "42", 0),
                _token_account(ACCT_EMPTY, MINT_EMPTY, "0", 6),
            ],
        }
    if method == "getSignaturesForAddress":
        newest_first = sorted(TXS.values(), key=lambda t: -t["blockTime"])
        return [
            {
                "signature": t["transaction"]["signatures"][0],
                "slot": t["slot"],
                "blockTime": t["blockTime"],
                "err": t["meta"]["err"],
            }
            for t in newest_first
        ][: params[1].get("limit", 1000)]
    if method == "getTransaction":
        return TXS[params[0]]
    raise AssertionError(f"unexpected RPC method {method}")


def transport(fail: Callable[[str], int | None] | None = None) -> httpx.MockTransport:
    """`fail(method)` may return an HTTP status (e.g. 429) to send instead of the result."""

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        status = fail(body["method"]) if fail else None
        if status:
            return httpx.Response(status, json={"error": "rate limited"})
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": result_for(body["method"], body["params"]),
            },
        )

    return httpx.MockTransport(handle)


class FakePrices:
    def __init__(self, prices: dict[str, str] | None = None, error: Exception | None = None):
        self.prices = prices if prices is not None else {"SOL": "150", USDC_MINT: "1.00"}
        self.error = error

    def usd(self, mints: list[str]) -> dict[str, str]:
        if self.error:
            raise self.error
        return {k: v for k, v in self.prices.items() if k in mints or k == "SOL"}
