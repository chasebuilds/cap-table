"""Plain outputs: text, CSV, JSON and Markdown for cap tables, rounds, waterfalls and comparisons."""

from __future__ import annotations

import csv
import io
import json
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction

from .engine import CapTable, Model, RoundResult
from .waterfall import Payout

FORMATS = ("text", "csv", "json", "md")


def dec(f: Fraction, places: int) -> Decimal:
    q = Decimal(1).scaleb(-places)
    return (Decimal(f.numerator) / Decimal(f.denominator)).quantize(q, rounding=ROUND_HALF_EVEN)


def money(f: Fraction, places: int = 2) -> str:
    return f"${dec(f, places):,}"


def price(f: Fraction) -> str:
    return f"${dec(f, 6):,}"


def pct(f: Fraction, places: int = 4) -> str:
    return f"{dec(f * 100, places)}%"


def num(n) -> str:
    return f"{n:,}"


# ---------- structured rows ----------

def table_rows(table: CapTable) -> list[dict]:
    rows = []
    for h in table.holdings:
        rows.append({"holder": h.holder, "class": h.cls, "kind": h.kind, "shares": h.shares,
                     "ownership": table.pct(h.shares), "invested": h.invested, "strike": h.strike})
    return rows


def class_rows(table: CapTable) -> list[dict]:
    return [{"class": k, "shares": v, "ownership": table.pct(v)} for k, v in table.by_class().items()]


def holder_matrix(model: Model) -> tuple[list[str], list[str], list[list[Fraction]]]:
    """Holders x stages ownership matrix."""
    stages = model.stages()
    holders = list(dict.fromkeys(h for _, t in stages for h in t.by_holder()))
    matrix = [[t.ownership().get(h, Fraction(0)) for _, t in stages] for h in holders]
    return holders, [s for s, _ in stages], matrix


def round_dict(r: RoundResult) -> dict:
    return {
        "round": r.name,
        "class": r.round.cls,
        "pre_money": str(dec(r.round.pre_money, 2)),
        "new_money": str(dec(r.round.new_money, 2)),
        "price_per_share": str(dec(r.price, 6)),
        "price_exact": f"{r.price.numerator}/{r.price.denominator}",
        "pricing_shares_exact": str(dec(r.pricing_shares, 4)),
        "post_money_at_price": str(dec(r.post_money, 2)),
        "pool_mode": r.round.pool_mode,
        "pool_target": None if r.round.pool_target is None else str(dec(r.round.pool_target, 6)),
        "pool_new_shares": r.pool_new,
        "pool_after_pct": str(dec(r.pool_after_pct * 100, 6)),
        "solve": {"method": r.method, "iterations": r.regime_iterations},
        "conversions": [{
            "name": c.name, "investor": c.investor, "kind": c.kind, "basis": c.basis, "mfn": c.mfn,
            "principal": str(dec(c.principal, 2)), "interest": str(dec(c.interest, 2)),
            "regime": c.regime, "price": str(dec(c.price, 6)),
            "cap_price": None if c.cap_price is None else str(dec(c.cap_price, 6)),
            "discount_price": str(dec(c.discount_price, 6)), "shares": c.shares,
            "residue_shares": str(dec(c.residue_shares, 6)), "residue_cash": str(dec(c.residue_cash, 2)),
            "effective_pre_money": str(dec(c.effective_pre_money, 2)),
            "effective_post_money": None if c.effective_post_money is None else str(dec(c.effective_post_money, 2)),
        } for c in r.conversions],
        "purchases": [{"investor": p.investor, "amount": str(dec(p.amount, 2)), "shares": p.shares,
                       "residue_shares": str(dec(p.exact_shares - p.shares, 6)),
                       "residue_cash": str(dec(p.residue_cash, 2))} for p in r.purchases],
        "dilution": [{"holder": d["holder"], "before": str(dec(d["before"] * 100, 6)),
                      "after": str(dec(d["after"] * 100, 6)), "change_pts": str(dec(d["change"] * 100, 6)),
                      "relative": None if d["relative"] is None else str(dec(d["relative"] * 100, 6))}
                     for d in r.dilution()],
        "total_shares_after": r.after.total,
        "notes": r.notes,
    }


def table_dict(table: CapTable, stage: str) -> dict:
    return {"stage": stage, "total_shares": table.total,
            "holdings": [{**{k: v for k, v in row.items() if k not in ("ownership", "invested", "strike")},
                          "ownership_pct": str(dec(row["ownership"] * 100, 6)),
                          "invested": str(dec(row["invested"], 2)), "strike": str(dec(row["strike"], 6))}
                         for row in table_rows(table)],
            "by_class": [{"class": r["class"], "shares": r["shares"], "ownership_pct": str(dec(r["ownership"] * 100, 6))}
                         for r in class_rows(table)]}


def model_dict(model: Model) -> dict:
    return {"company": model.scenario.company,
            "stages": [table_dict(t, s) for s, t in model.stages()],
            "rounds": [round_dict(r) for r in model.rounds],
            "outstanding_convertibles": [c.name for c in model.outstanding]}


def payout_dict(p: Payout) -> dict:
    return {"exit_value": str(dec(p.exit_value, 2)), "price_per_share": str(dec(p.price_per_share, 6)),
            "decisions": p.decisions, "method": p.method, "rounds": p.rounds,
            "by_class": {k: str(dec(v, 2)) for k, v in p.by_class().items()},
            "by_holder": {k: str(dec(v, 2)) for k, v in p.by_holder().items()}}


# ---------- generic text table ----------

def text_table(headers: list[str], rows: list[list[str]], right: set[int] | None = None) -> str:
    right = right if right is not None else set(range(1, len(headers)))
    widths = [max(len(str(x)) for x in col) for col in zip(headers, *rows, strict=True)]

    def fmt(cells):
        return "  ".join(str(c).rjust(w) if i in right else str(c).ljust(w)
                         for i, (c, w) in enumerate(zip(cells, widths, strict=True))).rstrip()

    return "\n".join([fmt(headers), fmt(["-" * w for w in widths]), *[fmt(r) for r in rows]])


def md_table(headers: list[str], rows: list[list[str]], right: set[int] | None = None) -> str:
    right = right if right is not None else set(range(1, len(headers)))
    head = "| " + " | ".join(headers) + " |"
    sep = "| " + " | ".join("---:" if i in right else "---" for i in range(len(headers))) + " |"
    return "\n".join([head, sep, *["| " + " | ".join(str(c) for c in r) + " |" for r in rows]])


def csv_text(headers: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(headers)
    w.writerows(rows)
    return buf.getvalue()


def _emit(fmt: str, title: str, headers, rows, raw_rows=None) -> str:
    if fmt == "csv":
        return csv_text(headers, raw_rows if raw_rows is not None else rows)
    if fmt == "md":
        return f"### {title}\n\n{md_table(headers, rows)}\n"
    return f"{title}\n{text_table(headers, rows)}\n"


# ---------- views ----------

def render_table(model: Model, fmt: str = "text", stage: str | None = None) -> str:
    stages = dict(model.stages())
    if stage is not None and stage not in stages:
        raise KeyError(f"unknown stage {stage!r}; choose from {', '.join(stages)}")
    name = stage or list(stages)[-1]
    table = stages[name]
    if fmt == "json":
        return json.dumps(table_dict(table, name), indent=2)
    headers = ["Holder", "Class", "Shares", "Ownership"]
    rows = [[r["holder"], r["class"], num(r["shares"]), pct(r["ownership"])] for r in table_rows(table)]
    rows.append(["Total", "", num(table.total), pct(Fraction(1) if table.total else Fraction(0))])
    raw = [[r["holder"], r["class"], r["shares"], dec(r["ownership"] * 100, 6)] for r in table_rows(table)]
    out = _emit(fmt, f"{model.scenario.company}: fully diluted cap table after {name}", headers, rows, raw)
    if fmt == "csv":
        return out
    crow = [[r["class"], num(r["shares"]), pct(r["ownership"])] for r in class_rows(table)]
    out += "\n" + _emit(fmt, "By class", ["Class", "Shares", "Ownership"], crow)
    holders, names, matrix = holder_matrix(model)
    mrows = [[h, *[pct(v, 2) for v in row]] for h, row in zip(holders, matrix, strict=True)]
    out += "\n" + _emit(fmt, "Ownership by stage", ["Holder", *names], mrows)
    if model.outstanding:
        out += "\nUnconverted instruments (not in the table): " + ", ".join(c.name for c in model.outstanding) + "\n"
    return out


def render_round(model: Model, fmt: str = "text", name: str | None = None) -> str:
    if not model.rounds:
        return "No priced rounds in this scenario.\n"
    picked = [r for r in model.rounds if name is None or r.name == name]
    if not picked:
        raise KeyError(f"unknown round {name!r}; choose from {', '.join(r.name for r in model.rounds)}")
    if fmt == "json":
        return json.dumps([round_dict(r) for r in picked], indent=2)
    if fmt == "csv":
        rows = []
        for r in picked:
            for d in r.dilution():
                rows.append([r.name, d["holder"], dec(d["before"] * 100, 6), dec(d["after"] * 100, 6),
                             dec(d["change"] * 100, 6), "" if d["relative"] is None else dec(d["relative"] * 100, 6)])
        return csv_text(["round", "holder", "before_pct", "after_pct", "change_pts", "relative_dilution_pct"], rows)
    out = []
    for r in picked:
        head = [
            ["Pre-money valuation", money(r.round.pre_money)],
            ["New money", money(r.round.new_money)],
            ["Price per share", price(r.price)],
            ["Pricing shares (pre-money FD)", f"{dec(r.pricing_shares, 4):,}"],
            ["Post-money at price", money(r.post_money)],
            ["Pool mode / target", f"{r.round.pool_mode} / " + ("none" if r.round.pool_target is None
                                                                   else pct(r.round.pool_target, 2))],
            ["New pool shares", num(r.pool_new)],
            ["Unallocated pool after", pct(r.pool_after_pct)],
            ["Solve", f"{r.method}, {r.regime_iterations} pass(es)"],
        ]
        out.append(_emit(fmt, f"{r.name} ({r.round.cls})", ["Item", "Value"], head))
        if r.conversions:
            crows = [[c.name, c.kind, c.basis, money(c.amount), c.regime, price(c.price),
                      "-" if c.cap_price is None else price(c.cap_price), price(c.discount_price), num(c.shares),
                      money(c.effective_pre_money, 0), money(c.residue_cash)] for c in r.conversions]
            out.append(_emit(fmt, "Conversions", ["Instrument", "Kind", "Cap basis", "Amount", "Regime", "Price",
                                                  "Cap price", "Discount price", "Shares", "Eff. pre-money",
                                                  "Cash residue"], crows))
        prow = [[p.investor, money(p.amount), num(p.shares), money(p.residue_cash)] for p in r.purchases]
        out.append(_emit(fmt, "New money", ["Investor", "Amount", "Shares", "Cash residue"], prow))
        drow = [[d["holder"], pct(d["before"], 4), pct(d["after"], 4), pct(d["change"], 4),
                 "-" if d["relative"] is None else pct(d["relative"], 2)] for d in r.dilution()]
        out.append(_emit(fmt, "Dilution", ["Holder", "Before", "After", "Change (pts)", "Relative"], drow))
        for n in r.notes:
            out.append(f"Note: {n}\n")
    return "\n".join(out)


def render_waterfall(payouts: list[Payout], fmt: str = "text", breaks: list[Fraction] | None = None,
                     by: str = "class") -> str:
    if fmt == "json":
        return json.dumps({"payouts": [payout_dict(p) for p in payouts],
                           "breakpoints": [str(dec(b, 2)) for b in breaks or []]}, indent=2)
    keys = list(dict.fromkeys(k for p in payouts for k in (p.by_class() if by == "class" else p.by_holder())))
    headers = ["Exit", *keys, "Total"]
    rows, raw = [], []
    for p in payouts:
        vals = p.by_class() if by == "class" else p.by_holder()
        rows.append([money(p.exit_value, 0), *[money(vals.get(k, Fraction(0)), 0) for k in keys], money(p.total, 0)])
        raw.append([dec(p.exit_value, 2), *[dec(vals.get(k, Fraction(0)), 2) for k in keys], dec(p.total, 2)])
    out = _emit(fmt, f"Exit waterfall by {by}", headers, rows, raw)
    if fmt == "csv":
        return out
    drows = [[money(p.exit_value, 0), ", ".join(f"{k}: {v}" for k, v in p.decisions.items()) or "-"] for p in payouts]
    out += "\n" + _emit(fmt, "Preferred decisions", ["Exit", "Decision per class"], drows, None)
    if breaks is not None:
        out += "\nBreakpoints (exit values where a payout line changes slope): " + (
            ", ".join(money(b, 0) for b in breaks) or "none") + "\n"
    return out


def render_compare(models: list[tuple[str, Model]], payouts: dict[str, list[Payout]], fmt: str = "text") -> str:
    if fmt == "json":
        return json.dumps({label: {"final": table_dict(m.final, "final"),
                                   "rounds": [round_dict(r) for r in m.rounds],
                                   "payouts": [payout_dict(p) for p in payouts.get(label, [])]}
                           for label, m in models}, indent=2)
    holders = list(dict.fromkeys(h for _, m in models for h in m.final.by_holder()))
    labels = [label for label, _ in models]
    rows = [[h, *[pct(m.final.ownership().get(h, Fraction(0)), 4) for _, m in models]] for h in holders]
    raw = [[h, *[dec(m.final.ownership().get(h, Fraction(0)) * 100, 6) for _, m in models]] for h in holders]
    out = _emit(fmt, "Final ownership by scenario", ["Holder", *labels], rows, raw)
    if fmt == "csv":
        return out
    prow = []
    for i, (label, m) in enumerate(models):
        for r in m.rounds:
            prow.append([label, r.name, price(r.price), num(r.pool_new), pct(r.pool_after_pct, 2)])
        if i == 0 and not m.rounds:
            prow.append([label, "-", "-", "-", "-"])
    out += "\n" + _emit(fmt, "Round prices", ["Scenario", "Round", "Price", "New pool", "Pool after"], prow)
    exits = list(dict.fromkeys(p.exit_value for ps in payouts.values() for p in ps))
    if exits:
        wrows = []
        for h in holders:
            for e in exits:
                cells = [h, money(e, 0)]
                for label, _ in models:
                    p = next((p for p in payouts.get(label, []) if p.exit_value == e), None)
                    cells.append("-" if p is None else money(p.by_holder().get(h, Fraction(0)), 0))
                wrows.append(cells)
        out += "\n" + _emit(fmt, "Payout by holder", ["Holder", "Exit", *labels], wrows)
    return out
