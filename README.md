# Day Trader Skill India

Eleven Claude skills for cash equities and index or stock futures and options on NSE/BSE. Python 3.10+ and the standard library are sufficient. All trading times are IST (`Asia/Kolkata`), and all trade amounts are INR. Paper mode is the default. An order requires a current `PASS` for the exact ticket, the user's typed `yes`, and the broker connector's separate approval.

Based on Day Trader Skill by Jake Schincariol. The [MIT licence](LICENSE) retains the original copyright.

## Install and configure

Run the CLI examples from this folder. To use the pack in Claude Code, start a session with `claude --plugin-dir .` from this folder. Install the complete directory so each skill can load the shared Python files. In Windows PowerShell:

```powershell
New-Item -ItemType Directory -Force trader
Copy-Item config.example.json trader/config.json
python refresh_data.py listings
python refresh_data.py calendar
python -m unittest discover -s tests -v
```

Before sizing or checking a ticket, fill in the broker's MIS square-off time, the applicable charge profile and its source date, and your risk limits in `trader/config.json`. Export account and instrument controls as `trader/portfolio.json` and `trader/market-controls.json`. See [snapshot formats and data status](DATA.md). The example charge profiles have empty rates to avoid silently charging the wrong amount. Missing or stale controls block entries.

Regular continuous trading starts at 09:15 after the 09:00 pre-open and ends at 15:30. The first range ends at 09:30. The first possible five-minute close through that range is at 09:35. The default flat-by is 15:15, subject to the configured broker's square-off time. Import verified Muhurat or other special hours as dated overrides and supply that day's broker cutoffs explicitly.

## Workflow

| Skill | Input and hand-off |
| --- | --- |
| `trader-scanner` | `scan.py universe`, `daily`, `orb` or `fo`. Writes the watchlist and optional chain selection. |
| `trader-news` | `news.py` reads the scanner watchlist and writes dated exchange announcements and trade context. |
| `trader-entry` | `entry.py check RELIANCE --write` checks completed bars. `watch` waits for a trigger. |
| `trader-exit` | `exit.py plan --write` plans stop, target and time exit. `--contract` maps the underlying setup to a master contract. |
| `trader-timemachine` | `timemachine.py run --write` replays the plan, by default 10,000 draws with seed 19, plus history. |
| `trader-budget` | `size.py --write` sizes the plan in shares or whole contract lots after checking cash, margin and costs. |
| `trader-risk` | `check.py` writes `trader/state/risk.json` with a `PASS` or `BLOCK` and reasons for each exact ticket. |
| `trader-broker` | `ticket.py show` displays the order. `approve` records the typed reply. `paper-fill` records simulated approval and fill. |
| `trader-alerts` | `alerts.py add --from-plan` adds underlying or premium stops and targets, flat-by, expiry and ban alerts. |
| `trader-analyst` | `facts.py` compares filed Ind-AS periods, including prior quarter and year changes where available. |
| `trader-insider` | `insider.py` polls PIT disclosures. Imports of SAST, ownership, bulk/block and FII/DII reports use the same dated disclosure format. |

All hand-offs are under `trader/`. A scanner match is an observed rule trigger. A stop can slip or fail to fill in a locked circuit. Alerts are informational. For funded accounts, protective orders and actual fills require reconciliation at the broker.

## Reproduce a real RELIANCE example offline

This example requires the dated local fixtures. The public fork includes provenance and synthetic unit tests. Obtain market data from a provider that permits your intended use, and keep exchange and broker captures local unless redistribution is authorised.

The 26 November 2026 opening range was ₹1,362.00–₹1,373.80. The 10:35 IST candle closed at ₹1,374.00. A range-midpoint stop at ₹1,367.90 and 2R target at ₹1,386.20 imply ₹6.10 per share of price risk before fees and slippage. These are example plan levels derived from real bars.

```powershell
Set-Item Env:INDIA_CALENDAR (Resolve-Path tests/fixtures/calendar.json).Path
Set-Item Env:INDIA_LISTINGS (Resolve-Path tests/fixtures/listings.json).Path
python trader-entry/entry.py check RELIANCE --offline tests/fixtures/RELIANCE-60d5m.json.gz --now '2026-11-26 10:35'
python trader-timemachine/timemachine.py run --plan tests/fixtures/plan-reliance.json --offline tests/fixtures/RELIANCE-60d5m.json.gz --now '2026-11-26 10:35' --seed 19
```

The seeded replay used 57 prior sessions with every candle through 15:15. In the simulation, 22.42% hit target first, 61.95% hit stop first, and 15.63% hit neither. The historical rule triggered 34 times. Eleven hit target, 15 hit stop, and eight reached the cutoff. The fixture records observed prices and simulated outcomes separately. Clear the two fixture environment variables before running live data commands.

## Risk and data limits

This software is educational and does not provide investment or SEBI-registered advice. In SEBI's studies, roughly nine in ten individual equity F&O traders lost money. [SEBI FY22 study](https://www.sebi.gov.in/sebi_data/attachdocs/jan-2023/1674645296493.pdf) · [SEBI FY22–FY24 study](https://www.sebi.gov.in/media-and-notifications/press-releases/sep-2024/updated-sebi-study-reveals-93-of-individual-traders-incurred-losses-in-equity-fando-between-fy22-and-fy24-aggregate-losses-exceed-1-8-lakh-crores-over-three-years_86906.html)

Intraday equity generally falls under speculative business income, eligible exchange-traded F&O under non-speculative business income, and delivery investments generally follow capital-gains rules. Classification depends on the facts and applicable year. This is not tax advice. Check current rules. [Income Tax Department rules](https://www.incometax.gov.in/iec/foportal/sites/default/files/2026-03/En-Notified-IT-Rules-2026-20-03-2026.pdf)

Free Yahoo chart data is unofficial and can lag. The NSE quote fallback can be unavailable and cannot replace historical OHLC bars. The F&O model supports long single contracts. The option replay reprices the underlying path with Black–Scholes and constant IV, including time decay. Historical option premiums are modelled and stock derivatives carry physical-settlement and potential exercise-time STT risks. Use the startup note and confirm your broker's API onboarding and approval settings before configuring live activity. [NSE retail API circular](https://archives.nseindia.com/content/circulars/INSP77559.pdf)
