import datetime as dt
from fractions import Fraction as F
from math import floor

import pytest

from cap_table import InputError, accrued_interest, run, scenario_from_dict
from cap_table.engine import CapTable, resolve_mfn
from cap_table.model import Convertible, Holding

M = 1_000_000


def base(**round_kw):
    rnd = {"name": "A", "pre_money": 20 * M, "investors": [{"name": "Lead", "amount": 5 * M}]}
    rnd.update(round_kw)
    return {"holders": [{"name": "Founder", "shares": 9 * M}], "pool": {"unallocated": M}, "rounds": [rnd]}


def solve(d):
    return run(scenario_from_dict(d))


def test_round_without_convertibles():
    r = solve(base()).rounds[0]
    assert r.price == 2
    assert r.purchases[0].shares == 2_500_000
    assert r.conversions == []


def test_two_post_money_safes_share_the_capitalization():
    # f1 = 1M/10M, f2 = 0.5M/10M; T = 10M / (1 - 0.15)
    d = base()
    d["safes"] = [{"investor": "S1", "amount": M, "cap": 10 * M}, {"investor": "S2", "amount": 500_000, "cap": 10 * M}]
    r = solve(d).rounds[0]
    T = F(10 * M) / (1 - F(15, 100))
    assert [c.price for c in r.conversions] == [10 * M / T, 10 * M / T]
    assert [c.shares for c in r.conversions] == [floor(T / 10), floor(T / 20)]
    assert r.pricing_shares == T


def test_pre_money_safe_ignores_other_converters():
    # Pre-money SAFE: price = cap / (C + N) = 9M / 10M = 0.90; 1M / 0.9 = 1,111,111.1 shares.
    d = base()
    d["safes"] = [{"investor": "P", "amount": M, "cap": 9 * M, "type": "pre-money"}]
    r = solve(d).rounds[0]
    c = r.conversions[0]
    assert c.price == F(9, 10)
    assert c.shares == 1_111_111
    assert r.pricing_shares == 10 * M + F(M) / F(9, 10)
    assert r.price == F(20 * M) / r.pricing_shares


def test_pre_money_safe_counts_pool_increase():
    # With a pre-money pool top-up the pre-money SAFE price is cap / (C + N).
    d = base(pool_target=0.15)
    d["safes"] = [{"investor": "P", "amount": M, "cap": 9 * M, "type": "pre-money"}]
    r = solve(d).rounds[0]
    c = r.conversions[0]
    assert c.price == F(9 * M) / (10 * M + r.pool_new_exact)


def test_uncapped_safe_with_discount():
    d = base()
    d["safes"] = [{"investor": "U", "amount": M, "type": "uncapped", "discount": 0.2}]
    r = solve(d).rounds[0]
    Fs = F(10 * M) / (1 - F(M) / (F(4, 5) * 20 * M))
    assert r.pricing_shares == Fs
    assert r.conversions[0].price == F(4, 5) * F(20 * M) / Fs
    assert r.conversions[0].regime == "discount"


def test_uncapped_no_discount_converts_at_round_price():
    d = base()
    d["safes"] = [{"investor": "U", "amount": M, "type": "uncapped"}]
    r = solve(d).rounds[0]
    c = r.conversions[0]
    assert c.regime == "round"
    assert c.price == r.price


def test_cap_above_round_value_falls_back_to_round_price():
    d = base()
    d["safes"] = [{"investor": "S", "amount": M, "cap": 100 * M}]
    r = solve(d).rounds[0]
    assert r.conversions[0].regime == "round"
    assert r.conversions[0].price == r.price


def test_mfn_takes_lowest_cap_and_best_discount():
    d = base()
    d["safes"] = [
        {"investor": "MFN", "amount": 250_000, "type": "mfn"},
        {"investor": "B", "amount": M, "cap": 12 * M, "discount": 0.2},
        {"investor": "C", "amount": M, "cap": 8 * M, "discount": 0.1},
    ]
    r = solve(d).rounds[0]
    mfn, _, c = r.conversions
    assert mfn.mfn
    assert mfn.price == c.price


def test_mfn_alone_stays_uncapped():
    convs = resolve_mfn([Convertible("x", "x", "safe", F(1), "none", mfn=True)])
    assert convs[0].cap is None and convs[0].basis == "none"


def test_mfn_does_not_look_backwards():
    early = Convertible("a", "a", "safe", F(1), "post-money", cap=F(5 * M))
    mfn = Convertible("m", "m", "safe", F(1), "none", mfn=True)
    assert resolve_mfn([early, mfn])[1].cap is None


def test_conversion_regime_flips_to_discount_when_cap_is_high():
    # Cap price = 30M / T is above 0.8 x round price here, so the discount must win.
    d = base()
    d["safes"] = [{"investor": "S", "amount": M, "cap": 30 * M, "discount": 0.2}]
    c = solve(d).rounds[0].conversions[0]
    assert c.regime == "discount"
    assert c.price == c.discount_price < c.cap_price


def test_better_of_cap_and_discount_is_lower_price():
    for cap in (5, 10, 15, 20, 25, 30, 40):
        d = base()
        d["safes"] = [{"investor": "S", "amount": M, "cap": cap * M, "discount": 0.2}]
        c = solve(d).rounds[0].conversions[0]
        assert c.price == min(c.cap_price, c.discount_price)


def test_simple_interest_days():
    c = Convertible("n", "n", "note", F(100_000), "none", rate=F(1, 10), issue_date=dt.date(2025, 1, 1))
    assert accrued_interest(c, dt.date(2025, 7, 2)) == F(100_000) * F(1, 10) * F(182, 365)


def test_compound_interest_whole_years():
    c = Convertible("n", "n", "note", F(500_000), "none", rate=F(8, 100), interest="compound", accrual_days=730)
    assert accrued_interest(c) == F(83_200)


def test_compound_interest_with_stub():
    # 1.5 years annual: 500k x 1.08 x (1 + 0.08 x 0.5) - 500k = 61,600
    c = Convertible("n", "n", "note", F(500_000), "none", rate=F(8, 100), interest="compound",
                    accrual_days=365 + 365 // 2)
    years = F(365 + 182, 365)
    assert accrued_interest(c) == F(500_000) * F(108, 100) * (1 + F(8, 100) * (years - 1)) - 500_000


def test_compound_monthly():
    c = Convertible("n", "n", "note", F(500_000), "none", rate=F(12, 100), interest="compound",
                    periods_per_year=12, accrual_days=365)
    assert accrued_interest(c) == F(500_000) * (F(101, 100) ** 12 - 1)


def test_interest_needs_a_period():
    c = Convertible("n", "n", "note", F(1), "none", rate=F(1, 10))
    with pytest.raises(InputError):
        accrued_interest(c)


def test_interest_date_order():
    c = Convertible("n", "n", "note", F(1), "none", rate=F(1, 10), issue_date=dt.date(2026, 1, 1))
    with pytest.raises(InputError):
        accrued_interest(c, dt.date(2025, 1, 1))


def test_safe_has_no_interest():
    c = Convertible("s", "s", "safe", F(1), "none", rate=F(1, 10))
    assert accrued_interest(c) == 0


def test_note_accrues_to_round_date():
    d = base(date="2026-01-01")
    d["notes"] = [{"investor": "N", "principal": 100_000, "rate": 0.1, "issue_date": "2025-01-01"}]
    c = solve(d).rounds[0].conversions[0]
    assert c.interest == 10_000


def test_existing_pool_above_target_means_no_topup():
    r = solve(base(pool_target=0.01)).rounds[0]
    assert r.pool_new == 0
    assert r.notes


def test_post_money_safes_over_100_percent_rejected():
    d = base()
    d["safes"] = [{"investor": "S", "amount": 10 * M, "cap": 10 * M}]
    with pytest.raises(InputError):
        solve(d)


def test_converts_at_later_round():
    d = base()
    d["rounds"].append({"name": "B", "pre_money": 50 * M, "investors": [{"name": "L2", "amount": 10 * M}]})
    d["safes"] = [{"investor": "S", "amount": M, "cap": 10 * M, "converts_at": "B"}]
    m = solve(d)
    assert m.rounds[0].conversions == []
    assert len(m.rounds[1].conversions) == 1


def test_unconverted_instruments_reported():
    d = {"holders": [{"name": "F", "shares": 100}], "safes": [{"investor": "S", "amount": 10, "cap": 1000}]}
    m = solve(d)
    assert [c.investor for c in m.outstanding] == ["S"]
    assert m.final.total == 100


def test_second_round_dilution_relative_is_uniform_for_existing_holders():
    d = base()
    d["rounds"].append({"name": "B", "pre_money": 50 * M, "investors": [{"name": "L2", "amount": 10 * M}]})
    r = solve(d).rounds[1]
    rel = {x["holder"]: x["relative"] for x in r.dilution() if x["relative"] is not None}
    vals = set(rel.values())
    assert len(vals) == 1  # no pool top-up, so everyone is diluted by the same factor
    assert next(iter(vals)) == F(r.purchases[0].shares, r.after.total)


def test_investor_in_two_rounds_merges_holdings_per_class():
    d = base()
    d["rounds"].append({"name": "B", "pre_money": 50 * M, "investors": [{"name": "Lead", "amount": 10 * M}]})
    m = solve(d)
    lead = [h for h in m.final.holdings if h.holder == "Lead"]
    assert {h.cls for h in lead} == {"A Preferred", "B Preferred"}


def test_captable_add_merges_same_holding():
    t = CapTable([Holding("a", "Common", 5)]).add([Holding("a", "Common", 7)])
    assert t.by_holder() == {"a": 12}


def test_post_money_at_price_close_to_pre_plus_new():
    m = solve(base(pool_target=0.1))
    r = m.rounds[0]
    assert abs(r.post_money - 25 * M) < r.price  # within one share of rounding


def test_purchase_residue_below_one_share():
    d = base(pre_money=17 * M)
    r = solve(d).rounds[0]
    p = r.purchases[0]
    assert 0 <= p.residue_cash < p.price
