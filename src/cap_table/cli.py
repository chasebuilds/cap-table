"""Command line: cap-table table | round | waterfall | compare | demo."""

from __future__ import annotations

import argparse
import json
import sys
from fractions import Fraction
from importlib import resources
from pathlib import Path

from . import __version__
from .engine import run
from .html_report import build_html
from .model import InputError, frac, load, scenario_from_dict
from .report import (
    FORMATS,
    model_dict,
    payout_dict,
    render_compare,
    render_round,
    render_table,
    render_waterfall,
)
from .waterfall import breakpoints, exit_grid, waterfall

SUFFIX = {"k": 10**3, "m": 10**6, "b": 10**9}


def amount(text: str) -> Fraction:
    t = text.strip().lower().replace("$", "").replace(",", "").replace("_", "")
    mult = 1
    if t and t[-1] in SUFFIX:
        mult = SUFFIX[t[-1]]
        t = t[:-1]
    try:
        value = frac(t, "amount") * mult
    except InputError as exc:
        raise argparse.ArgumentTypeError(f"not an amount: {text!r} (examples: 25000000, 25M, 1.5B)") from exc
    if value < 0:
        raise argparse.ArgumentTypeError("amounts must be >= 0")
    return value


def demo_scenario():
    import tomllib

    text = resources.files("cap_table").joinpath("demo.toml").read_text(encoding="utf-8")
    return scenario_from_dict(tomllib.loads(text))


def _exits(args, model) -> list[Fraction]:
    if args.exit:
        return sorted(set(args.exit))
    top = args.max or default_max(model)
    return exit_grid(top, args.steps)


def default_max(model) -> Fraction:
    post = model.rounds[-1].post_money if model.rounds else Fraction(model.final.total)
    return Fraction(round(post * 3, -6) or 10**7)


def _write_html(path: str, model, max_exit) -> None:
    Path(path).write_text(build_html(model, max_exit), encoding="utf-8", newline="\n")
    print(f"wrote {path}", file=sys.stderr)


def cmd_table(args) -> str:
    model = run(load(args.file))
    if args.html:
        _write_html(args.html, model, args.max or default_max(model))
    return render_table(model, args.format, args.stage)


def cmd_round(args) -> str:
    return render_round(run(load(args.file)), args.format, args.name)


def cmd_waterfall(args) -> str:
    model = run(load(args.file))
    terms = model.terms()
    exits = _exits(args, model)
    pays = [waterfall(model.final, terms, e, not args.gross) for e in exits]
    breaks = None
    if args.breakpoints:
        breaks = breakpoints(model.final, terms, args.max or max(exits) or default_max(model), net_of_strike=not args.gross)
    return render_waterfall(pays, args.format, breaks, args.by)


def cmd_compare(args) -> str:
    models = []
    for f in args.files:
        label = Path(f).stem
        while label in dict(models):
            label += "'"
        models.append((label, run(load(f))))
    exits = sorted(set(args.exit or []))
    pays = {label: [waterfall(m.final, m.terms(), e, not args.gross) for e in exits] for label, m in models}
    return render_compare(models, pays, args.format)


def cmd_demo(args) -> str:
    model = run(demo_scenario())
    if args.html:
        _write_html(args.html, model, args.max or default_max(model))
    exits = [Fraction(x) for x in (20 * 10**6, 60 * 10**6, 150 * 10**6, 400 * 10**6)]
    pays = [waterfall(model.final, model.terms(), e) for e in exits]
    if args.format == "json":
        return json.dumps({**model_dict(model), "payouts": [payout_dict(p) for p in pays]}, indent=2)
    breaks = breakpoints(model.final, model.terms(), default_max(model))
    return "\n".join([render_round(model, args.format), render_table(model, args.format),
                      render_waterfall(pays, args.format, breaks)])


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cap-table", description=(
        "Cap table, SAFE/note conversion and exit waterfall modeler. A portfolio project, not legal, tax or "
        "investment advice; real deal documents control."))
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def fmt(sp):
        sp.add_argument("--format", "-f", choices=FORMATS, default="text")

    t = sub.add_parser("table", help="fully diluted cap table after a stage, plus ownership by stage")
    t.add_argument("file")
    t.add_argument("--stage", help="'Start' or a round name (default: after the last round)")
    t.add_argument("--html", metavar="PATH", help="also write the glass HTML report")
    t.add_argument("--max", type=amount, help="largest exit for the HTML waterfall chart")
    fmt(t)
    t.set_defaults(fn=cmd_table)

    r = sub.add_parser("round", help="price, pool shuffle, conversions and dilution for each round")
    r.add_argument("file")
    r.add_argument("--name", help="only this round")
    fmt(r)
    r.set_defaults(fn=cmd_round)

    w = sub.add_parser("waterfall", help="exit payouts with preferences and conversion decisions")
    w.add_argument("file")
    w.add_argument("--exit", "-e", type=amount, action="append", help="exit value (repeatable), e.g. 50M")
    w.add_argument("--max", type=amount, help="largest exit for the grid (default 3x last post-money)")
    w.add_argument("--steps", type=int, default=10, help="grid steps when no --exit is given")
    w.add_argument("--by", choices=("class", "holder"), default="class")
    w.add_argument("--breakpoints", action="store_true", help="also list breakpoints")
    w.add_argument("--gross", action="store_true", help="treat options as shares, ignore strike prices")
    fmt(w)
    w.set_defaults(fn=cmd_waterfall)

    c = sub.add_parser("compare", help="compare scenarios side by side")
    c.add_argument("files", nargs="+")
    c.add_argument("--exit", "-e", type=amount, action="append", help="exit value to compare payouts at")
    c.add_argument("--gross", action="store_true")
    fmt(c)
    c.set_defaults(fn=cmd_compare)

    d = sub.add_parser("demo", help="run the built-in synthetic company")
    d.add_argument("--html", metavar="PATH", help="write the glass HTML report")
    d.add_argument("--max", type=amount)
    fmt(d)
    d.set_defaults(fn=cmd_demo)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if getattr(args, "steps", 1) < 1:
        print("error: --steps must be >= 1", file=sys.stderr)
        return 2
    try:
        out = args.fn(args)
    except (InputError, KeyError, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write(out if out.endswith("\n") else out + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
