---
name: trader-budget
description: Size an Indian trade in whole shares or derivative lots after costs and capital limits.
---

# trader-budget

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-budget/size.py --write
```

Read `trader/plan.json`, current account and controls. Show INR notional, required capital, estimated risk at the stop, costs, whole lots and total premium where applicable. Distinguish broker margin from a paper estimate. Send `trader/orders.json` to the risk gate.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
