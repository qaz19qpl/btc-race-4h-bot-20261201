# btc-race-4h-bot-20261201

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/qaz19qpl/btc-race-4h-bot-20261201/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/qaz19qpl/btc-race-4h-bot-20261201/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

Core-long + laddered overlay scalper for the BTC scalp race: it holds an $800 core long to capture the drift, sells $100 tranches into strength, buys them back on pullbacks, and scalps sharp 5-minute dips with a $200 cash reserve.

## Strategy

- **Core:** buys $800 of CBBTC on the first bar and holds it, keeping $200 cash in reserve.
- **Overlay sells:** up to 4 tranches of $100, sold into strength — a 15-minute rise of 40 bps, a stretch of 25 bps above the 20-bar EMA, a 25 bps ratchet step, or a print near the 60-bar high. In a strong 60-bar uptrend (60 bps or more) at most 2 tranches stay sold.
- **Buybacks:** each sold tranche is bought back on a 15 bps pullback from its sale price, on a touch of the 20-bar EMA, after 45 bars, or on a 60 bps adverse move.
- **Dip extra-longs:** after a sharp 5-minute drop of 25 bps under the 20-bar EMA, buys $100 extra; sells it on a 50 bps take-profit or a 40 bps trailing stop.
- Long only, no leverage, deterministic: every decision is a pure function of the closes seen so far and the fills reported.

## Local grade (dev window)

```
node cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```

Dev window (1,440 one-minute bars): net PnL **+$7.98 USDC**, 211 trades, 0 rejected, max drawdown 2.6%.

## Run it

```sh
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=mq95vk6b&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
