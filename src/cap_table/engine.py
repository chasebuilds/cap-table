"""Round engine: note interest, SAFE and note conversion, the option pool shuffle and price per share.

Method (also in README.md, "Method"):

For one priced round let C be the fully diluted shares before the round (issued shares, granted options,
unallocated pool), V the pre-money valuation, M the new money, U the unallocated pool and t the pool
target. Unknowns are the conversion shares x_i of each SAFE or note, the new pool shares N, the
pricing basis F (pre-money fully diluted shares) and the post-round total P. Price per share is V / F.

  F = C + sum(x) + N                (pool mode "pre-money": the top-up is in the pre-money)
  F = C + sum(x)                    (pool mode "post-money": the top-up dilutes the new money too)
  P = F + M * F / V  (+ N in post-money pool mode)
  N = t * P - U                     (or N = 0 when the existing pool already meets the target)

Each convertible is in one regime:
  round / discount:      x_i = A_i / ((1 - d_i) * V / F)
  post-money cap:        x_i = (A_i / cap_i) * (C + sum(x))   (other converting securities count,
                                                               the new pool top-up does not)
  pre-money cap:         x_i = A_i * (C + N) / cap_i          (pool increase counts, converting
                                                               securities do not)

For a fixed choice of regimes these are linear, so they are solved exactly with Fractions (a closed-form
solve, no numeric tolerance). Then each convertible's cap price and discount price are compared and the
lower price wins. If any choice changed, the system is solved again; this repeats to a fixed point.
A cycle falls back to trying every regime combination and keeping the first consistent one.
Shares are rounded down at issuance; the dropped fraction and its cash value are reported as residue.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from fractions import Fraction

from .model import (
    KIND_POOL,
    KIND_PREFERRED,
    POOL,
    POOL_HOLDER,
    Convertible,
    Holding,
    InputError,
    Round,
    Scenario,
    Terms,
)

ZERO = Fraction(0)
ONE = Fraction(1)


class CapTable:
    """An ordered list of holdings with fully diluted totals."""

    def __init__(self, holdings):
        self.holdings: list[Holding] = [h for h in holdings if h.shares > 0]

    @property
    def total(self) -> int:
        return sum(h.shares for h in self.holdings)

    def pct(self, shares: int) -> Fraction:
        return Fraction(shares, self.total) if self.total else ZERO

    def _group(self, key) -> dict[str, int]:
        out: dict[str, int] = {}
        for h in self.holdings:
            out[key(h)] = out.get(key(h), 0) + h.shares
        return out

    def by_holder(self) -> dict[str, int]:
        return self._group(lambda h: h.holder)

    def by_class(self) -> dict[str, int]:
        return self._group(lambda h: h.cls)

    def ownership(self) -> dict[str, Fraction]:
        return {k: self.pct(v) for k, v in self.by_holder().items()}

    def unallocated(self) -> int:
        return sum(h.shares for h in self.holdings if h.kind == KIND_POOL)

    def add(self, items) -> CapTable:
        merged = list(self.holdings)
        for h in items:
            for i, old in enumerate(merged):
                if (old.holder, old.cls, old.kind, old.strike) == (h.holder, h.cls, h.kind, h.strike):
                    merged[i] = Holding(old.holder, old.cls, old.shares + h.shares, old.kind,
                                        old.invested + h.invested, old.strike)
                    break
            else:
                merged.append(h)
        return CapTable(merged)


def accrued_interest(c: Convertible, on=None) -> Fraction:
    """Interest on a note. Actual/365 day count. Compound notes compound by whole periods and accrue
    simple interest on the stub period left over."""
    if c.kind != "note" or c.rate == 0:
        return ZERO
    if c.accrual_days is not None:
        days = c.accrual_days
    elif c.issue_date is not None and on is not None:
        days = (on - c.issue_date).days
    else:
        raise InputError(f"{c.name}: give accrual_days, or issue_date plus a round date, to accrue interest")
    if days < 0:
        raise InputError(f"{c.name}: round date is before the note's issue date")
    years = Fraction(days, 365)
    if c.interest == "simple":
        return c.principal * c.rate * years
    n = c.periods_per_year
    full = math.floor(years * n)
    stub = years - Fraction(full, n)
    amount = c.principal * (1 + c.rate / n) ** full * (1 + c.rate * stub)
    return amount - c.principal


def resolve_mfn(pending: list[Convertible]) -> list[Convertible]:
    """An MFN SAFE takes the best terms of SAFEs listed after it: the lowest cap (with that SAFE's cap
    basis) and the highest discount. With no later SAFE it stays uncapped at the round price."""
    out = []
    for i, c in enumerate(pending):
        if not c.mfn:
            out.append(c)
            continue
        later = [s for s in pending[i + 1:] if s.kind == "safe" and not s.mfn]
        capped = [s for s in later if s.cap is not None]
        best = min(capped, key=lambda s: s.cap) if capped else None
        disc = max([c.discount] + [s.discount for s in later])
        out.append(Convertible(c.name, c.investor, c.kind, c.principal,
                               best.basis if best else "none", best.cap if best else None,
                               disc, mfn=True, converts_at=c.converts_at, issue_date=c.issue_date))
    return out


@dataclass
class Conversion:
    name: str
    investor: str
    kind: str
    principal: Fraction
    interest: Fraction
    regime: str  # "cap", "discount" or "round"
    price: Fraction
    cap_price: Fraction | None
    discount_price: Fraction
    shares: int
    exact_shares: Fraction
    effective_pre_money: Fraction
    effective_post_money: Fraction | None
    basis: str
    mfn: bool = False

    @property
    def amount(self) -> Fraction:
        return self.principal + self.interest

    @property
    def residue_shares(self) -> Fraction:
        return self.exact_shares - self.shares

    @property
    def residue_cash(self) -> Fraction:
        return self.amount - self.shares * self.price


@dataclass
class Purchase:
    investor: str
    amount: Fraction
    shares: int
    exact_shares: Fraction
    price: Fraction

    @property
    def residue_cash(self) -> Fraction:
        return self.amount - self.shares * self.price


@dataclass
class RoundResult:
    round: Round
    price: Fraction
    pricing_shares: Fraction  # F, the pre-money fully diluted basis (exact)
    pool_new: int
    pool_new_exact: Fraction
    conversions: list[Conversion]
    purchases: list[Purchase]
    before: CapTable
    after: CapTable
    regime_iterations: int
    method: str
    notes: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.round.name

    @property
    def post_money(self) -> Fraction:
        return self.price * self.after.total

    @property
    def pool_after_pct(self) -> Fraction:
        return self.after.pct(self.after.unallocated())

    def dilution(self) -> list[dict]:
        before, after = self.before.ownership(), self.after.ownership()
        rows = []
        for holder in list(dict.fromkeys([*before, *after])):
            b, a = before.get(holder, ZERO), after.get(holder, ZERO)
            rows.append({"holder": holder, "before": b, "after": a, "change": a - b,
                         "relative": (ONE - a / b) if b else None})
        return rows


def _solve_linear(a: list[list[Fraction]], b: list[Fraction]) -> list[Fraction]:
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = next((r for r in range(col, n) if m[r][col] != 0), None)
        if piv is None:
            raise InputError("conversion system is singular (post-money SAFE caps claim 100% or more)")
        m[col], m[piv] = m[piv], m[col]
        p = m[col][col]
        m[col] = [v / p for v in m[col]]
        for r in range(n):
            if r != col and m[r][col] != 0:
                f = m[r][col]
                m[r] = [rv - f * cv for rv, cv in zip(m[r], m[col], strict=True)]
    return [m[i][n] for i in range(n)]


def _system(rnd: Round, C: Fraction, U: Fraction, amounts, convs, regimes, topup: bool):
    k = len(convs)
    iN, iF, iP = k, k + 1, k + 2
    size = k + 3
    V, M = rnd.pre_money, rnd.new_money
    pre_pool = rnd.pool_mode == "pre-money"
    rows, rhs = [], []

    def row():
        return [ZERO] * size

    r = row()  # F - sum x - N(pre) = C
    r[iF] = ONE
    for i in range(k):
        r[i] = -ONE
    if pre_pool:
        r[iN] = -ONE
    rows.append(r)
    rhs.append(C)
    r = row()  # P - F(1 + M/V) - N(post) = 0
    r[iP] = ONE
    r[iF] = -(ONE + M / V)
    if not pre_pool:
        r[iN] = -ONE
    rows.append(r)
    rhs.append(ZERO)
    r = row()
    r[iN] = ONE
    if topup:
        r[iP] = -rnd.pool_target
        rhs.append(-U)
    else:
        rhs.append(ZERO)
    rows.append(r)
    for i, (c, reg) in enumerate(zip(convs, regimes, strict=True)):
        r = row()
        r[i] = ONE
        A = amounts[i]
        if reg == "cap" and c.basis == "post-money":
            f = A / c.cap
            for j in range(k):
                r[j] -= f
            rhs.append(f * C)
        elif reg == "cap":  # pre-money basis
            r[iN] = -A / c.cap
            rhs.append(A * C / c.cap)
        else:
            r[iF] = -A / ((ONE - c.discount) * V)
            rhs.append(ZERO)
        rows.append(r)
    sol = _solve_linear(rows, rhs)
    return sol[:k], sol[iN], sol[iF], sol[iP]


def _prices(rnd, C, convs, x, N, F):
    p = rnd.pre_money / F
    T = C + sum(x, ZERO)
    out = []
    for c in convs:
        disc = p * (ONE - c.discount)
        if c.cap is None:
            capp = None
        elif c.basis == "post-money":
            capp = c.cap / T
        else:
            capp = c.cap / (C + N)
        out.append((capp, disc))
    return p, out


def _best(capp, disc) -> str:
    return "cap" if capp is not None and capp < disc else "discount"


def solve_round(table: CapTable, rnd: Round, pending: list[Convertible]) -> RoundResult:
    C = Fraction(table.total)
    U = Fraction(table.unallocated())
    convs = resolve_mfn(pending)
    amounts = [c.principal + accrued_interest(c, rnd.date) for c in convs]
    post_f = sum((a / c.cap for a, c in zip(amounts, convs, strict=True)
                  if c.basis == "post-money" and c.cap is not None), ZERO)
    if post_f >= 1:
        raise InputError(f"{rnd.name}: post-money SAFE amounts over caps sum to {float(post_f):.2%}, must be < 100%")
    topup = rnd.pool_target is not None
    regimes = ["cap" if c.cap is not None else "discount" for c in convs]
    seen = set()
    iterations = 0
    method = "fixed-point"
    while True:
        iterations += 1
        x, N, F, P = _system(rnd, C, U, amounts, convs, regimes, topup)
        if topup and N < 0:
            topup = False
            continue
        _, prices = _prices(rnd, C, convs, x, N, F)
        wanted = [reg if (capp == disc) else _best(capp, disc) for reg, (capp, disc) in zip(regimes, prices, strict=True)]
        if wanted == regimes:
            break
        key = tuple(wanted)
        if key in seen or iterations > 64:
            regimes = _enumerate(rnd, C, U, amounts, convs, topup)
            x, N, F, P = _system(rnd, C, U, amounts, convs, regimes, topup)
            method = "enumerated"
            break
        seen.add(tuple(regimes))
        regimes = wanted
    p, prices = _prices(rnd, C, convs, x, N, F)
    T = C + sum(x, ZERO)
    conversions, new = [], []
    for c, A, reg, (capp, disc) in zip(convs, amounts, regimes, prices, strict=True):
        price = capp if reg == "cap" else disc
        shares = math.floor(A / price)
        label = reg if reg == "cap" or c.discount else "round"
        conversions.append(Conversion(
            c.name, c.investor, c.kind, c.principal, A - c.principal, label, price, capp, disc, shares, A / price,
            price * F, price * T if c.basis == "post-money" else None, c.basis, c.mfn))
        new.append(Holding(c.investor, rnd.cls, shares, KIND_PREFERRED, A))
    purchases = []
    for inv in rnd.investors:
        exact = inv.amount / p
        sh = math.floor(exact)
        purchases.append(Purchase(inv.name, inv.amount, sh, exact, p))
        new.append(Holding(inv.name, rnd.cls, sh, KIND_PREFERRED, inv.amount))
    pool_new = math.floor(N) if N > 0 else 0
    if pool_new:
        new.append(Holding(POOL_HOLDER, POOL, pool_new, KIND_POOL))
    after = table.add(new)
    notes = []
    if rnd.pool_target is not None and not topup:
        notes.append("existing unallocated pool already meets the target; no top-up")
    return RoundResult(rnd, p, F, pool_new, N if N > 0 else ZERO, conversions, purchases, table, after,
                       iterations, method, notes)


def _enumerate(rnd, C, U, amounts, convs, topup):
    choices = [("cap", "discount") if c.cap is not None else ("discount",) for c in convs]
    for combo in itertools.product(*choices):
        regs = list(combo)
        x, N, F, _ = _system(rnd, C, U, amounts, convs, regs, topup)
        if F <= 0 or any(v < 0 for v in x):
            continue
        _, prices = _prices(rnd, C, convs, x, N, F)
        if all(capp == disc or _best(capp, disc) == r for r, (capp, disc) in zip(regs, prices, strict=True)):
            return regs
    raise InputError(f"{rnd.name}: no consistent conversion regime found")


@dataclass
class Model:
    scenario: Scenario
    initial: CapTable
    rounds: list[RoundResult]
    outstanding: list[Convertible]

    @property
    def final(self) -> CapTable:
        return self.rounds[-1].after if self.rounds else self.initial

    def terms(self) -> dict[str, Terms]:
        out = dict(self.scenario.terms)
        for r in self.scenario.rounds:
            out[r.cls] = r.terms
        return out

    def stages(self) -> list[tuple[str, CapTable]]:
        return [("Start", self.initial)] + [(r.name, r.after) for r in self.rounds]


def run(scenario: Scenario) -> Model:
    table = CapTable(scenario.holdings)
    initial = table
    pending = list(scenario.convertibles)
    results = []
    for rnd in scenario.rounds:
        converting = [c for c in pending if c.converts_at in (None, rnd.name)]
        pending = [c for c in pending if c not in converting]
        res = solve_round(table, rnd, converting)
        results.append(res)
        table = res.after
    return Model(scenario, initial, results, pending)
