"""TailGuard's risk engine.

The score is computed by TailGuard from CoinGecko API data using the
transparent rules below. It is **not** a CoinGecko field and it is not
financial advice — it is a checklist, automated: every point added to the
score comes with the reason printed next to it, so a user can disagree
with any line and re-weight it themselves.

Score bands: 0-24 LOW, 25-49 MODERATE, 50-74 HIGH, 75-100 EXTREME.
Unknown inputs never add points; they are listed under ``unknowns`` so
the reader can see exactly what could not be verified.
"""

from __future__ import annotations

from datetime import datetime, timezone


def _pool_age_days(created_at: str | None, now: datetime | None = None) -> float | None:
    if not created_at:
        return None
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - created).total_seconds() / 86400.0)


def assess(snapshot: dict, info: dict | None, candles: list[dict] | None = None,
           now: datetime | None = None) -> dict:
    """Score one token. ``snapshot``/``info``/``candles`` are the normalised
    dicts produced by :class:`tailguard.client.CoinGeckoClient`."""
    score = 0
    reasons: list[str] = []
    positives: list[str] = []
    unknowns: list[str] = []

    reserve = snapshot.get("total_reserve_in_usd")
    fdv = snapshot.get("fdv_usd")
    volume = snapshot.get("volume_24h_usd")
    change24 = snapshot.get("price_change_24h_pct")
    pools = snapshot.get("top_pools") or []

    # --- Liquidity depth ---------------------------------------------------
    if reserve is None:
        unknowns.append("total liquidity across pools")
    elif reserve < 10_000:
        score += 35
        reasons.append(f"critically low liquidity (${reserve:,.0f} across all pools) — "
                       "even a small sell can crash the price")
    elif reserve < 50_000:
        score += 25
        reasons.append(f"very thin liquidity (${reserve:,.0f}) — slippage will be severe")
    elif reserve < 250_000:
        score += 15
        reasons.append(f"thin liquidity (${reserve:,.0f})")
    elif reserve < 1_000_000:
        score += 5
        reasons.append(f"modest liquidity (${reserve:,.0f})")
    elif reserve < 25_000_000:
        positives.append(f"workable liquidity (${reserve:,.0f} across pools)")
    else:
        positives.append(f"deep liquidity (${reserve:,.0f} across pools)")

    # --- Pool concentration --------------------------------------------------
    if pools and reserve:
        top_share = (pools[0].get("reserve_in_usd") or 0) / reserve * 100
        if top_share > 90:
            score += 10
            reasons.append(f"one pool holds {top_share:.0f}% of all liquidity — "
                           "a single LP can pull the floor out")
        elif top_share > 75:
            score += 5
            reasons.append(f"liquidity concentrated: top pool holds {top_share:.0f}%")
        else:
            positives.append(f"liquidity spread across {len(pools)} pools "
                             f"(top pool {top_share:.0f}%)")

    # --- Pool age --------------------------------------------------------------
    # Judged on the top pool where this token is the BASE token: that is the
    # market a holder actually exits through. (For a pure quote asset such as
    # wrapped SOL there is no such pool in its own list, so age is not scored.)
    base_pools = [p for p in pools
                  if p.get("base_token_address") == snapshot.get("address")]
    if base_pools:
        top_age = _pool_age_days(base_pools[0].get("created_at"), now)
        if top_age is None:
            unknowns.append("pool creation dates")
        elif top_age < 1:
            score += 15
            reasons.append(f"the main pool is {top_age * 24:.0f} hours old — "
                           "brand-new pools are where rugs happen")
        elif top_age < 7:
            score += 8
            reasons.append(f"the main pool is only {top_age:.0f} days old")

    # --- FDV vs liquidity -------------------------------------------------------
    if fdv and reserve:
        ratio = fdv / reserve
        if ratio > 100:
            score += 15
            reasons.append(f"FDV is {ratio:.0f}x the liquidity — the market cap is "
                           "mostly air; there is not enough depth to exit at this valuation")
        elif ratio > 25:
            score += 8
            reasons.append(f"FDV is {ratio:.0f}x the liquidity — valuation far ahead of depth")

    # --- Market activity ---------------------------------------------------------
    if volume is None or reserve is None:
        unknowns.append("24h trading volume")
    else:
        if volume < 1_000:
            score += 10
            reasons.append(f"almost no trading: ${volume:,.0f} volume in 24h — "
                           "you may not be able to sell at all")
        turnover = volume / reserve if reserve else 0
        if turnover > 5:
            score += 5
            reasons.append(f"24h volume is {turnover:.1f}x the liquidity — "
                           "frantic churn, often wash trading or a move in progress")

    # --- Price action ---------------------------------------------------------
    if change24 is not None and abs(change24) > 80:
        score += 10
        reasons.append(f"price moved {change24:+.0f}% in 24h — a pump or dump is "
                       "already in progress; late entries fund early exits")
    elif change24 is not None and abs(change24) > 40:
        score += 5
        reasons.append(f"price moved {change24:+.0f}% in 24h — very hot short-term move")

    # --- Volatility from daily candles -----------------------------------------
    if candles and len(candles) >= 3:
        ranges = []
        peak = None
        max_dd = 0.0
        ordered = sorted(candles, key=lambda c: c["ts"])
        for c in ordered:
            if c["close"]:
                ranges.append((c["high"] - c["low"]) / c["close"] * 100)
            if c["high"] is not None:
                peak = c["high"] if peak is None else max(peak, c["high"])
            if peak and c["low"] is not None:
                max_dd = max(max_dd, (peak - c["low"]) / peak * 100)
        if ranges:
            avg_range = sum(ranges) / len(ranges)
            if avg_range > 50:
                score += 15
                reasons.append(f"average daily swing of {avg_range:.0f}% over "
                               f"{len(ordered)} days — this token whipsaws violently")
            elif avg_range > 25:
                score += 8
                reasons.append(f"average daily swing of {avg_range:.0f}% — high volatility")
        if max_dd > 60:
            score += 10
            reasons.append(f"max drawdown of {max_dd:.0f}% inside the window — "
                           "holders have already been underwater by more than half")
    elif candles is not None:
        unknowns.append("price history (fewer than 3 daily candles)")

    # --- Token safety metadata (API key only) -------------------------------------
    if info is None:
        unknowns.append("mint/freeze authority and GT Score "
                        "(need a CoinGecko API key — see README)")
    else:
        if info.get("mint_authority"):
            score += 20
            reasons.append("mint authority is still active — the supply can be "
                           "inflated at any time by the authority holder")
        if info.get("freeze_authority"):
            score += 15
            reasons.append("freeze authority is active — the authority holder can "
                           "freeze your tokens in your wallet")
        if not info.get("mint_authority") and not info.get("freeze_authority"):
            score -= 10
            positives.append("mint and freeze authorities are revoked/renounced")
        gt = info.get("gt_score")
        if gt is not None:
            if gt < 30:
                score += 15
                reasons.append(f"GT Score is {gt:.0f}/100 — GeckoTerminal rates this "
                               "token's safety fundamentals poorly")
            elif gt < 50:
                score += 8
                reasons.append(f"GT Score is {gt:.0f}/100 — below average safety fundamentals")
            elif gt >= 70:
                score -= 5
                positives.append(f"GT Score is {gt:.0f}/100 — solid safety fundamentals")
        top10 = info.get("top_10_holders_pct")
        if top10 is not None:
            if top10 > 50:
                score += 15
                reasons.append(f"top 10 holders control {top10:.0f}% of supply — "
                               "a few wallets can dump the market")
            elif top10 > 30:
                score += 8
                reasons.append(f"top 10 holders control {top10:.0f}% of supply — concentrated")

    score = max(0, min(100, score))
    if score < 25:
        band = "LOW"
    elif score < 50:
        band = "MODERATE"
    elif score < 75:
        band = "HIGH"
    else:
        band = "EXTREME"

    return {
        "score": score,
        "band": band,
        "reasons": reasons,
        "positives": positives,
        "unknowns": unknowns,
    }
