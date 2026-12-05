"""Property checks over the examples and over seeded random scenarios."""

import random
from fractions import Fraction as F

import pytest
from conftest import EXAMPLES

from cap_table import run, scenario_from_dict, waterfall
from cap_table.cli import demo_scenario
from cap_table.waterfall import exit_grid

M = 1_000_000
ALL = sorted(p.name for p in EXAMPLES.iterdir())


def random_scenario(seed: int) -> dict:
    rng = random.Random(seed)
    holders = [{"name": f"Founder {i}", "shares": rng.randrange(1, 6) * M} for i in range(rng.randrange(1, 4))]
    safes = []
    for i in range(rng.randrange(0, 4)):
        typ = rng.choice(["post-money", "pre-money", "uncapped", "mfn"])
        s = {"investor": f"Angel {i}", "amount": rng.randrange(1, 10) * 100_000, "type": typ}
        if typ in ("post-money", "pre-money"):
            s["cap"] = rng.randrange(6, 30) * M
        if typ != "mfn":
            s["discount"] = rng.choice([0, 0.1, 0.15, 0.2, 0.25])
        safes.append(s)
    notes = [{"investor": "Bridge", "principal": rng.randrange(1, 8) * 100_000, "rate": 0.06,
              "interest": rng.choice(["simple", "compound"]), "accrual_days": rng.randrange(30, 900),
              "cap": rng.randrange(6, 30) * M, "discount": 0.2, "cap_basis": rng.choice(["pre-money", "post-money"])}
             ] if rng.random() < 0.5 else []
    rounds = []
    pre = rng.randrange(8, 25) * M
    for r in range(rng.randrange(1, 4)):
        rounds.append({
            "name": f"R{r}", "pre_money": pre,
            "investors": [{"name": f"Fund {r}", "amount": rng.randrange(2, 12) * M}],
            "pool_target": rng.choice([None, 0.08, 0.1, 0.15, 0.2]),
            "pool_mode": rng.choice(["pre-money", "post-money"]),
            "preference": {"multiple": rng.choice([1, 1, 1.5, 2]), "participating": (part := rng.random() < 0.4),
                           "participation_cap": rng.choice([None, 3]) if part else None,
                           "seniority": rng.choice([1, r + 1])},
        })
        pre = pre * rng.randrange(2, 4)
    for r in rounds:
        if r["pool_target"] is None:
            del r["pool_target"]
        if r["preference"]["participation_cap"] is None:
            del r["preference"]["participation_cap"]
    return {"holders": holders, "pool": {"unallocated": rng.randrange(0, 2) * M,
                                         "granted": [{"holder": "Staff", "shares": 500_000, "strike": 0.25}]},
            "safes": safes, "notes": notes, "rounds": rounds}


SEEDS = list(range(12))


@pytest.mark.parametrize("seed", SEEDS)
def test_ownership_sums_to_one_every_stage(seed):
    m = run(scenario_from_dict(random_scenario(seed)))
    for _, t in m.stages():
        assert sum(t.ownership().values()) == 1
        assert sum(t.by_class().values()) == t.total


@pytest.mark.parametrize("seed", SEEDS)
def test_rounding_residue_is_less_than_one_share(seed):
    m = run(scenario_from_dict(random_scenario(seed)))
    for r in m.rounds:
        for c in r.conversions:
            assert 0 <= c.residue_shares < 1
            assert 0 <= c.residue_cash < c.price
            assert c.price <= c.discount_price
            if c.cap_price is not None:
                assert c.price <= c.cap_price
        for p in r.purchases:
            assert 0 <= p.residue_cash < p.price
        if r.round.pool_target is not None and r.pool_new:
            # the target is met before rounding; rounding moves it by less than a share's worth
            exact = r.pool_after_pct - r.round.pool_target
            assert abs(exact) < F(len(r.conversions) + len(r.purchases) + 2, r.after.total)


@pytest.mark.parametrize("seed", SEEDS)
def test_waterfall_sums_to_exit(seed):
    m = run(scenario_from_dict(random_scenario(seed)))
    for E in exit_grid(500 * M, 10):
        p = waterfall(m.final, m.terms(), E)
        assert p.total == E
        assert all(a >= 0 for _, _, a in p.by_holding)


@pytest.mark.parametrize("seed", SEEDS)
def test_class_payouts_monotonic(seed):
    m = run(scenario_from_dict(random_scenario(seed)))
    prev = None
    for E in exit_grid(400 * M, 40):
        cur = waterfall(m.final, m.terms(), E).by_class()
        if prev:
            for k, v in cur.items():
                assert v >= prev.get(k, 0), (k, E)
        prev = cur


@pytest.mark.parametrize("name", [n for n in ALL])
def test_examples_sum_and_monotonic(example, name):
    m = example(name)
    prev = None
    for E in exit_grid(80 * M, 32):
        p = waterfall(m.final, m.terms(), E)
        assert p.total == E
        cur = p.by_class()
        if prev:
            assert all(v >= prev.get(k, 0) for k, v in cur.items())
        prev = cur


def test_demo_monotonic_by_holder_outside_mixed_classes():
    # Holders are monotonic unless they share a class with holders who paid a different price per share.
    m = run(demo_scenario())
    mixed = {"Series A Preferred"}  # SAFE and note holders sit in Series A at lower conversion prices
    holders = {h.holder for h in m.final.holdings if h.cls not in mixed}
    prev = None
    for E in exit_grid(300 * M, 60):
        cur = waterfall(m.final, m.terms(), E).by_holder()
        if prev:
            assert all(cur[k] >= prev[k] for k in holders if k in cur)
        prev = cur


def test_mixed_class_conversion_moves_value_inside_the_class():
    # Documented limit: when Series A converts as one class, new-money holders (pref = $ paid at the round
    # price) can get less than just below the breakpoint while SAFE holders (cheaper shares) get more.
    m = run(demo_scenario())
    lo = waterfall(m.final, m.terms(), 40 * M)
    hi = waterfall(m.final, m.terms(), 45 * M)
    assert lo.decisions["Series A Preferred"] == "preference"
    assert hi.decisions["Series A Preferred"] == "convert"
    assert hi.by_holder()["Northvane Capital"] < lo.by_holder()["Northvane Capital"]
    assert hi.by_holder()["Hollowbrook Angels"] > lo.by_holder()["Hollowbrook Angels"]
    assert hi.by_class()["Series A Preferred"] >= lo.by_class()["Series A Preferred"]


def test_gross_also_sums_to_exit():
    m = run(demo_scenario())
    for E in (M, 50 * M, 200 * M):
        assert waterfall(m.final, m.terms(), E, net_of_strike=False).total == E


@pytest.mark.parametrize("seed", SEEDS[:6])
def test_prices_rise_with_pre_money(seed):
    d = random_scenario(seed)
    low = run(scenario_from_dict(d)).rounds[0].price
    d["rounds"][0]["pre_money"] *= 2
    high = run(scenario_from_dict(d)).rounds[0].price
    assert high > low
