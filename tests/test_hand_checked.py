"""Hand-checked worked examples. Expected numbers come from separate arithmetic written out here,
not from the engine: each formula below is the textbook relation for that case, solved by hand."""

from fractions import Fraction as F
from math import floor

import pytest

from cap_table import waterfall

M = 1_000_000


# ---- Example 1: post-money SAFE $1M at a $10M cap, then $5M at $20M pre ----
# Capitalization before the round C = 8M founders + 1M pool = 9M.
# Post-money SAFE owns amount/cap = 10% of the capitalization that includes itself:
#   T = 9M / (1 - 0.10) = 10M, SAFE shares = 1M, cap price = 10M / 10M = $1.00.
# Round price = 20M / 10M = $2.00, new shares = 5M / 2 = 2.5M, post total 12.5M.

def test_ex1_safe_shares_and_price(example):
    r = example("post_money_safe.toml").rounds[0]
    c = r.conversions[0]
    assert c.shares == 1_000_000
    assert c.price == F(1)
    assert c.regime == "cap"
    assert r.price == F(2)


def test_ex1_ownership(example):
    m = example("post_money_safe.toml")
    own = m.final.ownership()
    assert m.final.total == 12_500_000
    assert own["Iris Calloway"] == F(64, 100)
    assert own["Fernwood Angels"] == F(8, 100)
    assert own["Unallocated pool"] == F(8, 100)
    assert own["Saltmarsh Capital"] == F(20, 100)


def test_ex1_safe_owns_ten_percent_of_pre_round_capitalization(example):
    r = example("post_money_safe.toml").rounds[0]
    shares = r.after.by_holder()
    pre_round_cap = shares["Iris Calloway"] + shares["Unallocated pool"] + shares["Fernwood Angels"]
    assert F(shares["Fernwood Angels"], pre_round_cap) == F(1, 10)


def test_ex1_effective_valuations(example):
    c = example("post_money_safe.toml").rounds[0].conversions[0]
    assert c.effective_post_money == 10 * M  # price 1.00 x T 10M
    assert c.effective_pre_money == 10 * M  # price 1.00 x pricing shares 10M


def test_ex1_no_rounding_residue(example):
    r = example("post_money_safe.toml").rounds[0]
    assert r.conversions[0].residue_cash == 0
    assert r.purchases[0].residue_cash == 0


# ---- Example 2: note $500k, 8% simple, 365 days, 20% discount, $20M pre-money cap ----
# Interest = 500,000 x 0.08 x 365/365 = 40,000, so A = 540,000.
# Cap price = 20M / 10M = $2.00. Try the discount: x = A / (0.8 V / F) with F = C + x:
#   F = C / (1 - A / (0.8 V)) = 10M / (1 - 540k / 12M) = 10M / 0.955.
# Round price p = 15M / F = 1.4325; discount price 0.8p = 1.146 < 2.00, so the discount wins.

def ex2_expected():
    A, V, C, d = F(540_000), F(15 * M), F(10 * M), F(1, 5)
    Fs = C / (1 - A / ((1 - d) * V))
    p = V / Fs
    return A, Fs, p, (1 - d) * p


def test_ex2_interest(example):
    c = example("note_discount.toml").rounds[0].conversions[0]
    assert c.interest == 40_000
    assert c.amount == 540_000


def test_ex2_price_and_regime(example):
    r = example("note_discount.toml").rounds[0]
    _, Fs, p, dp = ex2_expected()
    assert p == F(14325, 10000)
    assert r.price == p
    assert r.pricing_shares == Fs
    c = r.conversions[0]
    assert c.regime == "discount"
    assert c.price == dp == F(1146, 1000)
    assert c.cap_price == F(2)


def test_ex2_shares_rounded_down(example):
    r = example("note_discount.toml").rounds[0]
    A, _, p, dp = ex2_expected()
    c = r.conversions[0]
    assert c.shares == floor(A / dp) == 471_204
    assert r.purchases[0].shares == floor(F(3 * M) / p) == 2_094_240
    assert 0 <= c.residue_cash < dp
    assert c.residue_cash == A - 471_204 * dp


def test_ex2_cap_wins_when_cap_is_low(example):
    from dataclasses import replace

    from conftest import EXAMPLES

    from cap_table import load, run

    s = load(EXAMPLES / "note_discount.toml")
    note = replace(s.convertibles[0], cap=F(8 * M))
    r = run(replace(s, convertibles=(note,))).rounds[0]
    c = r.conversions[0]
    # cap price = 8M / 10M = 0.80; 540,000 / 0.80 = 675,000 shares; F = 10.675M
    assert c.regime == "cap"
    assert c.price == F(4, 5)
    assert c.shares == 675_000
    assert r.price == F(15 * M, 10_675_000)


# ---- Example 3: pool shuffle, 20% target, $4M at $16M pre, C = 9M founders + 1M pool ----
# Pre-money pool: F = 10M + N, post = F x 20/16, pool after = 1M + N = 0.2 x post.
#   1M + N = 0.25 (10M + N)  ->  N = 2M, F = 12M, p = 16/12, new shares 3M, post 15M.
# Post-money pool: p = 16M / 10M = 1.6, new shares 2.5M, post = (12.5M - 1M) / 0.8 = 14.375M,
#   N = 0.2 x 14.375M - 1M = 1.875M.

def test_ex3_pre_money_pool(example):
    r = example("pool_shuffle.toml").rounds[0]
    assert r.pool_new == 2_000_000
    assert r.price == F(4, 3)
    assert r.purchases[0].shares == 3_000_000
    assert r.after.total == 15_000_000
    assert r.after.ownership()["Noor Halvorsen"] == F(60, 100)
    assert r.pool_after_pct == F(20, 100)


def test_ex3_post_money_pool(example):
    r = example("pool_shuffle_post.toml").rounds[0]
    assert r.price == F(8, 5)
    assert r.purchases[0].shares == 2_500_000
    assert r.pool_new == 1_875_000
    assert r.after.total == 14_375_000
    assert r.pool_after_pct == F(20, 100)
    assert r.after.ownership()["Kestrel Ventures"] == F(2_500_000, 14_375_000)


def test_ex3_shuffle_costs_founders_more(example):
    pre = example("pool_shuffle.toml").final.ownership()["Noor Halvorsen"]
    post = example("pool_shuffle_post.toml").final.ownership()["Noor Halvorsen"]
    assert pre == F(9, 15)
    assert post == F(9_000_000, 14_375_000)
    assert pre < post


# ---- Example 4: common 7M shares, Series A 3M shares for $6M (30% as converted) ----
# Non-participating: A = max(min(E, 6M), 0.3E); converts above 20M.
# Participating: A = min(E, 6M) + 0.3 x max(E - 6M, 0).
# Participating 3x cap: A = min(that, 18M), unless 0.3E > 18M (above 60M) where it converts.

def nonpart(E):
    return max(min(E, 6 * M), F(3, 10) * E)


def part(E):
    return min(E, 6 * M) + F(3, 10) * max(E - 6 * M, 0)


def capped(E):
    return max(min(part(E), 18 * M), F(3, 10) * E)


EXITS = [0, 3 * M, 6 * M, 10 * M, 20 * M, 25 * M, 46 * M, 50 * M, 60 * M, 100 * M]


@pytest.mark.parametrize("E", EXITS)
@pytest.mark.parametrize("name,fn", [("waterfall_nonpart.toml", nonpart), ("waterfall_participating.toml", part),
                                     ("waterfall_participating_capped.toml", capped)])
def test_ex4_series_a_payout(example, name, fn, E):
    m = example(name)
    p = waterfall(m.final, m.terms(), E)
    assert p.by_class()["Series A Preferred"] == fn(F(E))
    assert p.by_class()["Common"] == E - fn(F(E))


def test_ex4_spot_values(example):
    m = example("waterfall_nonpart.toml")
    assert waterfall(m.final, m.terms(), 10 * M).by_class()["Series A Preferred"] == 6 * M
    assert waterfall(m.final, m.terms(), 50 * M).by_class()["Series A Preferred"] == 15 * M
    m = example("waterfall_participating.toml")
    assert waterfall(m.final, m.terms(), 10 * M).by_class()["Series A Preferred"] == F(7_200_000)
    assert waterfall(m.final, m.terms(), 50 * M).by_class()["Series A Preferred"] == F(19_200_000)
    m = example("waterfall_participating_capped.toml")
    assert waterfall(m.final, m.terms(), 50 * M).by_class()["Series A Preferred"] == 18 * M
    assert waterfall(m.final, m.terms(), 100 * M).by_class()["Series A Preferred"] == 30 * M


# ---- Example 5: Seed 1M sh / $1M, Series A 2M sh / $4M, common 7M; both 1x non-participating ----
# Stacked (A senior): at 3M, A takes all 3M. Pari passu: 3M split 4:1, A 2.4M, Seed 0.6M.
# At 15M: A keeps its 4M pref (as converted 15M x 0.2 = 3M is less); Seed converts:
#   (15M - 4M) x 1M / 8M = 1.375M > 1M. Common gets 11M x 7/8 = 9.625M.
# At 30M both convert: 3.00 per share.

def test_ex5_stacked_short_exit(example):
    m = example("two_class_stack.toml")
    p = waterfall(m.final, m.terms(), 3 * M).by_class()
    assert p == {"Common": 0, "Seed Preferred": 0, "Series A Preferred": 3 * M}


def test_ex5_pari_passu_short_exit(example):
    m = example("two_class_pari.toml")
    p = waterfall(m.final, m.terms(), 3 * M).by_class()
    assert p["Series A Preferred"] == F(2_400_000)
    assert p["Seed Preferred"] == F(600_000)
    assert p["Common"] == 0


def test_ex5_interacting_decisions_at_15m(example):
    m = example("two_class_stack.toml")
    p = waterfall(m.final, m.terms(), 15 * M)
    assert p.decisions == {"Seed Preferred": "convert", "Series A Preferred": "preference"}
    assert p.by_class() == {"Common": F(9_625_000), "Seed Preferred": F(1_375_000), "Series A Preferred": 4 * M}


def test_ex5_both_convert_at_30m(example):
    m = example("two_class_stack.toml")
    p = waterfall(m.final, m.terms(), 30 * M)
    assert set(p.decisions.values()) == {"convert"}
    assert p.by_class() == {"Common": 21 * M, "Seed Preferred": 3 * M, "Series A Preferred": 6 * M}


# ---- Example 6: options net of strike (treasury method) ----
# Founders 9M shares, 1M options at $1 strike, no preferred.
# Exit 5M: 5M / 9M = 0.56 < 1, options out of the money, founders take all.
# Exit 20M: price = (20M + 1M strike) / 10M = 2.10; options get 1M x 1.10 = 1.1M, founders 18.9M.

def test_ex6_options_out_of_money(example):
    m = example("options_treasury.json")
    p = waterfall(m.final, m.terms(), 5 * M).by_holder()
    assert p == {"Founders": 5 * M, "Staff options": 0}


def test_ex6_options_in_money(example):
    m = example("options_treasury.json")
    p = waterfall(m.final, m.terms(), 20 * M)
    assert p.price_per_share == F(21, 10)
    assert p.by_holder() == {"Founders": F(18_900_000), "Staff options": F(1_100_000)}


def test_ex6_gross_treats_options_as_shares(example):
    m = example("options_treasury.json")
    p = waterfall(m.final, m.terms(), 20 * M, net_of_strike=False).by_holder()
    assert p == {"Founders": 18 * M, "Staff options": 2 * M}


def test_ex6_option_threshold_exactly_at_strike(example):
    # At E = 9M the price without options is exactly $1 = strike: options get nothing either way.
    m = example("options_treasury.json")
    p = waterfall(m.final, m.terms(), 9 * M).by_holder()
    assert p["Staff options"] == 0
    assert p["Founders"] == 9 * M
