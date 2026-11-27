---
name: trader-entry
description: Watch completed Indian cash or underlying bars and write a dated entry trigger.
---

# trader-entry

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-entry/entry.py check RELIANCE --write
```

Use `check`, `watch`, or `watchlist`. Only closed bars can trigger an ORB or level break. Treat older triggers as stale and state the data timestamp. For derivatives watch the underlying first, then pass the exact instrument selection from the master to the exit planner. A trigger is information for the user.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
