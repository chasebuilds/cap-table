"""Exit waterfall: liquidation preferences, seniority, participation caps, conversion decisions, options.

Method (also in README.md, "Method"):

1. Preference stack. Every preferred class that has not converted claims multiple * invested. Classes are
   paid tier by tier from the highest seniority number down; inside a tier claims are pari passu, so a
   short tier is split in proportion to the claims.
2. Residual. What is left goes per share to common, converted preferred, participating preferred and
   in-the-money options. A participating class with a cap stops at cap * invested in total (preference
   plus participation); its excess is shared by the others. Options use the treasury method when
   net_of_strike is on: an option is in the money when its strike is below the price per share, and the
   holder gets (price - strike) per option. This is solved by repeating until the capped set and the
   in-the-money set stop changing.
3. Conversion decisions. A non-participating class, or a participating class with a cap, may convert to
   common. Decisions interact (one class converting changes the per-share value for the others), so they
   are found by best response: start with every class taking its preference, then let each class in turn
   switch if switching pays strictly more, holding the others fixed, until nobody wants to switch (a
   fixed point). If that cycles, every combination is tried and the first one where no class gains by
   switching is used. Uncapped participating preferred never converts because it always gets at least
   its as-converted share.

All amounts are Fractions, so payouts sum to the exit value exactly.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from fractions import Fraction

from .engine import CapTable
from .model import KIND_COMMON, KIND_OPTION, KIND_PREFERRED, Terms

ZERO = Fraction(0)


@dataclass
class ClassInfo:
    name: str
    terms: Terms
    shares: int
    invested: Fraction

    @property
    def claim(self) -> Fraction:
        return self.terms.multiple * self.invested

    @property
    def cap_total(self) -> Fraction | None:
        return None if self.terms.cap is None else self.terms.cap * self.invested

    @property
    def can_convert(self) -> bool:
        return not self.terms.participating or self.terms.cap is not None


@dataclass
class Payout:
    exit_value: Fraction
    by_holding: list[tuple[str, str, Fraction]]  # holder, class, amount
    decisions: dict[str, str]  # class -> "convert" | "preference" | "participate"
    price_per_share: Fraction
    rounds: int
    method: str

    def by_class(self) -> dict[str, Fraction]:
        out: dict[str, Fraction] = {}
        for _, cls, amt in self.by_holding:
            out[cls] = out.get(cls, ZERO) + amt
        return out

    def by_holder(self) -> dict[str, Fraction]:
        out: dict[str, Fraction] = {}
        for holder, _, amt in self.by_holding:
            out[holder] = out.get(holder, ZERO) + amt
        return out

    @property
    def total(self) -> Fraction:
        return sum((a for _, _, a in self.by_holding), ZERO)


def classes_of(table: CapTable, terms: dict[str, Terms]) -> dict[str, ClassInfo]:
    out: dict[str, ClassInfo] = {}
    for h in table.holdings:
        if h.kind != KIND_PREFERRED:
            continue
        t = terms.get(h.cls, Terms())
        c = out.setdefault(h.cls, ClassInfo(h.cls, t, 0, ZERO))
        c.shares += h.shares
        c.invested += h.invested
    return out


def _distribute(table: CapTable, classes: dict[str, ClassInfo], convert: dict[str, bool], exit_value: Fraction,
                net_of_strike: bool):
    """Payout per holding for a fixed set of conversion decisions."""
    remaining = exit_value
    pref_paid = {name: ZERO for name in classes}
    holding_classes = [c for c in classes.values() if not convert[c.name]]
    for seniority in sorted({c.terms.seniority for c in holding_classes}, reverse=True):
        tier = [c for c in holding_classes if c.terms.seniority == seniority]
        need = sum((c.claim for c in tier), ZERO)
        if need == 0:
            continue
        pay = min(remaining, need)
        for c in tier:
            pref_paid[c.name] = pay * c.claim / need
        remaining -= pay
    residual = remaining
    commons = [h for h in table.holdings if h.kind == KIND_COMMON]
    options = [h for h in table.holdings if h.kind == KIND_OPTION]
    sharing = [c for c in classes.values() if convert[c.name] or c.terms.participating]
    capped: set[str] = set()
    pps = ZERO
    in_money = list(options)
    for _ in range(10 * (len(classes) + len(options) + 2)):
        fixed = sum((classes[n].cap_total - pref_paid[n] for n in capped), ZERO)
        base_shares = sum(h.shares for h in commons) + sum(c.shares for c in sharing if c.name not in capped)
        in_money = list(options)
        while True:
            opt_shares = sum(h.shares for h in in_money)
            strikes = sum((h.strike * h.shares for h in in_money), ZERO) if net_of_strike else ZERO
            den = base_shares + opt_shares
            pps = (residual - fixed + strikes) / den if den else ZERO
            keep = [h for h in in_money if not net_of_strike or h.strike < pps]
            if len(keep) == len(in_money):
                break
            in_money = keep
        newly = {c.name for c in sharing if c.name not in capped and not convert[c.name]
                 and c.cap_total is not None and pref_paid[c.name] + c.shares * pps > c.cap_total}
        if not newly:
            break
        capped |= newly
    out = []
    for h in table.holdings:
        if h.kind == KIND_COMMON:
            out.append((h.holder, h.cls, h.shares * pps))
        elif h.kind == KIND_OPTION:
            if h in in_money:
                out.append((h.holder, h.cls, h.shares * (pps - h.strike if net_of_strike else pps)))
            else:
                out.append((h.holder, h.cls, ZERO))
        elif h.kind == KIND_PREFERRED:
            c = classes[h.cls]
            if convert[c.name]:
                amt = h.shares * pps
            else:
                pref = pref_paid[c.name] * h.invested / c.invested if c.invested else ZERO
                if c.name in capped:
                    part = (c.cap_total - pref_paid[c.name]) * h.shares / c.shares
                elif c.terms.participating:
                    part = h.shares * pps
                else:
                    part = ZERO
                amt = pref + part
            out.append((h.holder, h.cls, amt))
    return out, pps, capped


def _class_total(rows, name):
    return sum((a for _, cls, a in rows if cls == name), ZERO)


def waterfall(table: CapTable, terms: dict[str, Terms], exit_value, net_of_strike: bool = True) -> Payout:
    exit_value = Fraction(exit_value)
    if exit_value < 0:
        raise ValueError("exit value must be >= 0")
    classes = classes_of(table, terms)
    deciders = sorted((c for c in classes.values() if c.can_convert),
                      key=lambda c: (-c.terms.seniority, c.name))
    convert = {name: False for name in classes}
    method = "best-response fixed point"
    rounds = 0
    seen = set()
    while True:
        rounds += 1
        changed = False
        for c in deciders:
            rows, _, _ = _distribute(table, classes, convert, exit_value, net_of_strike)
            now = _class_total(rows, c.name)
            flipped = {**convert, c.name: not convert[c.name]}
            alt_rows, _, _ = _distribute(table, classes, flipped, exit_value, net_of_strike)
            if _class_total(alt_rows, c.name) > now:
                convert = flipped
                changed = True
        key = tuple(sorted(convert.items()))
        if not changed:
            break
        if key in seen or rounds > 50:
            convert = _equilibrium(table, classes, deciders, exit_value, net_of_strike)
            method = "enumerated equilibrium"
            break
        seen.add(key)
    rows, pps, capped = _distribute(table, classes, convert, exit_value, net_of_strike)
    decisions = {}
    for name, c in classes.items():
        if convert[name]:
            decisions[name] = "convert"
        elif c.terms.participating:
            decisions[name] = "participate (capped)" if name in capped else "participate"
        else:
            decisions[name] = "preference"
    return Payout(exit_value, rows, decisions, pps, rounds, method)


def _equilibrium(table, classes, deciders, exit_value, net_of_strike):
    names = [c.name for c in deciders]
    for combo in itertools.product([False, True], repeat=len(names)):
        convert = {n: False for n in classes} | dict(zip(names, combo, strict=True))
        rows, _, _ = _distribute(table, classes, convert, exit_value, net_of_strike)
        stable = True
        for n in names:
            alt, _, _ = _distribute(table, classes, {**convert, n: not convert[n]}, exit_value, net_of_strike)
            if _class_total(alt, n) > _class_total(rows, n):
                stable = False
                break
        if stable:
            return convert
    return {n: False for n in classes}


def class_payouts(table, terms, exit_value, net_of_strike=True) -> dict[str, Fraction]:
    return waterfall(table, terms, exit_value, net_of_strike).by_class()


def breakpoints(table: CapTable, terms: dict[str, Terms], max_exit, steps: int = 40,
                net_of_strike: bool = True, tol=Fraction(1)) -> list[Fraction]:
    """Exit values where some class's payout line changes slope (piecewise linear in the exit value).

    The range is split into a grid; any piece that is not linear for every class is bisected down to
    tol dollars, and the kink is placed where the straight lines on either side meet. Kinks that fall on
    a grid point are found by comparing the slopes of neighbouring pieces."""
    max_exit = Fraction(max_exit)
    tol = Fraction(tol)
    cache: dict[Fraction, dict[str, Fraction]] = {}

    def f(x):
        if x not in cache:
            cache[x] = class_payouts(table, terms, x, net_of_strike)
        return cache[x]

    keys = sorted({k for x in (Fraction(0), max_exit) for k in f(x)} | set(classes_of(table, terms))
                  | {h.cls for h in table.holdings if h.kind in (KIND_COMMON, KIND_OPTION)})

    def val(x, k):
        return f(x).get(k, ZERO)

    def linear(a, b):
        for t in (Fraction(1, 3), Fraction(1, 2), Fraction(2, 3)):
            m = a + (b - a) * t
            if any(val(m, k) != val(a, k) + (val(b, k) - val(a, k)) * t for k in keys):
                return False
        return True

    pieces: list[tuple[Fraction, Fraction, bool]] = []

    def split(a, b):
        if linear(a, b):
            pieces.append((a, b, True))
        elif b - a <= tol:
            pieces.append((a, b, False))
        else:
            m = (a + b) / 2
            split(a, m)
            split(m, b)

    grid = [max_exit * i / steps for i in range(steps + 1)]
    for a, b in itertools.pairwise(grid):
        split(a, b)

    def slope(a, b, k):
        return (val(b, k) - val(a, k)) / (b - a)

    found: list[Fraction] = []
    for i, (a, b, lin) in enumerate(pieces):
        if lin:
            if i + 1 < len(pieces) and pieces[i + 1][2]:
                c, d, _ = pieces[i + 1]
                if any(slope(a, b, k) != slope(c, d, k) for k in keys):
                    found.append(b)
            continue
        left = pieces[i - 1] if i > 0 else None
        right = pieces[i + 1] if i + 1 < len(pieces) else None
        if not (left and right and left[2] and right[2]):
            found.append((a + b) / 2)
            continue
        best = None
        for k in keys:
            sl, sr = slope(left[0], left[1], k), slope(right[0], right[1], k)
            if sl != sr:
                x = (val(right[0], k) - sr * right[0] - val(left[1], k) + sl * left[1]) / (sl - sr)
                if a <= x <= b:
                    best = x
                    break
        found.append(best if best is not None else (a + b) / 2)
    out: list[Fraction] = []
    for x in sorted(found):
        if x <= 0 or x >= max_exit:
            continue
        if not out or x - out[-1] > tol:
            out.append(x)
    return out


def exit_grid(max_exit, steps: int = 20) -> list[Fraction]:
    max_exit = Fraction(max_exit)
    return [max_exit * i / steps for i in range(steps + 1)]
