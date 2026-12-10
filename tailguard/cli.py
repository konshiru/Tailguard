"""TailGuard command line interface.

Commands:
  scan     <MINT>                       deep risk report for one Solana token
  trending [--limit N]                  screen Solana's trending pools for risk
  watch    <MINT...> --threshold PCT    poll prices and alert on big moves

Every report ends with the CoinGecko attribution line and a note that the
risk score is TailGuard's own computation, not a CoinGecko field.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from .client import ApiError, CoinGeckoClient
from .risk import assess

ATTRIBUTION = "Data by CoinGecko API"
DISCLAIMER = (
    "Risk score computed by TailGuard from the data above (not a CoinGecko "
    "field). Not financial advice."
)


def _fmt_usd(value) -> str:
    if value is None:
        return "n/a"
    if value >= 1:
        return f"${value:,.2f}"
    return f"${value:.6f}"


def _fmt_big(value) -> str:
    if value is None:
        return "n/a"
    return f"${value:,.0f}"


def _fmt_pct(value) -> str:
    if value is None:
        return "n/a"
    return f"{value:+.1f}%"


def _report_dict(client, address):
    snap = client.token_snapshot(address)
    info = client.token_info(address)
    candles = []
    if snap["top_pools"]:
        try:
            candles = client.pool_ohlcv_daily(snap["top_pools"][0]["address"])
        except ApiError:
            candles = []
    result = assess(snap, info, candles)
    return {"token": snap, "info": info, "risk": result}


def _print_report(report: dict, client_mode: str) -> None:
    t = report["token"]
    r = report["risk"]
    info = report["info"]
    print("=" * 68)
    print(f"{t.get('name') or 'Unknown token'} ({t.get('symbol') or '?'})")
    print(f"Mint: {t['address']}")
    print("-" * 68)
    print(f"Price (USD):        {_fmt_usd(t['price_usd'])}   "
          f"24h change: {_fmt_pct(t['price_change_24h_pct'])}")
    print(f"Market cap:         {_fmt_big(t['market_cap_usd'])}")
    print(f"FDV:                {_fmt_big(t['fdv_usd'])}")
    print(f"Liquidity (pools):  {_fmt_big(t['total_reserve_in_usd'])}")
    print(f"24h volume:         {_fmt_big(t['volume_24h_usd'])}")
    if info:
        gt = info.get("gt_score")
        print(f"GT Score:           {gt:.0f}/100" if gt is not None else "GT Score:           n/a")
        print(f"Mint authority:     {info.get('mint_authority') or 'revoked / none'}")
        print(f"Freeze authority:   {info.get('freeze_authority') or 'revoked / none'}")
        if info.get("top_10_holders_pct") is not None:
            print(f"Top 10 holders:     {info['top_10_holders_pct']:.1f}% of supply")
    if t["top_pools"]:
        print("Top pools:")
        for pool in t["top_pools"][:3]:
            print(f"  - {pool.get('name') or pool['address']} "
                  f"[{pool.get('dex') or 'dex'}] "
                  f"liquidity {_fmt_big(pool['reserve_in_usd'])}, "
                  f"24h vol {_fmt_big(pool['volume_24h_usd'])}")
    print("-" * 68)
    print(f"RISK SCORE: {r['score']}/100  ->  {r['band']}")
    for reason in r["reasons"]:
        print(f"  [!] {reason}")
    for positive in r["positives"]:
        print(f"  [+] {positive}")
    for unknown in r["unknowns"]:
        print(f"  [?] not verified: {unknown}")
    print("-" * 68)
    print(ATTRIBUTION)
    print(DISCLAIMER)
    print(f"(API mode: {client_mode})")
    print("=" * 68)


def cmd_scan(client, args) -> int:
    try:
        report = _report_dict(client, args.mint)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        _print_report(report, client.mode)
    return 0


def cmd_trending(client, args) -> int:
    try:
        pools = client.trending_pools()
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    seen = []
    for pool in pools:
        addr = pool.get("base_token_address")
        if addr and addr not in seen:
            seen.append(addr)
        if len(seen) >= args.limit:
            break
    rows = []
    for addr in seen:
        try:
            snap = client.token_snapshot(addr)
        except ApiError:
            continue
        info = client.token_info(addr)
        result = assess(snap, info, candles=[])
        rows.append({"token": snap, "risk": result})
    rows.sort(key=lambda row: row["risk"]["score"])
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return 0
    print(f"Solana trending pools — base tokens screened by TailGuard risk score")
    print("-" * 68)
    print(f"{'SCORE':<7}{'BAND':<10}{'TOKEN':<22}{'PRICE':<16}{'LIQUIDITY'}")
    for row in rows:
        t, r = row["token"], row["risk"]
        name = f"{t.get('name') or '?'} ({t.get('symbol') or '?'})"[:21]
        print(f"{r['score']:<7}{r['band']:<10}{name:<22}"
              f"{_fmt_usd(t['price_usd']):<16}{_fmt_big(t['total_reserve_in_usd'])}")
        if r["reasons"]:
            print(f"       top flag: {r['reasons'][0]}")
    print("-" * 68)
    print(ATTRIBUTION)
    print(DISCLAIMER)
    print(f"(API mode: {client.mode}; run `scan <MINT>` for the full report on any token)")
    return 0


def cmd_watch(client, args) -> int:
    baselines: dict[str, float | None] = {}
    print(f"Watching {len(args.mints)} token(s); alert threshold "
          f"{args.threshold}% vs first price; {args.cycles} cycles, "
          f"{args.interval}s apart. Ctrl-C to stop.")
    print(ATTRIBUTION)
    for cycle in range(args.cycles):
        for mint in args.mints:
            try:
                price = client.token_price(mint)
            except ApiError as exc:
                print(f"[{cycle + 1}] {mint}: error: {exc}")
                continue
            if price is None:
                print(f"[{cycle + 1}] {mint}: no price available")
                continue
            if mint not in baselines or baselines[mint] is None:
                baselines[mint] = price
                print(f"[{cycle + 1}] {mint}: baseline {_fmt_usd(price)}")
                continue
            move = (price - baselines[mint]) / baselines[mint] * 100
            line = f"[{cycle + 1}] {mint}: {_fmt_usd(price)} ({move:+.2f}% vs baseline)"
            if abs(move) >= args.threshold:
                line += "  *** ALERT: threshold crossed ***"
            print(line)
        if cycle < args.cycles - 1:
            time.sleep(args.interval)
    print("Watch finished.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="tailguard",
        description="Solana token risk & momentum scanner (CoinGecko API).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="deep risk report for one token mint")
    p_scan.add_argument("mint", help="Solana token mint address")
    p_scan.add_argument("--json", action="store_true", help="machine-readable output")

    p_trend = sub.add_parser("trending", help="screen trending Solana pools by risk")
    p_trend.add_argument("--limit", type=int, default=8,
                         help="how many trending base tokens to screen (default 8)")
    p_trend.add_argument("--json", action="store_true", help="machine-readable output")

    p_watch = sub.add_parser("watch", help="poll prices and alert on big moves")
    p_watch.add_argument("mints", nargs="+", help="one or more token mint addresses")
    p_watch.add_argument("--threshold", type=float, default=5.0,
                         help="alert when price moves this %% from baseline (default 5)")
    p_watch.add_argument("--interval", type=float, default=30.0,
                         help="seconds between polls (default 30)")
    p_watch.add_argument("--cycles", type=int, default=12,
                         help="number of polls before exiting (default 12)")

    args = parser.parse_args(argv)
    client = CoinGeckoClient()
    if args.command == "scan":
        return cmd_scan(client, args)
    if args.command == "trending":
        return cmd_trending(client, args)
    if args.command == "watch":
        return cmd_watch(client, args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
