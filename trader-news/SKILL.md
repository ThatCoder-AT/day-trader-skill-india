---
name: trader-news
description: Monitor Indian market and exchange news before evaluating an entry.
---

# trader-news

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-news/news.py --tickers RELIANCE
```

Read the scanner watchlist by default, or use `--tickers`. Report new headlines in IST with their source links, tags and any ex-date. Highlight regulatory events, results, deal news, ban and contract changes when the source reports them. Use `--source bse --input FILE` for a saved BSE announcement export or `--source normalised --input FILE` for dated Indian headlines and exchange events. Hand off to entry after reporting relevant events.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
