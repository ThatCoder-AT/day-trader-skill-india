---
name: trader-scanner
description: Scan verified Indian equities and indexes for daily setups, opening-range breaks, and F&O liquidity.
---

# trader-scanner

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-scanner/scan.py orb --at 09:30
```

Run `universe` with fresh exchange listings and surveillance controls. Choose cash, F&O-eligible names, or a dated constituent list. Run `daily` for flag, oversold and related scans. Run `orb` after the 09:15–09:30 range forms. Report coverage, data time, and missing results. Use `fo --chain` or give the underlying and exact master expiry for PCR, spread and delta selection. Missing India VIX or futures OI stays unknown. Hand `trader/watchlist.json` to news and entry.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
