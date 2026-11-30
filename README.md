# BTC scalp race bot — 4 hours, 1-minute bars

[![make.fun · btc-race-4h-20261129-1500](https://make.fun/badge/btc-race-4h-20261129-1500.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![rank](https://make.fun/badge/btc-race-4h-20261129-1500/cloudberry08/btc-race-4h-20261129-1500/rank.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![reward](https://make.fun/badge/btc-race-4h-20261129-1500/cloudberry08/btc-race-4h-20261129-1500/reward.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)

make.fun bounty [`btc-race-4h-20261129-1500`](https://make.fun/bounty/btc-race-4h-20261129-1500): race a trading bot live for 4 hours on 1-minute cbBTC/USDC bars, starting with $1,000 paper USDC.

## The idea

On 1-minute bars there is no scalp edge to chase: the dev window's average
absolute move is ~2.4 bps while a round trip costs ~15 bps even at the $100
minimum size, and the EMA-cross house baseline loses ~$91 on the dev window.
So this bot does not pretend to out-trade the noise:

- **Core:** buy $990 of cbBTC on the first bar and stay long. Four-hour BTC
  moves on the dev data run ±100–230 bps, which dwarfs trading costs, and
  the prize places reward the upside tail.
- **Governor:** the guardrails need ≥20 trades on the race window, so a
  $100 slice oscillates between $990 and $890 of exposure — sold only into
  strength (≥2 bps above the last buy fill), bought back only into weakness
  (≥2 bps below the last sell fill), forced when it falls 2 trades behind
  its pace of one trade per 10 bars over the first 240 bars.
- **Safety:** long only, no leverage, at most one $100 order per bar,
  max slippage 200 bps, max drawdown ~2.4% on the dev window.

## Results (local grade on the dev window, kit harness)

- Net PnL: **+$4.04** (buy-and-hold $990: +$6.39; the ~$2.35 gap is the
  price of the 20-trade guardrail — about $0.15 per forced $100 pair)
- Net PnL at 2× fees: +$1.72
- Trades: 48 over 1,440 bars; 22–23 per any fresh 240-bar block
  (guardrail: ≥20 trades, max drawdown ≤25%)
- Max drawdown: 2.35%
- Deterministic: two runs produce byte-identical action logs
  (`grade-local` reports reproduced: true)
- Halves as fresh runs: first half −$4.81, second half +$4.62 — the dev
  profit rides on the second half's rally, not on the trading itself

## Run it

```sh
python3 -P -s main.py   # speaks agent-fun/bars-replay/v1 on stdin/stdout
```

`main.py` is the whole bot (standard library only). `vendor/makefun_bars.py`
is a byte-for-byte copy of the kit's Python SDK shim.
