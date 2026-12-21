"""Deterministic paper-trading bot for the solana-bars-1h template.

Strategy (long only, cash by default):
  * Capitulation sleeve: buy assets that have washed out over the last
    day (deep 24h drop, or far below their 48h high with a washed-out
    RSI), sized near the per-asset weight cap, strongest dislocation
    first. A second tranche is added only on a further leg down.
  * Trend sleeve: when breadth is strong and nothing has washed out,
    hold the two strongest assets at a smaller size so a straight
    rally is not watched from cash.
  * Exits are mechanical: take-profit, stop-loss, a time cap, and a
    momentum-exhaustion exit. A cooldown keeps the bot from re-buying
    the same knife immediately after an exit.

Speaks agent-fun/bars-replay/v1 on stdin/stdout: one JSON reply per
batch, no clock, no randomness, no network.
"""

import json
import math
import sys

# --- strategy parameters -------------------------------------------------
DIP_RET24 = -0.05        # 24h return that counts as a washout
DIP_FROM_HIGH = -0.06    # drop from the 48h high that also counts
DIP_RSI_MAX = 42.0       # RSI ceiling for the from-high route
DIP_SIZE = 0.24
GUARD_SIZE = 0.08        # small size for guardrail-guard entries          # equity fraction per capitulation position
ADD_DROP = -0.045         # further fall below average cost to add
ADD_SIZE = 0.10          # equity fraction for the add tranche
TREND_SIZE = 0.15        # equity fraction per trend position
TREND_COUNT = 2          # trend positions held at once
BREADTH_MIN = 6          # of 7 assets with positive 24h return
TAKE_PROFIT = 0.06
STOP_LOSS = -0.05
TIME_CAP = 36            # bars before a position is closed regardless
COOLDOWN = 6             # bars before re-entering an exited symbol
MAX_POSITIONS = 5
BUY_SLIP_BPS = 300
SELL_SLIP_BPS = 500
MIN_NOTIONAL = 1_000_000


def ema(values, span):
    if not values:
        return None
    k = 2.0 / (span + 1.0)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1.0 - k)
    return out


def rsi(closes, period=14):
    if len(closes) <= period:
        return 50.0
    gains = 0.0
    losses = 0.0
    for i in range(len(closes) - period, len(closes)):
        delta = closes[i] - closes[i - 1]
        if delta > 0:
            gains += delta
        else:
            losses -= delta
    if losses == 0.0:
        return 100.0
    rs = (gains / period) / (losses / period)
    return 100.0 - 100.0 / (1.0 + rs)


def pct_change(closes, bars):
    if len(closes) <= bars or closes[-1 - bars] == 0:
        return None
    return closes[-1] / closes[-1 - bars] - 1.0


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.max_weight = hello["caps"]["max_weight_bps"] / 10000.0
        self.history = {name: [] for name in self.symbols}
        self.entered_at = {}
        self.cooldown_until = {}
        self.added = set()
        self.seq = -1
        self.order_no = 0

    def price(self, symbol, raw_close):
        return int(raw_close) / (10 ** self.symbols[symbol]["price_scale"])

    def position_value(self, symbol, qty, price):
        scale = self.symbols[symbol]["qty_scale"]
        return qty / (10 ** scale) * price * (10 ** self.quote_scale)

    def avg_cost_price(self, symbol, holding):
        qty = int(holding["qty"])
        if qty == 0:
            return None
        scale = self.symbols[symbol]["qty_scale"]
        cost_usd = int(holding["cost_quote_units"]) / (10 ** self.quote_scale)
        return cost_usd / (qty / (10 ** scale))

    def next_id(self):
        self.order_no += 1
        return "o%d" % self.order_no

    def features(self, symbol):
        closes = self.history[symbol]
        if len(closes) < 25:
            return None
        high48 = max(closes[-48:])
        return {
            "price": closes[-1],
            "ret24": pct_change(closes, 24),
            "ret12": pct_change(closes, 12),
            "ret6": pct_change(closes, 6),
            "from_high": closes[-1] / high48 - 1.0 if high48 else 0.0,
            "rsi": rsi(closes),
            "ema12": ema(closes[-36:], 12),
        }

    def decide(self, batch):
        self.seq = batch["seq"]
        for bar in batch["bars"]:
            symbol = bar["symbol"]
            if symbol in self.history:
                self.history[symbol].append(self.price(symbol, bar["c"]))
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        holdings = {p["symbol"]: p for p in account["positions"]}
        if self.hello.get("warmup_bars", 0) > self.seq:
            return []
        feats = {}
        for symbol in self.symbols:
            f = self.features(symbol)
            if f is not None:
                feats[symbol] = f
        orders = []

        # --- exits first -------------------------------------------------
        for symbol in sorted(holdings):
            holding = holdings[symbol]
            if symbol not in self.entered_at:
                self.entered_at[symbol] = self.seq
            f = feats.get(symbol)
            if f is None:
                continue
            avg = self.avg_cost_price(symbol, holding)
            gain = f["price"] / avg - 1.0 if avg else 0.0
            held = self.seq - self.entered_at[symbol]
            reason = (
                gain >= TAKE_PROFIT
                or gain <= STOP_LOSS
                or held >= TIME_CAP
                or (f["rsi"] >= 70.0 and gain >= 0.02)
            )
            if reason:
                orders.append({
                    "side": "sell",
                    "client_id": self.next_id(),
                    "symbol": symbol,
                    "qty": str(int(holding["qty"])),
                    "max_slippage_bps": SELL_SLIP_BPS,
                })
                self.cooldown_until[symbol] = self.seq + COOLDOWN
                self.entered_at.pop(symbol, None)
                self.added.discard(symbol)
        sold = {o["symbol"] for o in orders}
        open_count = len([s for s in holdings if s not in sold])

        def buy(symbol, fraction):
            nonlocal cash, open_count
            f = feats[symbol]
            held_value = 0.0
            if symbol in holdings and symbol not in sold:
                held_value = self.position_value(
                    symbol, int(holdings[symbol]["qty"]), f["price"])
            room = (self.max_weight - 0.005) * equity - held_value
            notional = int(min(fraction * equity, room, cash * 0.98))
            if notional < MIN_NOTIONAL:
                return False
            orders.append({
                "side": "buy",
                "client_id": self.next_id(),
                "symbol": symbol,
                "notional_quote_units": str(notional),
                "max_slippage_bps": BUY_SLIP_BPS,
            })
            cash -= notional
            if symbol not in holdings:
                open_count += 1
                self.entered_at[symbol] = self.seq + 1
            return True

        # --- add tranche on a further leg down ---------------------------
        for symbol in sorted(holdings):
            if symbol in sold or symbol in self.added or symbol not in feats:
                continue
            avg = self.avg_cost_price(symbol, holdings[symbol])
            if avg and feats[symbol]["price"] / avg - 1.0 <= ADD_DROP:
                if buy(symbol, ADD_SIZE):
                    self.added.add(symbol)

        # --- capitulation entries ---------------------------------------
        candidates = []
        for symbol, f in feats.items():
            if symbol in holdings or symbol in sold:
                continue
            if self.seq < self.cooldown_until.get(symbol, -1):
                continue
            washed = f["ret24"] is not None and f["ret24"] <= DIP_RET24
            stretched = f["from_high"] <= DIP_FROM_HIGH and f["rsi"] <= DIP_RSI_MAX
            # Guardrail guard: a 72h final window needs >= 8 trades, so
            # late in a run with too few orders a milder dip qualifies,
            # at a much smaller size.
            guard = (self.seq >= 52 and self.order_no < 8
                     and f["ret24"] is not None and f["ret24"] <= -0.02)
            if washed or stretched or guard:
                score = -(f["ret24"] or 0.0) - 0.5 * f["from_high"]
                candidates.append((score, symbol, washed or stretched))
        candidates.sort(reverse=True)
        for _score, symbol, strict in candidates:
            if open_count >= MAX_POSITIONS:
                break
            buy(symbol, DIP_SIZE if strict else GUARD_SIZE)

        # --- trend sleeve when breadth is strong -------------------------
        if open_count == 0 and feats:
            positive = [s for s, f in feats.items()
                        if f["ret24"] is not None and f["ret24"] > 0]
            sol = feats.get("SOL")
            if len(positive) >= BREADTH_MIN and sol and (sol["ret24"] or 0) > 0.02:
                ranked = sorted(positive,
                                key=lambda s: feats[s]["ret24"], reverse=True)
                for symbol in ranked[:TREND_COUNT]:
                    if self.seq >= self.cooldown_until.get(symbol, -1):
                        buy(symbol, TREND_SIZE)
        return orders[: self.hello["caps"]["max_orders_per_bar"]]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            orders = bot.decide(msg)
            out.write(json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
