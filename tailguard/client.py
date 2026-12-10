"""CoinGecko API client with three access modes.

Modes (picked automatically from the environment):

1. ``pro``     -- ``COINGECKO_API_KEY`` is set. Uses the CoinGecko Pro API
                  (https://pro-api.coingecko.com/api/v3) with the
                  ``x-cg-pro-api-key`` header. This is the mode the free
                  hackathon Analyst key runs in, and it unlocks the token
                  info endpoint (GT Score, mint/freeze authority, holders).
2. ``demo``    -- ``COINGECKO_DEMO_API_KEY`` is set. Uses the public API host
                  with the ``x-cg-demo-api-key`` header.
3. ``keyless`` -- no key at all. Onchain data is served by the keyless
                  GeckoTerminal public API (api.geckoterminal.com), which is
                  CoinGecko's onchain data platform and returns the same
                  Solana token/pool data in the same JSON:API shape; classic
                  market data comes from the keyless CoinGecko public API.
                  Fields that only exist behind a key (GT Score, mint/freeze
                  authority, holder distribution) come back as ``None`` and
                  the risk engine reports them as *unknown* instead of
                  guessing.

Every response is normalised into plain dicts so the rest of the program
never cares which mode served it.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

PRO_BASE = "https://pro-api.coingecko.com/api/v3"
PUBLIC_BASE = "https://api.coingecko.com/api/v3"
GT_BASE = "https://api.geckoterminal.com/api/v2"

USER_AGENT = "TailGuard/0.1 (CoinGecko Long Tail hackathon entry)"


class ApiError(Exception):
    """Raised when every attempt to reach the API has failed."""


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class CoinGeckoClient:
    def __init__(self, timeout: float = 20.0, max_retries: int = 3):
        self.timeout = timeout
        self.max_retries = max_retries
        pro_key = os.environ.get("COINGECKO_API_KEY", "").strip()
        demo_key = os.environ.get("COINGECKO_DEMO_API_KEY", "").strip()
        if pro_key:
            self.mode = "pro"
            self.onchain_base = PRO_BASE + "/onchain"
            self.market_base = PRO_BASE
            self.headers = {"x-cg-pro-api-key": pro_key}
        elif demo_key:
            self.mode = "demo"
            self.onchain_base = PUBLIC_BASE + "/onchain"
            self.market_base = PUBLIC_BASE
            self.headers = {"x-cg-demo-api-key": demo_key}
        else:
            self.mode = "keyless"
            self.onchain_base = GT_BASE
            self.market_base = PUBLIC_BASE
            self.headers = {}
        # Keyless tiers are rate limited (~30 calls/min); space calls out.
        self._min_interval = 2.1 if self.mode == "keyless" else 0.0
        self._last_call = 0.0

    # -- low level ---------------------------------------------------------

    def _get(self, url: str) -> dict:
        wait = self._min_interval - (time.time() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        last_error = None
        for attempt in range(self.max_retries):
            self._last_call = time.time()
            req = urllib.request.Request(
                url,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json", **self.headers},
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code == 429 and attempt < self.max_retries - 1:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                if exc.code == 404:
                    raise ApiError(f"not found: {url}") from exc
                raise ApiError(f"HTTP {exc.code} from CoinGecko API: {exc.reason}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                last_error = exc
                if attempt < self.max_retries - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
        raise ApiError(f"request failed after retries: {last_error}")

    # -- normalised endpoints ----------------------------------------------

    def token_snapshot(self, address: str) -> dict:
        """Core market data for one Solana token, plus its top pools."""
        url = (
            f"{self.onchain_base}/networks/solana/tokens/{address}"
            "?include=top_pools"
        )
        payload = self._get(url)
        data = payload.get("data") or {}
        attrs = data.get("attributes") or {}
        changes = attrs.get("price_change_percentage") or {}
        volume = attrs.get("volume_usd") or {}
        pools = []
        for item in payload.get("included") or []:
            if item.get("type") == "pool":
                pools.append(self._normalise_pool(item))
        # Pools where this token is the base token are its real market;
        # pools where it is only the quote (e.g. SOL pairs) come second.
        token_address = attrs.get("address") or address
        pools.sort(key=lambda p: (p.get("base_token_address") != token_address,
                                  -(p.get("reserve_in_usd") or 0)))
        change_24h = _to_float(changes.get("h24"))
        if change_24h is None:
            # Some data plans omit the token-level 24h change; fall back to
            # the top pool where this token is the base token.
            for pool in pools:
                if pool.get("base_token_address") == (attrs.get("address") or address):
                    change_24h = pool.get("price_change_24h_pct")
                    break
        return {
            "address": attrs.get("address", address),
            "name": attrs.get("name"),
            "symbol": attrs.get("symbol"),
            "coingecko_coin_id": attrs.get("coingecko_coin_id"),
            "price_usd": _to_float(attrs.get("price_usd")),
            "price_change_24h_pct": change_24h,
            "market_cap_usd": _to_float(attrs.get("market_cap_usd")),
            "fdv_usd": _to_float(attrs.get("fdv_usd")),
            "total_reserve_in_usd": _to_float(attrs.get("total_reserve_in_usd")),
            "volume_24h_usd": _to_float(volume.get("h24")),
            "top_pools": pools,
        }

    def token_info(self, address: str) -> dict | None:
        """Safety metadata (GT Score, authorities, holders).

        Only available with an API key (pro/demo modes). Returns ``None``
        in keyless mode or when the endpoint is unavailable.
        """
        if self.mode == "keyless":
            return None
        url = f"{self.onchain_base}/networks/solana/tokens/{address}/info"
        try:
            payload = self._get(url)
        except ApiError:
            return None
        attrs = (payload.get("data") or {}).get("attributes") or {}
        holders = attrs.get("holders_distribution_percentage") or {}
        return {
            "gt_score": _to_float(attrs.get("gt_score")),
            "mint_authority": attrs.get("mint_authority"),
            "freeze_authority": attrs.get("freeze_authority"),
            "holders_count": attrs.get("holders_count"),
            "top_10_holders_pct": _to_float(holders.get("top_10")),
        }

    def trending_pools(self, page: int = 1) -> list[dict]:
        url = f"{self.onchain_base}/networks/solana/trending_pools?page={page}"
        payload = self._get(url)
        return [self._normalise_pool(item) for item in payload.get("data") or []]

    def pool_ohlcv_daily(self, pool_address: str, limit: int = 14) -> list[dict]:
        url = (
            f"{self.onchain_base}/networks/solana/pools/{pool_address}"
            f"/ohlcv/day?limit={limit}"
        )
        payload = self._get(url)
        attrs = ((payload.get("data") or {}).get("attributes")) or {}
        candles = []
        for row in attrs.get("ohlcv_list") or []:
            # [timestamp, open, high, low, close, volume]
            if len(row) >= 6:
                candles.append(
                    {
                        "ts": int(row[0]),
                        "open": _to_float(row[1]),
                        "high": _to_float(row[2]),
                        "low": _to_float(row[3]),
                        "close": _to_float(row[4]),
                        "volume": _to_float(row[5]),
                    }
                )
        return candles

    def token_price(self, address: str) -> float | None:
        snap = self.token_snapshot(address)
        return snap["price_usd"]

    def sol_price_usd(self) -> float | None:
        payload = self._get(
            f"{self.market_base}/simple/price?ids=solana&vs_currencies=usd"
        )
        return _to_float((payload.get("solana") or {}).get("usd"))

    # -- helpers -------------------------------------------------------------

    @staticmethod
    def _normalise_pool(item: dict) -> dict:
        attrs = item.get("attributes") or {}
        changes = attrs.get("price_change_percentage") or {}
        volume = attrs.get("volume_usd") or {}
        rels = (item.get("relationships") or {})
        base_token = ((rels.get("base_token") or {}).get("data") or {})
        dex = ((rels.get("dex") or {}).get("data") or {})
        base_id = base_token.get("id") or ""
        base_address = base_id.split("_", 1)[-1] if base_id else None
        return {
            "address": attrs.get("address"),
            "name": attrs.get("name"),
            "dex": dex.get("id"),
            "base_token_address": base_address,
            "reserve_in_usd": _to_float(attrs.get("reserve_in_usd")),
            "volume_24h_usd": _to_float(volume.get("h24")),
            "price_change_24h_pct": _to_float(changes.get("h24")),
            "created_at": attrs.get("pool_created_at"),
        }
