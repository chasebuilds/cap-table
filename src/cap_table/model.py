"""Input model: holders, option pool, SAFEs, notes and priced rounds, loaded from TOML or JSON.

All money and share math uses fractions.Fraction so results are exact until shares are rounded down
at issuance. Floats in input files are converted through their decimal string, so 0.2 means 1/5.
"""

from __future__ import annotations

import datetime as dt
import json
import tomllib
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

COMMON = "Common"
OPTIONS = "Options"
POOL = "Option pool"
POOL_HOLDER = "Unallocated pool"

KIND_COMMON = "common"
KIND_OPTION = "option"
KIND_POOL = "pool"
KIND_PREFERRED = "preferred"


class InputError(ValueError):
    """Raised for inputs the model cannot represent."""


def frac(value, what: str = "value") -> Fraction:
    """Exact Fraction from int, float, Decimal or numeric string (underscores, commas and % allowed)."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool) or value is None:
        raise InputError(f"{what}: expected a number, got {value!r}")
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        return Fraction(repr(value))
    text = str(value).strip().replace("_", "").replace(",", "").replace("$", "")
    pct = text.endswith("%")
    if pct:
        text = text[:-1]
    try:
        out = Fraction(text)
    except (ValueError, ZeroDivisionError) as exc:
        raise InputError(f"{what}: cannot parse {value!r}") from exc
    return out / 100 if pct else out


def whole(value, what: str) -> int:
    f = frac(value, what)
    if f.denominator != 1 or f < 0:
        raise InputError(f"{what}: share counts must be whole and non-negative, got {value!r}")
    return int(f)


def rate(value, what: str) -> Fraction:
    f = frac(value, what)
    if f < 0 or f >= 1:
        raise InputError(f"{what}: expected a fraction in [0, 1), got {value!r}")
    return f


def date(value, what: str) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError as exc:
        raise InputError(f"{what}: expected YYYY-MM-DD, got {value!r}") from exc


@dataclass(frozen=True)
class Holding:
    holder: str
    cls: str
    shares: int
    kind: str = KIND_COMMON
    invested: Fraction = Fraction(0)
    strike: Fraction = Fraction(0)


@dataclass(frozen=True)
class Terms:
    """Liquidation terms of a preferred class."""

    multiple: Fraction = Fraction(1)
    participating: bool = False
    cap: Fraction | None = None  # total return cap as a multiple of invested (participating only)
    seniority: int = 1  # higher is paid first; equal numbers are pari passu


@dataclass(frozen=True)
class Convertible:
    """A SAFE or convertible note. basis says how the cap price is measured."""

    name: str
    investor: str
    kind: str  # "safe" or "note"
    principal: Fraction
    basis: str  # "post-money", "pre-money" or "none" (uncapped)
    cap: Fraction | None = None
    discount: Fraction = Fraction(0)
    mfn: bool = False
    rate: Fraction = Fraction(0)
    interest: str = "simple"  # or "compound"
    periods_per_year: int = 1
    issue_date: dt.date | None = None
    accrual_days: int | None = None
    converts_at: str | None = None


@dataclass(frozen=True)
class Investor:
    name: str
    amount: Fraction


@dataclass(frozen=True)
class Round:
    name: str
    cls: str
    pre_money: Fraction
    investors: tuple[Investor, ...]
    pool_target: Fraction | None = None  # unallocated pool as a fraction of post-round fully diluted
    pool_mode: str = "pre-money"
    date: dt.date | None = None
    terms: Terms = field(default_factory=Terms)

    @property
    def new_money(self) -> Fraction:
        return sum((i.amount for i in self.investors), Fraction(0))


@dataclass(frozen=True)
class Scenario:
    company: str
    holdings: tuple[Holding, ...]
    convertibles: tuple[Convertible, ...]
    rounds: tuple[Round, ...]
    terms: dict[str, Terms] = field(default_factory=dict)  # preferred classes that exist before round 1


def _terms(raw: dict | None, where: str) -> Terms:
    raw = raw or {}
    multiple = frac(raw.get("multiple", 1), f"{where}.multiple")
    cap = raw.get("participation_cap")
    cap_f = None if cap is None else frac(cap, f"{where}.participation_cap")
    participating = bool(raw.get("participating", False))
    if multiple < 0:
        raise InputError(f"{where}.multiple must be >= 0")
    if cap_f is not None:
        if not participating:
            raise InputError(f"{where}: participation_cap only applies to participating preferred")
        if cap_f < multiple:
            raise InputError(f"{where}: participation_cap must be >= multiple")
    return Terms(multiple, participating, cap_f, int(raw.get("seniority", 1)))


def _convertible(raw: dict, kind: str, idx: int) -> Convertible:
    where = f"{kind}s[{idx}]"
    investor = str(raw.get("investor") or raw.get("name") or f"{kind} {idx + 1}")
    name = str(raw.get("name") or f"{investor} {kind.upper() if kind == 'safe' else 'note'}")
    principal = frac(raw.get("amount", raw.get("principal")), f"{where}.amount")
    if principal <= 0:
        raise InputError(f"{where}: amount must be positive")
    cap = raw.get("cap")
    cap_f = None if cap is None else frac(cap, f"{where}.cap")
    if cap_f is not None and cap_f <= 0:
        raise InputError(f"{where}.cap must be positive")
    discount = rate(raw.get("discount", 0), f"{where}.discount")
    if kind == "safe":
        typ = str(raw.get("type", "post-money" if cap_f is not None else "uncapped")).lower()
        if typ not in {"post-money", "pre-money", "uncapped", "mfn"}:
            raise InputError(f"{where}.type must be post-money, pre-money, uncapped or mfn")
        if typ in {"post-money", "pre-money"} and cap_f is None:
            raise InputError(f"{where}: a {typ} SAFE needs a cap (use type = 'uncapped' otherwise)")
        if typ in {"uncapped", "mfn"} and cap_f is not None:
            raise InputError(f"{where}: an {typ} SAFE cannot have a cap")
        basis = typ if typ in {"post-money", "pre-money"} else "none"
        return Convertible(name, investor, "safe", principal, basis, cap_f, discount, mfn=typ == "mfn",
                           converts_at=raw.get("converts_at"), issue_date=date(raw.get("date"), f"{where}.date"))
    interest = str(raw.get("interest", "simple")).lower()
    if interest not in {"simple", "compound"}:
        raise InputError(f"{where}.interest must be simple or compound")
    basis = str(raw.get("cap_basis", "pre-money")).lower() if cap_f is not None else "none"
    if basis not in {"pre-money", "post-money", "none"}:
        raise InputError(f"{where}.cap_basis must be pre-money or post-money")
    days = raw.get("accrual_days")
    return Convertible(
        name, investor, "note", principal, basis, cap_f, discount,
        rate=frac(raw.get("rate", 0), f"{where}.rate"), interest=interest,
        periods_per_year=int(raw.get("periods_per_year", 1)),
        issue_date=date(raw.get("issue_date", raw.get("date")), f"{where}.issue_date"),
        accrual_days=None if days is None else whole(days, f"{where}.accrual_days"),
        converts_at=raw.get("converts_at"),
    )


def scenario_from_dict(data: dict) -> Scenario:
    company = str((data.get("company") or {}).get("name", "Example Co"))
    holdings: list[Holding] = []
    terms: dict[str, Terms] = {}
    for i, h in enumerate(data.get("holders", [])):
        cls = str(h.get("class", COMMON))
        invested = frac(h.get("invested", 0), f"holders[{i}].invested")
        kind = KIND_COMMON if cls == COMMON else KIND_PREFERRED
        if kind == KIND_PREFERRED and cls not in terms:
            terms[cls] = _terms((data.get("classes") or {}).get(cls), f"classes.{cls}")
        holdings.append(Holding(str(h["name"]), cls, whole(h["shares"], f"holders[{i}].shares"), kind, invested))
    pool = data.get("pool") or {}
    for i, g in enumerate(pool.get("granted", [])):
        holdings.append(Holding(str(g.get("holder", f"Option grant {i + 1}")), OPTIONS,
                                whole(g["shares"], f"pool.granted[{i}].shares"), KIND_OPTION,
                                strike=frac(g.get("strike", 0), f"pool.granted[{i}].strike")))
    unallocated = whole(pool.get("unallocated", 0), "pool.unallocated")
    if unallocated:
        holdings.append(Holding(POOL_HOLDER, POOL, unallocated, KIND_POOL))
    convertibles = [_convertible(s, "safe", i) for i, s in enumerate(data.get("safes", []))]
    convertibles += [_convertible(n, "note", i) for i, n in enumerate(data.get("notes", []))]
    rounds = []
    for i, r in enumerate(data.get("rounds", [])):
        where = f"rounds[{i}]"
        investors = tuple(Investor(str(v["name"]), frac(v["amount"], f"{where}.investors.amount"))
                          for v in r.get("investors", []))
        if not investors:
            raise InputError(f"{where}: a priced round needs at least one investor")
        pre = frac(r["pre_money"], f"{where}.pre_money")
        if pre <= 0:
            raise InputError(f"{where}.pre_money must be positive")
        target = r.get("pool_target")
        mode = str(r.get("pool_mode", "pre-money")).lower()
        if mode not in {"pre-money", "post-money"}:
            raise InputError(f"{where}.pool_mode must be pre-money or post-money")
        name = str(r.get("name", f"Round {i + 1}"))
        rounds.append(Round(name, str(r.get("class", f"{name} Preferred")), pre, investors,
                            None if target is None else rate(target, f"{where}.pool_target"), mode,
                            date(r.get("date"), f"{where}.date"), _terms(r.get("preference"), f"{where}.preference")))
    names = [r.name for r in rounds]
    for c in convertibles:
        if c.converts_at is not None and c.converts_at not in names:
            raise InputError(f"{c.name}: converts_at {c.converts_at!r} is not a round name")
    if not holdings:
        raise InputError("at least one holder is required")
    return Scenario(company, tuple(holdings), tuple(convertibles), tuple(rounds), terms)


def load(path: str | Path) -> Scenario:
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        data = json.loads(text)
    else:
        data = tomllib.loads(text)
    return scenario_from_dict(data)
