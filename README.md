# TailGuard — Solana Token Risk & Momentum Scanner

**Track: Trading & Financial Markets** · Long Tail: a CoinGecko API Hackathon on Solana

Solana's long tail mints thousands of tokens a week, and the tools most
traders use show a price and a green/red arrow — nothing about whether you
can actually get your money back out. TailGuard is a command-line risk
scanner that answers the questions that matter before you buy a Solana
token:

- Is there enough **liquidity** to exit, or is the market cap mostly air?
- Can the **mint authority** inflate the supply? Can a **freeze authority**
  lock your tokens?
- Is the supply concentrated in a few wallets?
- Is the main pool hours old — the classic rug setup?
- How violent are the daily swings, and how deep was the worst drawdown?

Every check prints its reason in plain language, and anything TailGuard
could not verify is listed as *not verified* instead of being guessed.
The risk score is computed by TailGuard from CoinGecko API data using
transparent rules (see `tailguard/risk.py`) — it is **not** a CoinGecko
field, and it is not financial advice.

## Commands

```bash
# Deep risk report for one token (any Solana mint address)
python -m tailguard scan JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN

# Screen the tokens behind Solana's trending pools, safest first
python -m tailguard trending --limit 8

# Watch prices and alert when a token moves >= threshold % from its start price
python -m tailguard watch <MINT> [MINT...] --threshold 5 --interval 30 --cycles 12
```

All commands accept `--json` (where applicable) for machine-readable output.

## Setup

Requirements: **Python 3.10+**. There are **no third-party dependencies** —
TailGuard uses only the standard library, so it runs anywhere Python does.

```bash
git clone https://github.com/Konshiru/tailguard.git
cd tailguard
python -m tailguard scan So11111111111111111111111111111111111111112
```

That works with **no API key at all** (keyless mode, below). To unlock the
full safety data, copy `.env.example` to `.env` and add a key, or export it:

```bash
export COINGECKO_API_KEY=<your key>     # Pro API key (Analyst plan or above)
# or
export COINGECKO_DEMO_API_KEY=<your key>  # Demo key for the public API host
```

Run the tests (no network needed):

```bash
python -m unittest discover -s tests -v
```

## API access modes

TailGuard picks its mode automatically from the environment:

| Mode | When | What you get |
|---|---|---|
| `pro` | `COINGECKO_API_KEY` set | Full CoinGecko Onchain API: market data **plus** token info — GT Score, mint/freeze authority, holder distribution |
| `demo` | `COINGECKO_DEMO_API_KEY` set | Same endpoints via the public API host |
| `keyless` | no key | Market/pool data via the keyless GeckoTerminal public API (CoinGecko's onchain data platform) + classic CoinGecko public endpoints. Authority/GT-Score checks report *not verified* |

Long Tail hackathon builders: the complimentary Analyst key (claim it on
the hackathon page before 12 Dec) runs in `pro` mode and turns on every
check. **Never commit a key** — `.env` is git-ignored, and a leaked key
disqualifies a hackathon entry.

## How CoinGecko API is used

CoinGecko data is the product — every number on screen comes from it:

- **Token market data** — `GET /onchain/networks/solana/tokens/{address}?include=top_pools`:
  price, market cap, FDV, total liquidity across pools, 24h volume, top pools.
- **Token safety info** — `GET /onchain/networks/solana/tokens/{address}/info`:
  GT Score, mint authority, freeze authority, holder count and top-10 holder
  share (Pro/Demo modes).
- **Discovery** — `GET /onchain/networks/solana/trending_pools`: the pools
  Solana traders are piling into right now, screened by the risk engine.
- **Volatility** — `GET /onchain/networks/solana/pools/{pool}/ohlcv/day`:
  14 days of daily candles for the main pool → average daily range and max
  drawdown.
- **Prices for the watchlist** — token price by mint address, polled on an
  interval with a move threshold.
- In keyless mode the same onchain data is served by the GeckoTerminal
  public API (`api.geckoterminal.com/api/v2`), CoinGecko's onchain data
  platform, in the same JSON:API shape; classic data uses
  `api.coingecko.com/api/v3`.

## How Solana is used

TailGuard is Solana-only by design. It works directly with Solana mint
addresses and Solana onchain market structure: DEX pools on Raydium, Orca,
Meteora and other Solana DEXes, pool creation times, SPL token mint/freeze
authorities, and Solana holder distribution — all keyed by the `solana`
network in the CoinGecko Onchain API. No other chain is supported, because
the long-tail risk problem it solves is a Solana memecoin/DEX problem.

## Screenshots

Real output captured from live runs on 9 Dec 2026 (keyless mode) — full
captures are in the [`examples/`](examples/) folder:

**1. `scan` on Jupiter (JUP)** — see [`examples/scan-jupiter.txt`](examples/scan-jupiter.txt)

```
Jupiter (JUP)
Price (USD):        $0.198632   24h change: -0.3%
Market cap:         $659,334,125
FDV:                $1,362,913,006
Liquidity (pools):  $3,222,451
RISK SCORE: 15/100  ->  LOW
  [!] FDV is 423x the liquidity — the market cap is mostly air; there is
      not enough depth to exit at this valuation
```

**2. `trending` screen of Solana's trending pools** — see [`examples/trending.txt`](examples/trending.txt)

```
SCORE  BAND      TOKEN                 PRICE           LIQUIDITY
25     MODERATE  Quantum Inu (QI)      $0.000531         $51,150
53     HIGH      Justice for Liang Jie $0.000232         $30,700
       top flag: very thin liquidity ($30,700) — slippage will be severe
```

**3. `scan` on Wrapped SOL** — the sanity check: the chain's blue chip
scores 0/100 LOW. See [`examples/scan-wrapped-sol.txt`](examples/scan-wrapped-sol.txt)

**4. `watch` price monitor** — see [`examples/watch-jupiter.txt`](examples/watch-jupiter.txt)

## Project layout

```
tailguard/
  client.py   CoinGecko client: pro / demo / keyless modes, normalised data
  risk.py     the transparent risk-scoring rules (pure functions, tested)
  cli.py      scan / trending / watch commands
tests/        unit tests for the risk engine (stdlib unittest)
examples/     real captured output from live runs
```

## Built for the Long Tail hackathon

This project was built from scratch during the hackathon window
(1–15 Dec 2026) for the Trading & Financial Markets track.

## Attribution & disclaimer

Data by **CoinGecko API**. Risk scores, bands and flags are computed by
TailGuard itself and are not CoinGecko fields. Nothing here is financial
advice.

## License

MIT — see [LICENSE](LICENSE).
