---
name: trader-broker
description: Display Indian order tickets and enforce two separate approvals.
---

# trader-broker

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-broker/ticket.py show
```

Show the exact ticket and startup SEBI note. Require a fresh matching PASS, then the user typing `yes` for that ticket. Run `approve --reply yes` only after that reply. A live connector must separately show its Allow/Deny card with permission set to ask. In paper mode, record the simulated fill only after separate approval with `paper-fill --connector-allow`. Never treat general approval, a previous ticket, or silence as consent. Reconcile ambiguous broker outcomes before trying again. Keep credentials in the environment.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
