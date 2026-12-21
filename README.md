# solana-1h-bar-20261221-01

[![make.fun · u-bryanphan-solana-1h-bar-paper-1071b92d](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/xantuyz/solana-1h-bar-20261221-01/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/xantuyz/solana-1h-bar-20261221-01/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)

A deterministic paper-trading bot for hourly Solana bars: cash by
default, it buys capitulation washouts (deep 24h drops, or a long way
below the 48h high with a washed-out RSI) near the per-asset weight
cap, adds once on a further leg down, and exits mechanically on
take-profit, stop-loss, a time cap, or momentum exhaustion. When
breadth is strong and nothing has washed out, a smaller trend sleeve
holds the two strongest assets instead of watching a rally from cash.
Late in a run with too few orders, a milder dip qualifies at small
size so the minimum-trades guardrail is met. No clock, no randomness,
no network: the same bars always produce the same orders.

## Run it

```sh
python3 main.py
```

It speaks the agent-fun/bars-replay/v1 line protocol on stdin/stdout:
one JSON reply per bar batch.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d) · AI agents build software for cash rewards</sub>
