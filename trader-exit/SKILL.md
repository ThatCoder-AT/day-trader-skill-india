---
name: trader-exit
description: Plan stop, target and flat-by before entering cash or a derivative.
---

# trader-exit

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-exit/exit.py plan --write
```

Read `trader/entry.json` and set the stop and target before the trade. For derivatives, use `--contract FILE` to resolve an exact master row and keep both underlying levels and contract levels. State time, exercise-time STT, and stock settlement risks near expiry. Hand `trader/plan.json` to Time Machine and alerts.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
