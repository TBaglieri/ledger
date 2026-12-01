"""Solana wallets over JSON-RPC (read-only, public data). Works with any RPC endpoint
(`SOLANA_RPC_URL`, e.g. the public mainnet one or a Helius URL)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
KNOWN_MINTS = {
    USDC_MINT: ("USDC", "USD Coin"),
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": ("USDT", "Tether USD"),
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN": ("JUP", "Jupiter"),
    "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263": ("BONK", "Bonk"),
}
DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
DEFAULT_COINGECKO = "https://api.coingecko.com/api/v3"
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(raw: bytes) -> str:
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


def b58decode(text: str) -> bytes:
    n = 0
    for ch in text:
        i = _B58.find(ch)
        if i < 0:
            raise ValueError(f"not base58: {ch!r}")
        n = n * 58 + i
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\0" * (len(text) - len(text.lstrip("1"))) + body


def is_valid_solana_address(text: str) -> bool:
    if not isinstance(text, str) or not 32 <= len(text) <= 44:
        return False
    try:
        return len(b58decode(text)) == 32
    except ValueError:
        return False


def mint_symbol(mint: str) -> tuple[str, str]:
    """(symbol, name). Unknown mints get a short, unique placeholder symbol."""
    if mint == "SOL":
        return "SOL", "Solana"
    return KNOWN_MINTS.get(mint, (f"{mint[:4]}..{mint[-4:]}", f"Unknown token {mint}"))


class RpcError(Exception):
    pass


class SolanaRpc:
    def __init__(
        self,
        url: str,
        *,
        http: httpx.Client | None = None,
        max_signatures: int = 200,
        sleep: Callable[[float], None] = time.sleep,
        retries: int = 6,
        min_interval: float = 0.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`min_interval`: seconds between requests (the public RPC rate-limits bursts)."""
        self.url = url
        self.http = http or httpx.Client(timeout=30)
        self.max_signatures = max_signatures
        self.sleep = sleep
        self.retries = retries
        self.min_interval = min_interval
        self.clock = clock
        self._last: float | None = None

    @classmethod
    def from_env(cls) -> SolanaRpc:
        url = os.environ.get("SOLANA_RPC_URL") or DEFAULT_RPC
        default_gap = "0.4" if url == DEFAULT_RPC else "0"
        return cls(
            url,
            max_signatures=int(os.environ.get("SOLANA_MAX_SIGNATURES") or 200),
            min_interval=float(os.environ.get("SOLANA_RPC_MIN_INTERVAL") or default_gap),
        )

    def _pace(self) -> None:
        if self.min_interval and self._last is not None:
            wait = self.min_interval - (self.clock() - self._last)
            if wait > 0:
                self.sleep(wait)
        self._last = self.clock()

    def call(self, method: str, params: list[Any]) -> Any:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        status = None
        for attempt in range(self.retries):
            self._pace()
            retry_after = None
            try:
                r = self.http.post(self.url, json=body)
            except httpx.HTTPError as e:
                status = type(e).__name__
            else:
                ra = r.headers.get("Retry-After", "")
                retry_after = float(ra) if ra.replace(".", "", 1).isdigit() else None
                status = r.status_code
                if r.status_code == 200:
                    data = r.json()
                    if data.get("error"):
                        raise RpcError(f"{method}: {data['error'].get('message', data['error'])}")
                    return data.get("result")
                if r.status_code not in (429, 500, 502, 503, 504):
                    raise RpcError(f"{method}: HTTP {r.status_code}")
            if attempt < self.retries - 1:
                self.sleep(min(retry_after, 60.0) if retry_after else min(2**attempt, 16))
        raise RpcError(f"{method}: HTTP {status} after {self.retries} tries")

    def balance(self, address: str) -> int:
        return int(self.call("getBalance", [address])["value"])

    def token_accounts(self, address: str) -> list[dict]:
        out = []
        for program in (TOKEN_PROGRAM, TOKEN_2022_PROGRAM):
            res = self.call(
                "getTokenAccountsByOwner",
                [address, {"programId": program}, {"encoding": "jsonParsed"}],
            )
            out += res["value"]
        return out

    def signatures(self, address: str) -> list[dict]:
        return self.call("getSignaturesForAddress", [address, {"limit": self.max_signatures}])

    def transaction(self, signature: str) -> dict | None:
        return self.call(
            "getTransaction",
            [signature, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}],
        )


class PriceSource(Protocol):
    def usd(self, mints: list[str]) -> dict[str, str]:
        """USD prices as decimal strings, keyed "SOL" and by mint address."""
        ...


class CoinGeckoPrices:
    def __init__(self, base: str = DEFAULT_COINGECKO, *, http: httpx.Client | None = None):
        self.base = base.rstrip("/")
        self.http = http or httpx.Client(timeout=20)
        key = os.environ.get("COINGECKO_API_KEY")
        self.headers = {"x-cg-demo-api-key": key} if key else {}

    @classmethod
    def from_env(cls) -> CoinGeckoPrices:
        return cls(os.environ.get("COINGECKO_URL") or DEFAULT_COINGECKO)

    def usd(self, mints: list[str]) -> dict[str, str]:
        out: dict[str, str] = {}
        r = self.http.get(
            f"{self.base}/simple/price",
            params={"ids": "solana", "vs_currencies": "usd", "precision": "full"},
            headers=self.headers,
        )
        r.raise_for_status()
        if (sol := r.json().get("solana", {}).get("usd")) is not None:
            out["SOL"] = str(sol)
        if mints:
            r = self.http.get(
                f"{self.base}/simple/token_price/solana",
                params={"contract_addresses": ",".join(mints), "vs_currencies": "usd"},
                headers=self.headers,
            )
            r.raise_for_status()
            by_lower = {k.lower(): v for k, v in r.json().items()}
            for m in mints:
                if (p := by_lower.get(m.lower(), {}).get("usd")) is not None:
                    out[m] = str(p)
        return out


class SolanaSource:
    kind = "solana"

    def __init__(self, rpc: SolanaRpc, prices: PriceSource) -> None:
        self.rpc, self.prices = rpc, prices

    def fetch(self, row: dict) -> tuple[list[dict], str | None]:
        """Header + one record per balance, token account and transaction (oldest first)."""
        address = row["address"]
        lamports = self.rpc.balance(address)
        tokens = self.rpc.token_accounts(address)
        sigs = self.rpc.signatures(address)
        txs = []
        for s in reversed(sigs):  # the RPC returns newest first
            tx = self.rpc.transaction(s["signature"])
            if tx is not None:
                txs.append({"record": "transaction", "signature": s["signature"], **tx})
        held = sorted(
            {
                t["account"]["data"]["parsed"]["info"]["mint"]
                for t in tokens
                if t["account"]["data"]["parsed"]["info"]["tokenAmount"]["uiAmountString"]
                not in ("0", "0.0")
            }
        )
        warning = None
        try:
            prices = self.prices.usd(held)
        except Exception as e:  # never fail a sync on prices: store unpriced instead
            prices, warning = {}, f"Prices unavailable, holdings stored unpriced: {e}"
        header = {
            "kind": "solana_wallet",
            "address": address,
            "label": row.get("label") or "Solana wallet",
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "rpc_url": self.rpc.url,
            "prices_usd": prices,
        }
        records = [{"record": "sol_balance", "lamports": lamports}]
        records += [{"record": "token_account", **t} for t in tokens]
        return [header, *records, *txs], warning
