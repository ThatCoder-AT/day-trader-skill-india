---
name: trader-alerts
description: Track premium or underlying barriers, market clock, flat-by, ban and expiry.
---

# trader-alerts

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-alerts/alerts.py add --from-plan
```

Run `check` periodically. Supply dated broker premium quotes with `--quotes` for contracts. Report an alert once unless reset or explicitly configured to rearm. If flat-by, stop, target or expiry hits, show the condition and advise checking broker position status. Alerts never send orders.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
