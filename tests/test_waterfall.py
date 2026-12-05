from fractions import Fraction as F

import pytest

from cap_table import breakpoints, scenario_from_dict, waterfall
from cap_table.cli import demo_scenario
from cap_table.engine import run
from cap_table.waterfall import exit_grid

M = 1_000_000


def test_nonpart_breakpoints(example):
    m = example("waterfall_nonpart.toml")
    assert breakpoints(m.final, m.terms(), 40 * M) == [6 * M, 20 * M]


def test_participating_breakpoints(example):
    m = example("waterfall_participating.toml")
    assert breakpoints(m.final, m.terms(), 40 * M) == [6 * M]


def test_capped_breakpoints(example):
    m = example("waterfall_participating_capped.toml")
    assert breakpoints(m.final, m.terms(), 100 * M) == [6 * M, 46 * M, 60 * M]


def test_two_class_breakpoints(example):
    # 4M: A pref filled; 5M: Seed pref filled; 12M: Seed converts; 20M: A converts.
    m = example("two_class_stack.toml")
    assert breakpoints(m.final, m.terms(), 40 * M) == [4 * M, 5 * M, 12 * M, 20 * M]


def test_breakpoints_off_grid_found_exactly(example):
    # 7 steps of 40M/7 do not land on 6M or 20M; bisection plus line intersection still finds them.
    m = example("waterfall_nonpart.toml")
    assert breakpoints(m.final, m.terms(), 40 * M, steps=7) == [6 * M, 20 * M]


def test_options_strike_breakpoint(example):
    m = example("options_treasury.json")
    assert breakpoints(m.final, m.terms(), 30 * M) == [9 * M]


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_conversion_indifference_at_breakpoint(example, delta):
    # At exactly 20M converting and keeping the preference both pay 6M; around it the better one wins.
    m = example("waterfall_nonpart.toml")
    E = 20 * M + delta
    a = waterfall(m.final, m.terms(), E)
    assert a.by_class()["Series A Preferred"] == max(F(6 * M), F(3, 10) * E)
    if delta < 0:
        assert a.decisions["Series A Preferred"] == "preference"
    if delta > 0:
        assert a.decisions["Series A Preferred"] == "convert"


@pytest.mark.parametrize("delta", [-1, 1])
def test_seed_conversion_around_12m(example, delta):
    m = example("two_class_stack.toml")
    d = waterfall(m.final, m.terms(), 12 * M + delta).decisions["Seed Preferred"]
    assert d == ("preference" if delta < 0 else "convert")


def test_series_a_converts_around_19_to_20m(example):
    # With Seed holding its preference, A would convert above 19M; with Seed converted, only above 20M.
    m = example("two_class_stack.toml")
    p = waterfall(m.final, m.terms(), F(19_500_000))
    assert p.decisions == {"Seed Preferred": "convert", "Series A Preferred": "preference"}
    assert p.by_class()["Series A Preferred"] == 4 * M


def test_decisions_are_an_equilibrium(example):
    from cap_table.waterfall import _class_total, _distribute, classes_of

    for name in ("two_class_stack.toml", "two_class_pari.toml", "waterfall_participating_capped.toml"):
        m = example(name)
        classes = classes_of(m.final, m.terms())
        for E in exit_grid(60 * M, 30):
            p = waterfall(m.final, m.terms(), E)
            convert = {k: v == "convert" for k, v in p.decisions.items()}
            rows, _, _ = _distribute(m.final, classes, convert, F(E), True)
            for c in classes.values():
                if not c.can_convert:
                    continue
                alt, _, _ = _distribute(m.final, classes, {**convert, c.name: not convert[c.name]}, F(E), True)
                assert _class_total(alt, c.name) <= _class_total(rows, c.name)


def test_uncapped_participating_never_converts(example):
    m = example("waterfall_participating.toml")
    for E in (0, 10 * M, 1000 * M):
        assert waterfall(m.final, m.terms(), E).decisions["Series A Preferred"] == "participate"


def test_capped_label(example):
    m = example("waterfall_participating_capped.toml")
    assert waterfall(m.final, m.terms(), 50 * M).decisions["Series A Preferred"] == "participate (capped)"


def test_multiple_two_x():
    d = {"holders": [{"name": "C", "shares": 8}, {"name": "P", "class": "Pref", "shares": 2, "invested": 10}],
         "classes": {"Pref": {"multiple": 2}}}
    m = run(scenario_from_dict(d))
    assert waterfall(m.final, m.terms(), 15).by_class()["Pref"] == 15
    assert waterfall(m.final, m.terms(), 50).by_class()["Pref"] == 20
    assert waterfall(m.final, m.terms(), 200).by_class()["Pref"] == 40  # converts: 20% of 200


def test_zero_exit():
    m = run(demo_scenario())
    p = waterfall(m.final, m.terms(), 0)
    assert p.total == 0


def test_negative_exit_rejected(example):
    m = example("waterfall_nonpart.toml")
    with pytest.raises(ValueError):
        waterfall(m.final, m.terms(), -1)


def test_demo_waterfall_series_b_capped_then_converts():
    m = run(demo_scenario())
    terms = m.terms()
    p = waterfall(m.final, terms, 150 * M)
    assert p.by_class()["Series B Preferred"] == 45 * M  # 3x of 15M
    p = waterfall(m.final, terms, 400 * M)
    assert p.decisions["Series B Preferred"] == "convert"


def test_unallocated_pool_gets_nothing():
    m = run(demo_scenario())
    p = waterfall(m.final, m.terms(), 100 * M)
    assert "Option pool" not in p.by_class()
    assert "Unallocated pool" not in p.by_holder()
