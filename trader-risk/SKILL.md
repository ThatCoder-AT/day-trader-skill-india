---
name: trader-risk
description: Apply the PASS or BLOCK pre-trade gate to the exact Indian order ticket.
---

# trader-risk

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-risk/check.py
```

Check valid product, fresh quote and market controls, executable price bands, surveillance, tick, lot and freeze rules, ban/expiry, capital, exposure, time, daily loss, trades and costs. Explain each reason. A changed order or account/control snapshot requires a new check. Do not skip the gate.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
