import csv
import io
import json
import re
import subprocess
import sys

import pytest
from conftest import EXAMPLES

from cap_table import InputError, scenario_from_dict
from cap_table.cli import amount, main

SAFE = str(EXAMPLES / "post_money_safe.toml")
DEMO_LIKE = str(EXAMPLES / "two_class_stack.toml")


def cli(capsys, *args):
    code = main(list(args))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_table_text(capsys):
    code, out, _ = cli(capsys, "table", SAFE)
    assert code == 0
    assert "64.0000%" in out and "Saltmarsh Capital" in out and "12,500,000" in out


def test_table_stage_start(capsys):
    code, out, _ = cli(capsys, "table", SAFE, "--stage", "Start")
    assert code == 0 and "9,000,000" in out


def test_table_unknown_stage(capsys):
    code, _, err = cli(capsys, "table", SAFE, "--stage", "Series Z")
    assert code == 2 and "unknown stage" in err


@pytest.mark.parametrize("fmt", ["text", "csv", "json", "md"])
def test_table_formats(capsys, fmt):
    code, out, _ = cli(capsys, "table", SAFE, "-f", fmt)
    assert code == 0
    if fmt == "json":
        data = json.loads(out)
        assert data["total_shares"] == 12_500_000
        assert sum(float(h["ownership_pct"]) for h in data["holdings"]) == pytest.approx(100)
    elif fmt == "csv":
        rows = list(csv.reader(io.StringIO(out)))
        assert rows[0] == ["Holder", "Class", "Shares", "Ownership"]
        assert len(rows) == 5
    elif fmt == "md":
        assert "| Holder | Class | Shares | Ownership |" in out and "---:" in out


def test_round_text(capsys):
    code, out, _ = cli(capsys, "round", SAFE)
    assert code == 0
    assert "$2.000000" in out and "Conversions" in out and "Dilution" in out


def test_round_json(capsys):
    code, out, _ = cli(capsys, "round", SAFE, "-f", "json")
    data = json.loads(out)[0]
    assert data["price_per_share"] == "2.000000"
    assert data["conversions"][0]["shares"] == 1_000_000
    assert data["conversions"][0]["regime"] == "cap"


def test_round_csv_dilution(capsys):
    code, out, _ = cli(capsys, "round", SAFE, "-f", "csv")
    rows = list(csv.DictReader(io.StringIO(out)))
    founder = next(r for r in rows if r["holder"] == "Iris Calloway")
    assert founder["after_pct"] == "64.000000"


def test_round_unknown(capsys):
    code, _, err = cli(capsys, "round", SAFE, "--name", "Nope")
    assert code == 2


def test_round_none(capsys):
    code, out, _ = cli(capsys, "round", DEMO_LIKE)
    assert code == 0 and "No priced rounds" in out


def test_waterfall_exits_and_breakpoints(capsys):
    code, out, _ = cli(capsys, "waterfall", DEMO_LIKE, "-e", "15M", "-e", "3M", "--breakpoints", "--max", "40M")
    assert code == 0
    assert "$9,625,000" in out
    assert "$4,000,000, $5,000,000, $12,000,000, $20,000,000" in out


def test_waterfall_grid_json(capsys):
    code, out, _ = cli(capsys, "waterfall", DEMO_LIKE, "--max", "30M", "--steps", "3", "-f", "json")
    data = json.loads(out)
    assert [p["exit_value"] for p in data["payouts"]] == ["0.00", "10000000.00", "20000000.00", "30000000.00"]


def test_waterfall_by_holder_csv(capsys):
    code, out, _ = cli(capsys, "waterfall", DEMO_LIKE, "-e", "30M", "--by", "holder", "-f", "csv")
    rows = list(csv.reader(io.StringIO(out)))
    assert rows[0][0] == "Exit" and "Pinecrest Seed Fund" in rows[0]
    assert rows[1][-1] == "30000000.00"


def test_waterfall_gross(capsys):
    path = str(EXAMPLES / "options_treasury.json")
    _, net, _ = cli(capsys, "waterfall", path, "-e", "20M", "--by", "holder")
    _, gross, _ = cli(capsys, "waterfall", path, "-e", "20M", "--by", "holder", "--gross")
    assert "$1,100,000" in net and "$2,000,000" in gross


def test_waterfall_md(capsys):
    code, out, _ = cli(capsys, "waterfall", DEMO_LIKE, "-e", "1M", "-f", "md")
    assert out.startswith("### Exit waterfall")


def test_compare(capsys):
    a, b = str(EXAMPLES / "pool_shuffle.toml"), str(EXAMPLES / "pool_shuffle_post.toml")
    code, out, _ = cli(capsys, "compare", a, b, "-e", "50M")
    assert code == 0
    assert "60.0000%" in out and "62.6087%" in out
    assert "Payout by holder" in out


def test_compare_same_file_twice_labels(capsys):
    code, out, _ = cli(capsys, "compare", SAFE, SAFE, "-f", "json")
    assert set(json.loads(out)) == {"post_money_safe", "post_money_safe'"}


def test_compare_csv(capsys):
    a, b = str(EXAMPLES / "pool_shuffle.toml"), str(EXAMPLES / "pool_shuffle_post.toml")
    code, out, _ = cli(capsys, "compare", a, b, "-f", "csv")
    assert out.splitlines()[0] == "Holder,pool_shuffle,pool_shuffle_post"


def test_demo_text(capsys):
    code, out, _ = cli(capsys, "demo")
    assert code == 0
    assert "Larkspur Fieldworks" in out and "Breakpoints" in out and "Series B" in out


def test_demo_json(capsys):
    code, out, _ = cli(capsys, "demo", "-f", "json")
    data = json.loads(out)
    assert data["company"] == "Larkspur Fieldworks, Inc."
    assert len(data["rounds"]) == 2 and len(data["payouts"]) == 4


def test_demo_html(tmp_path, capsys):
    out = tmp_path / "r.html"
    code, _, err = cli(capsys, "demo", "--html", str(out))
    assert code == 0 and out.exists() and "wrote" in err


def test_table_html(tmp_path, capsys):
    out = tmp_path / "t.html"
    code, _, _ = cli(capsys, "table", SAFE, "--html", str(out), "--max", "50M")
    assert code == 0 and "<svg" in out.read_text(encoding="utf-8")


def test_missing_file(capsys):
    code, _, err = cli(capsys, "table", "does-not-exist.toml")
    assert code == 2 and "error" in err


def test_bad_input_file(tmp_path, capsys):
    bad = tmp_path / "bad.toml"
    bad.write_text('[[holders]]\nname = "x"\nshares = -5\n', encoding="utf-8")
    code, _, err = cli(capsys, "table", str(bad))
    assert code == 2 and "whole and non-negative" in err


def test_bad_steps(capsys):
    code, _, _ = cli(capsys, "waterfall", SAFE, "--steps", "0")
    assert code == 2


@pytest.mark.parametrize("text,value", [("25M", 25_000_000), ("1.5b", 1_500_000_000), ("$250k", 250_000),
                                        ("1,000", 1000), ("0", 0)])
def test_amount_parser(text, value):
    assert amount(text) == value


@pytest.mark.parametrize("text", ["abc", "-5", "1.2.3"])
def test_amount_parser_rejects(text):
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        amount(text)


def test_version(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0
    assert re.search(r"\d+\.\d+\.\d+", capsys.readouterr().out)


def test_module_entry_point():
    r = subprocess.run([sys.executable, "-m", "cap_table", "table", SAFE, "-f", "json"], capture_output=True,
                       text=True, env={**__import__("os").environ, "PYTHONPATH": str(EXAMPLES.parent / "src")})
    assert r.returncode == 0 and json.loads(r.stdout)["total_shares"] == 12_500_000


# ---- input validation ----

@pytest.mark.parametrize("data,msg", [
    ({"holders": []}, "at least one holder"),
    ({"holders": [{"name": "a", "shares": 1.5}]}, "whole"),
    ({"holders": [{"name": "a", "shares": 1}], "safes": [{"amount": 1, "type": "post-money"}]}, "needs a cap"),
    ({"holders": [{"name": "a", "shares": 1}], "safes": [{"amount": 1, "cap": 5, "type": "uncapped"}]}, "cannot have a cap"),
    ({"holders": [{"name": "a", "shares": 1}], "safes": [{"amount": 1, "type": "weird"}]}, "type must be"),
    ({"holders": [{"name": "a", "shares": 1}], "safes": [{"amount": 0}]}, "positive"),
    ({"holders": [{"name": "a", "shares": 1}], "safes": [{"amount": 1, "discount": 1.5}]}, "[0, 1)"),
    ({"holders": [{"name": "a", "shares": 1}], "notes": [{"principal": 1, "interest": "daily"}]}, "simple or compound"),
    ({"holders": [{"name": "a", "shares": 1}], "rounds": [{"pre_money": 1, "investors": []}]}, "at least one investor"),
    ({"holders": [{"name": "a", "shares": 1}], "rounds": [{"pre_money": 0, "investors": [{"name": "x", "amount": 1}]}]},
     "positive"),
    ({"holders": [{"name": "a", "shares": 1}], "rounds": [{"pre_money": 1, "pool_mode": "sideways",
                                                          "investors": [{"name": "x", "amount": 1}]}]}, "pool_mode"),
    ({"holders": [{"name": "a", "shares": 1}], "rounds": [{"pre_money": 1, "investors": [{"name": "x", "amount": 1}],
                                                          "preference": {"participation_cap": 3}}]}, "participating"),
    ({"holders": [{"name": "a", "shares": 1}], "rounds": [{"pre_money": 1, "investors": [{"name": "x", "amount": 1}],
                                                          "preference": {"participating": True, "multiple": 2,
                                                                         "participation_cap": 1}}]}, ">= multiple"),
    ({"holders": [{"name": "a", "shares": 1}], "safes": [{"amount": 1, "converts_at": "Z"}]}, "not a round name"),
    ({"holders": [{"name": "a", "shares": 1}], "notes": [{"principal": 1, "issue_date": "June 1"}]}, "YYYY-MM-DD"),
])
def test_input_validation(data, msg):
    with pytest.raises(InputError, match=re.escape(msg)):
        scenario_from_dict(data)


def test_percent_strings_and_underscores():
    s = scenario_from_dict({"holders": [{"name": "a", "shares": "1_000"}],
                            "safes": [{"amount": "$50,000", "type": "uncapped", "discount": "20%"}]})
    assert s.holdings[0].shares == 1000
    assert s.convertibles[0].discount == __import__("fractions").Fraction(1, 5)
