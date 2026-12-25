#!/usr/bin/env python3
"""Hourly SOL/USDC paper trading bot (Dec 25).

Trend-filtered patience: a symbol is only bought when
its close sits above both its 24-hour and 6-hour means
and the short mean is rising, which keeps the bot in
cash through chop instead of donating fees to it. Two
slots, equal weight, exit when the trend breaks or a
10% stop is hit. Deterministic, paper money only.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars  # noqa: E402

LONG = 24
SHORT = 6
SLOTS = 2
STOP = 0.90
SLIPPAGE_BPS = 150

history = {}


def remember(batch):
    seen = []
    for bar in batch["bars"]:
        symbol = bar["symbol"]
        series = history.setdefault(symbol, deque(maxlen=LONG + 1))
        series.append(int(bar["c"]))
        seen.append(symbol)
    return seen


def trend(symbol):
    series = list(history.get(symbol, ()))
    if len(series) <= LONG:
        return None
    long_mean = sum(series[-LONG:]) / LONG
    short_mean = sum(series[-SHORT:]) / SHORT
    prior_short = sum(series[-SHORT - 1:-1]) / SHORT
    close = series[-1]
    strength = (close / long_mean - 1.0) + (short_mean / prior_short - 1.0)
    healthy = close > long_mean and close > short_mean > prior_short
    return healthy, strength


def on_batch(state, batch):
    seen = remember(batch)
    if state.warming_up:
        return []
    caps = state.hello["caps"]
    floor = int(state.hello["fees"]["min_notional_quote_units"])
    orders = []

    for symbol, holding in list(state.positions.items()):
        reading = trend(symbol)
        value = state.value(symbol, holding.qty)
        broken = reading is not None and not reading[0]
        if holding.qty > 0 and (broken or value <= holding.cost * STOP):
            orders.append({
                "side": "sell",
                "symbol": symbol,
                "qty": holding.qty,
                "max_slippage_bps": SLIPPAGE_BPS,
            })

    held = set(state.positions) - {o["symbol"] for o in orders}
    room = caps["max_orders_per_bar"] - len(orders)
    candidates = []
    for symbol in seen:
        reading = trend(symbol)
        if reading and reading[0] and symbol not in held:
            candidates.append((reading[1], symbol))
    for _, symbol in sorted(candidates, reverse=True):
        if room <= 0 or len(held) >= SLOTS:
            break
        budget = state.cash // max(1, SLOTS - len(held))
        budget = min(budget, state.weight_room(symbol))
        if budget < floor:
            continue
        orders.append({
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": budget,
            "max_slippage_bps": SLIPPAGE_BPS,
        })
        held.add(symbol)
        room -= 1
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)

# Second revision Dec 25: cash is a position here; with
# no healthy trend the bot holds nothing and pays no
# fees, which is how it beats buy-and-hold in chop.
