---
name: trader-insider
description: Poll public Indian insider filings and other ownership disclosures.
---

# trader-insider

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-insider/insider.py --source pit --tickers RELIANCE
```

For PIT, distinguish filing date from trade date, acquisition from disposal and public disclosures from real-time trades. Import verified SAST, pledge, shareholding, bulk/block and FII/DII data using `--source normalised --input FILE`. Poll with `--polls N --every S` or a scheduled task. Keep the state file for deduplication.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
