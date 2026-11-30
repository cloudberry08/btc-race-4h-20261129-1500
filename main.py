"""BTC scalp race bot: long-biased core plus a trade-count governor.

Strategy, in plain terms
------------------------
The dev window teaches one hard lesson: on 1-minute cbBTC bars the average
absolute move is ~2.4 bps while a full-size round trip costs ~26 bps (and a
$100 round trip still costs ~15 bps). Fast trend rules (EMA 8/21 cross, the
house baseline) lose about $91 on the dev window by buying tops and selling
bottoms one bar late; buy-and-hold makes about +$6.40. There is no reliable
1-minute edge here, so this bot does not chase one:

1. CORE: buy $990 of cbBTC in 9 tranches of $110 over the first 9 tradable
   bars, then stay long. The pool resets every bar, so nine $110 buys pay
   ~1.7 bps of impact each instead of one $990 buy paying ~15.6 bps -- worth
   about $1.60 a run. The race is 4 hours; BTC's 4-hour moves are +/-100-230
   bps on this data, which dwarfs the ~15 bps a $100 slice costs to trade.
   Being long captures the upside tail, which is what the prize places
   reward.
2. GOVERNOR: the guardrails need at least 20 trades on the race window, so
   the bot keeps a $100 slice oscillating between $990 and $890 of exposure.
   It sells the slice only into strength (close at least 2 bps above the
   close the last buy was decided on) and buys it back only into weakness
   (close at least 2 bps below the close the last sell was decided on), and
   it forces the trade when it falls 2 trades behind its pace. Pace is one
   trade per 10 tradable bars for the first 240 bars (the race length), then
   one per 48 bars. A forced pair costs ~$0.15; that is the cheapest honest
   price for the 20-trade bar, and it is only paid when the price itself has
   not already produced the trades.
3. SAFETY: max drawdown stays tiny (position is at most $990 of a $1,000
   start, BTC 4-hour drawdowns on the dev data are ~2%). No shorts, no
   leverage, one position, one order per bar at most, $100 minimum slices,
   max slippage 200 bps so a freak fill is rejected rather than chased.

Determinism: every decision comes from the hello, the batch bars, the fills
and the account the harness sends. No clock, no environment, no randomness,
no files. Trade counts and last fill prices are updated only from fills the
harness reports, never assumed from orders sent, so a rejected order is
simply retried in the same direction on the next bar.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- sizing (quote units: 1 USDC = 1,000,000 units) ---
CORE_NOTIONAL = 990_000_000      # $990 core, built in tranches
CORE_TRANCHES = 9                # ...of $110 each, one per bar
TRANCHE_NOTIONAL = CORE_NOTIONAL // CORE_TRANCHES
SLICE_NOTIONAL = 100_000_000     # $100 governor slice
MAX_SLIPPAGE_BPS = 200           # reject a fill more than 2% past the close
PACE_BARS = 10                   # one trade per 10 tradable bars (first 240)
PACE_BARS_LATE = 48              # ...then one per 48 bars once past race length
RACE_BARS = 240                  # the race window is 240 one-minute bars
MIN_GAP_BARS = 6                 # at least 6 bars between governor trades
FORCE_BEHIND = 2                 # force the trade when this far behind pace
COND_BPS = 2                     # sell into +2 bps, buy into -2 bps (vs last fill)


def trades_needed(i):
    """How many filled trades the pace demands after i tradable bars."""
    if i < RACE_BARS:
        return (i + 1) // PACE_BARS
    return RACE_BARS // PACE_BARS + (i - RACE_BARS + 1) // PACE_BARS_LATE


class Bot:
    def __init__(self):
        self.symbol = None
        self.price_scale = 5
        self.qty_scale = 8
        self.quote_scale = 6
        self.trades = 0            # filled orders, counted from batch fills only
        self.last_trade = -10**9   # tradable index of the last filled order
        self.have_full = False     # True after a buy fill, False after a sell fill
        self.last_buy_close = None  # close the last buy was decided on
        self.last_sell_close = None  # close the last sell was decided on
        self.core_built = 0        # buy-fill notionals toward the $990 core
        self.pending_close = {}    # client_id -> close an order was decided on

    def on_hello(self, state):
        hello = state.hello
        self.symbol = hello["symbols"][0]["symbol"]
        sym = hello["symbols"][0]
        self.price_scale = sym["price_scale"]
        self.qty_scale = sym["qty_scale"]
        self.quote_scale = hello["capital"]["quote_scale"]

    def _qty_for(self, notional, close):
        """Smallest qty worth at least `notional` at `close` (integer math)."""
        num = notional * 10 ** (self.qty_scale + self.price_scale)
        den = close * 10 ** self.quote_scale
        return -(-num // den)

    def _send(self, state, side, symbol, amount_key, amount):
        """One order with an explicit client id, remembering its close."""
        cid = state.client_id()
        self.pending_close[cid] = state.close(symbol)
        return {"side": side, "symbol": symbol, "client_id": cid,
                amount_key: amount, "max_slippage_bps": MAX_SLIPPAGE_BPS}

    def on_batch(self, state, batch):
        # Reconcile with what the harness reports: fills first, never assumed.
        for fill in batch.get("fills", []):
            cid = str(fill.get("client_id", ""))
            if cid.startswith("_"):
                continue
            ref_close = self.pending_close.pop(cid, None)
            if fill.get("status") != "filled":
                continue
            self.trades += 1
            self.last_trade = state.seq - 1 - state.warmup_bars
            if fill["side"] == "buy":
                self.last_buy_close = ref_close
                self.have_full = True
                self.core_built += int(fill["notional_quote_units"])
            else:
                self.last_sell_close = ref_close
                self.have_full = False

        if state.warming_up:
            return []
        i = state.seq - state.warmup_bars
        if i < 0:
            return []

        held = state.positions.get(self.symbol)
        qty = held.qty if held is not None else 0
        close = state.close(self.symbol)
        if close is None:
            return []

        # Build the $990 core in $110 tranches, one per bar (a rejected
        # tranche is retried: core_built only moves on fills).
        if self.core_built < CORE_NOTIONAL:
            amount = min(TRANCHE_NOTIONAL, CORE_NOTIONAL - self.core_built)
            if state.cash >= amount:
                return [self._send(state, "buy", self.symbol,
                                   "notional_quote_units", amount)]
            if state.cash >= SLICE_NOTIONAL:
                return [self._send(state, "buy", self.symbol,
                                   "notional_quote_units", state.cash)]
            return []
        if qty == 0:
            return []

        # Governor: keep the 20-trade pace with $100 slice trades.
        if self.trades < trades_needed(i) and i - self.last_trade >= MIN_GAP_BARS:
            behind = trades_needed(i) - self.trades
            if self.have_full:
                # Sell the slice into strength, or when behind pace.
                ok = (self.last_buy_close is None
                      or close * 10000 >= self.last_buy_close * (10000 + COND_BPS)
                      or behind >= FORCE_BEHIND)
                if ok:
                    want = self._qty_for(SLICE_NOTIONAL, close)
                    if want < qty:
                        return [self._send(state, "sell", self.symbol,
                                           "qty", want)]
                    return [self._send(state, "sell", self.symbol,
                                       "qty", qty)]
            else:
                # Buy the slice back into weakness, or when behind pace.
                ok = (self.last_sell_close is None
                      or close * 10000 <= self.last_sell_close * (10000 - COND_BPS)
                      or behind >= FORCE_BEHIND)
                if ok and state.cash >= SLICE_NOTIONAL:
                    return [self._send(state, "buy", self.symbol,
                                       "notional_quote_units", SLICE_NOTIONAL)]
        return []


BOT = Bot()
makefun_bars.run(BOT.on_batch, on_hello=BOT.on_hello)
