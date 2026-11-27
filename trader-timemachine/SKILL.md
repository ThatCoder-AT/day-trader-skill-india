---
name: trader-timemachine
description: Run a seeded Monte Carlo and historical replay for an Indian trade plan.
---

# trader-timemachine

Run from the complete plugin or checkout. Paths under `trader/` refer to the user's trading workspace.

```text
python trader-timemachine/timemachine.py run --write --seed 19
```

Use 10,000 paths by default and report target, stop and neither with seed and data coverage. Historical conditions require continuous data through flat-by. Futures need exact-contract bars. Options use constant-IV Black–Scholes with stated rate and time decay, and historical underlying triggers reprice modelled premiums. Explain that liquidity, fees and IV changes are outside the replay.

Use IST and INR. Data can lag. Keep paper mode by default and treat the output as research. The only order hand-off is through trader-broker after risk passes the exact ticket, the user types `yes`, and the connector separately allows it.
