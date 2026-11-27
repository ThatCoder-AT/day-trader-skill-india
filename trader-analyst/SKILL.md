---
name: trader-analyst
description: Compare quarterly and annual Ind-AS results and ownership metrics in INR.
---

# trader-analyst

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-analyst/facts.py RELIANCE --input tests/fixtures/results-reliance.json
```

Keep standalone and consolidated bases separate. Show what changed from the prior quarter and year in revenue, EPS, margins, promoter holdings and pledge when available. Use `--mapping` only with a verified XBRL concept map. Cite the filing and leave absent numbers unknown.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
