"""Core-long + laddered overlay scalper for the BTC scalp race
(agent-fun/bars-replay/v1).

Design, in one paragraph: hold an $800 core long to capture the market's
drift, and trade a $100 overlay around it to bank the chop and to clear the
20-trade bar. The overlay sells $100 tranches into strength (a 15-minute
rise, a stretch above the 20-bar EMA, a ratchet step, or a print near the
60-bar high), buys them back on a pullback, on a touch of the 20-bar EMA,
after 45 bars, or on a 60 bps adverse move; in a strong 60-bar uptrend at
most 2 tranches stay sold, so a runner costs little. A $200 cash reserve
funds dip extra-longs: buy $100 after a sharp 5-minute drop under the
20-bar EMA, sell on a 50 bps take-profit or a 40 bps trailing stop. Long
only, no leverage, deterministic: every decision is a pure function of the
closes seen so far and the fills reported.

Costs: a $100 round trip pays about 15 bps (4 bps fee + 2 bps slippage +
~1.5 bps impact per leg), so overlay cycles need swings clearly above that.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
MIN_NOTIONAL = 100_000_000
CORE_NOTIONAL = 800_000_000
TRANCHE = 100_000_000
MAX_OVERLAY = 4
MAX_EXTRA = 2
MAX_BUYBACK_PER_BAR = 1
MAX_SLIPPAGE_BPS = 100

SELL_15M_BPS = 40
BUYBACK_DROP_BPS = 15
BUYBACK_STOP_BPS = 60
BUYBACK_TIMEOUT_BARS = 45
EMA_EXT_BPS = 25
RATCHET_BPS = 25
RANGE_WINDOW = 60
RANGE_BAND_BPS = 5
SELL_GAP_BARS = 1
DIP_BPS = 25
DIP_LOOKBACK = 5
EXTRA_TP_BPS = 50
EXTRA_TRAIL_BPS = 40
UPTREND_CAP_RET_BPS = 60
UPTREND_CAP_MAX = 2


def _value(qty, price):
    """What qty is worth at price (both ints, price at price_scale 5)."""
    return qty * price * 1_000_000 // 10 ** (8 + 5)


class _Ema:
    """EMA seeded as the mean of its first span of closes, then recursive."""

    def __init__(self, span):
        self.span = span
        self.warm = []
        self.value = None
        self.prev = None

    def push(self, close):
        self.prev = self.value
        if self.value is not None:
            self.value += (2.0 / (self.span + 1)) * (close - self.value)
            return
        self.warm.append(close)
        if len(self.warm) == self.span:
            self.value = sum(self.warm) / self.span


class CoreOverlay:
    """Stateful strategy core; on_batch_plain is also what the tuner drives."""

    def __init__(self):
        self.closes = []
        self.ema20 = _Ema(20)
        self.fast = _Ema(9)
        self.sold = []   # [qty, price, seq] overlay tranches sold, awaiting buyback
        self.extra = []  # [qty, price] dip extra-longs held
        self.core_bought = False
        self.last_overlay_price = None
        self.last_sell_seq = -10**9
        self.extra_peak = None
        self._cid = 0
        self._intent = {}

    def _new_order(self, side, amount_key, amount, kind):
        self._cid += 1
        cid = "o%d" % self._cid
        self._intent[cid] = kind
        return {"side": side, "symbol": SYMBOL, amount_key: amount,
                "max_slippage_bps": MAX_SLIPPAGE_BPS, "client_id": cid}

    def _apply_fills(self, fills, seq):
        for f in fills:
            if f.get("status") != "filled":
                self._intent.pop(f.get("client_id"), None)
                continue
            kind = self._intent.pop(f.get("client_id"), None)
            qty = int(f["qty"])
            price = int(f["price"])
            if kind == "extra_buy":
                self.extra.append([qty, price])
            elif kind == "overlay_sell":
                self.sold.append([qty, price, seq])
            elif kind == "extra_sell":
                left = qty
                while left > 0 and self.extra:
                    take = min(left, self.extra[0][0])
                    self.extra[0][0] -= take
                    left -= take
                    if self.extra[0][0] == 0:
                        self.extra.pop(0)

    def _sell_qty(self, close):
        # Quantity worth at least one tranche at close (ceiling division).
        return -(-TRANCHE * 10**13 // (close * 1_000_000))

    def _extra_sell_ok(self, sell_qty, held_qty, close):
        # A sell must clear the minimum notional unless it empties the position.
        return sell_qty > 0 and sell_qty <= held_qty and (
            sell_qty >= held_qty or _value(sell_qty, close) >= MIN_NOTIONAL)

    def on_batch_plain(self, seq, bar, fills, cash, equity, qty, cost):
        """Decide the orders for one batch. bar: dict with int o/h/l/c.
        Returns a list of order dicts in the shim's input shape."""
        self._apply_fills(fills, seq)
        close = int(bar["c"])
        close_f = close / 100000.0
        self.closes.append(close_f)
        self.ema20.push(close_f)
        self.fast.push(close_f)
        orders = []
        if not self.core_bought:
            self.core_bought = True
            self.last_overlay_price = close_f
            return [self._new_order("buy", "notional_quote_units",
                                    min(CORE_NOTIONAL, cash), "core")]
        # Exits for dip extra-longs: take-profit per tranche, else trailing stop.
        if self.extra:
            self.extra_peak = close_f if self.extra_peak is None else max(self.extra_peak, close_f)
            sell_qty = 0
            for t in self.extra:
                if close >= t[1] * (10000 + EXTRA_TP_BPS) // 10000:
                    sell_qty += t[0]
            if self._extra_sell_ok(sell_qty, qty, close):
                orders.append(self._new_order("sell", "qty", sell_qty, "extra_sell"))
                qty -= sell_qty
            else:
                all_qty = sum(t[0] for t in self.extra)
                if self.extra_peak is not None \
                        and close_f < self.extra_peak * (1 - EXTRA_TRAIL_BPS / 10000.0) \
                        and self._extra_sell_ok(all_qty, qty, close):
                    orders.append(self._new_order("sell", "qty", all_qty, "extra_sell"))
                    qty -= all_qty
        else:
            self.extra_peak = None
        # Buy back sold overlay tranches (at most one per bar).
        bought_back = 0
        for s in list(self.sold):
            if bought_back >= MAX_BUYBACK_PER_BAR:
                break
            sold_qty, price, sold_seq = s
            sale_f = price / 100000.0
            if close_f <= sale_f * (1 - BUYBACK_DROP_BPS / 10000.0) \
                    or close_f >= sale_f * (1 + BUYBACK_STOP_BPS / 10000.0) \
                    or seq - sold_seq >= BUYBACK_TIMEOUT_BARS \
                    or (self.ema20.value is not None and close_f <= self.ema20.value):
                if cash >= MIN_NOTIONAL:
                    orders.append(self._new_order("buy", "notional_quote_units",
                                                  min(TRANCHE, cash), "buyback"))
                    self.sold.remove(s)
                    self.last_overlay_price = close_f
                    bought_back += 1
        # Sell a tranche into strength (laddered, at most one new sell per gap).
        eff_max = MAX_OVERLAY
        if len(self.closes) > 60:
            ret60 = (close_f / self.closes[-61] - 1) * 10000
            if ret60 >= UPTREND_CAP_RET_BPS:
                eff_max = UPTREND_CAP_MAX
        if len(self.sold) < eff_max and qty > 0 and bought_back == 0 \
                and seq - self.last_sell_seq >= SELL_GAP_BARS:
            ret15 = None
            if len(self.closes) > 15:
                ret15 = (close_f / self.closes[-16] - 1) * 10000
            extended = self.ema20.value is not None \
                and close_f >= self.ema20.value * (1 + EMA_EXT_BPS / 10000.0)
            ratchet = self.last_overlay_price is not None \
                and close_f >= self.last_overlay_price * (1 + RATCHET_BPS / 10000.0)
            near_high = False
            if len(self.closes) >= RANGE_WINDOW:
                high = max(self.closes[-RANGE_WINDOW:])
                near_high = close_f >= high * (1 - RANGE_BAND_BPS / 10000.0)
            if (ret15 is not None and ret15 >= SELL_15M_BPS) or extended or ratchet or near_high:
                sell_qty = self._sell_qty(close)
                if sell_qty > 0 and sell_qty <= qty \
                        and _value(sell_qty, close) >= MIN_NOTIONAL:
                    orders.append(self._new_order("sell", "qty", sell_qty, "overlay_sell"))
                    self.last_overlay_price = close_f
                    self.last_sell_seq = seq
        # Dip extra-long: buy a tranche after a sharp 5-minute drop under the mean.
        if len(self.extra) < MAX_EXTRA and not orders and cash >= MIN_NOTIONAL \
                and len(self.closes) > DIP_LOOKBACK:
            fell = close_f <= self.closes[-1 - DIP_LOOKBACK] * (1 - DIP_BPS / 10000.0)
            below_mean = self.ema20.value is not None and close_f < self.ema20.value
            if fell and below_mean:
                orders.append(self._new_order("buy", "notional_quote_units",
                                              min(TRANCHE, cash), "extra_buy"))
        return orders


_BOT = CoreOverlay()


def on_batch(state, batch):
    bar = batch["bars"][0] if batch["bars"] else None
    if bar is None or bar["symbol"] != SYMBOL:
        return []
    held = state.positions.get(SYMBOL)
    qty = held.qty if held else 0
    cost = held.cost if held else 0
    return _BOT.on_batch_plain(state.seq, {"o": int(bar["o"]), "h": int(bar["h"]),
                                           "l": int(bar["l"]), "c": int(bar["c"])},
                               batch["fills"], state.cash, state.equity, qty, cost)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
