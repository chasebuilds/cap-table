"""Self-contained frosted glass HTML report: ownership bars per round and an inline SVG waterfall chart.

No external fonts, scripts, stylesheets or images. Light and dark themes with a toggle; ?theme=dark or
?theme=light in the URL forces one (used for screenshots). Respects prefers-reduced-motion.
"""

from __future__ import annotations

from fractions import Fraction
from html import escape

from .engine import Model
from .report import dec, money, num, pct, price
from .waterfall import breakpoints, exit_grid, waterfall

PALETTE = 12


def _short(f: Fraction) -> str:
    v = float(f)
    for div, s in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(v) >= div:
            return f"${v / div:.1f}{s}".replace(".0" + s, s)
    return f"${v:,.0f}"


def _colors(names: list[str]) -> dict[str, int]:
    return {n: i % PALETTE for i, n in enumerate(names)}


def ownership_bars(model: Model) -> str:
    stages = model.stages()
    holders = list(dict.fromkeys(h for _, t in stages for h in t.by_holder()))
    col = _colors(holders)
    rows = []
    for name, t in stages:
        own = t.ownership()
        segs = "".join(
            f'<i class="seg c{col[h]}" style="width:{float(own[h]) * 100:.4f}%" '
            f'title="{escape(h)}: {pct(own[h], 2)}"></i>' for h in holders if h in own)
        rows.append(f'<div class="obar"><div class="oname">{escape(name)}<small class="num">{num(t.total)} sh</small>'
                    f'</div><div class="otrack">{segs}</div></div>')
    legend = "".join(f'<span><i class="sw c{col[h]}"></i>{escape(h)}</span>' for h in holders)
    return f'<div class="obars">{"".join(rows)}</div><div class="legend olegend">{legend}</div>'


def waterfall_svg(model: Model, max_exit: Fraction, steps: int = 80) -> tuple[str, list[Fraction], list]:
    table, terms = model.final, model.terms()
    xs = exit_grid(max_exit, steps)
    breaks = breakpoints(table, terms, max_exit)
    pts = sorted(set(xs) | set(breaks))
    pays = [waterfall(table, terms, x) for x in pts]
    keys = list(dict.fromkeys(k for p in pays for k in p.by_class()))
    col = _colors(keys)
    W, H, L, R, T, B = 920, 420, 78, 20, 52, 46
    ymax = max((max(p.by_class().values(), default=Fraction(0)) for p in pays), default=Fraction(1)) or Fraction(1)

    def sx(x):
        return L + float(x / max_exit) * (W - L - R)

    def sy(y):
        return H - B - float(y / ymax) * (H - T - B)

    grid = []
    for i in range(6):
        y = ymax * i / 5
        grid.append(f'<line class="gl" x1="{L}" x2="{W - R}" y1="{sy(y):.1f}" y2="{sy(y):.1f}"/>'
                    f'<text class="ax" x="{L - 8}" y="{sy(y) + 4:.1f}" text-anchor="end">{_short(y)}</text>')
    for i in range(6):
        x = max_exit * i / 5
        grid.append(f'<text class="ax" x="{sx(x):.1f}" y="{H - B + 18}" text-anchor="middle">{_short(x)}</text>')
    marks = []
    last_x, lane = -100.0, 0
    for n, b in enumerate(breaks, 1):
        lane = lane + 1 if sx(b) - last_x < 20 else 0  # stagger markers that would overlap
        last_x = sx(b)
        cy = T - 12 - 20 * (lane % 2)
        marks.append(f'<line class="bk" x1="{sx(b):.1f}" x2="{sx(b):.1f}" y1="{T}" y2="{H - B}"/>'
                     f'<g class="bkm"><circle cx="{sx(b):.1f}" cy="{cy}" r="9"/>'
                     f'<text x="{sx(b):.1f}" y="{cy + 3.5}" text-anchor="middle">{n}</text>'
                     f'<title>Breakpoint {n}: exit {money(b, 0)}</title></g>')
    lines = []
    for k in keys:
        d = " ".join(f"{'M' if i == 0 else 'L'}{sx(x):.1f},{sy(p.by_class().get(k, Fraction(0))):.1f}"
                     for i, (x, p) in enumerate(zip(pts, pays, strict=True)))
        lines.append(f'<path class="ln s{col[k]}" d="{d}"><title>{escape(k)}</title></path>')
    svg = (f'<svg class="wf" viewBox="0 0 {W} {H}" role="img" aria-label="Payout by class against exit value">'
           f'{"".join(grid)}<line class="axl" x1="{L}" x2="{W - R}" y1="{H - B}" y2="{H - B}"/>'
           f'{"".join(marks)}{"".join(lines)}'
           f'<text class="ax" x="{(L + W - R) / 2}" y="{H - 6}" text-anchor="middle">Exit value</text></svg>')
    legend = "".join(f'<span><i class="sw c{col[k]}"></i>{escape(k)}</span>' for k in keys)
    return svg + f'<div class="legend">{legend}</div>', breaks, keys


def _tiles(model: Model) -> str:
    final = model.final
    raised = sum((r.round.new_money for r in model.rounds), Fraction(0))
    raised += sum((c.amount for r in model.rounds for c in r.conversions), Fraction(0))
    common = sum((h.shares for h in final.holdings if h.kind == "common"), 0)
    last = model.rounds[-1] if model.rounds else None
    t = [
        ("Last price per share", price(last.price) if last else "-", f"{escape(last.name)}" if last else "no rounds", "flat"),
        ("Post-money at price", _short(last.post_money) if last else "-", f"{num(final.total)} shares FD", "solid"),
        ("Common ownership", pct(final.pct(common), 1), "founders and other common", "warn"),
        ("Money in", _short(raised), f"{len(model.rounds)} priced round(s) + conversions", "good"),
    ]
    out = []
    for label, big, note, kind in t:
        cls = "card lift tile solid" if kind == "solid" else "card lift tile"
        pill = f'<span class="note">{note}</span>' if kind == "solid" else f'<span class="pill {kind}">{note}</span>'
        out.append(f'<div class="{cls}"><span class="lbl">{label}</span><span class="big num">{big}</span>{pill}</div>')
    return f'<div class="tiles">{"".join(out)}</div>'


def _round_cards(model: Model) -> str:
    cards = []
    for r in model.rounds:
        kv = [("Pre-money", money(r.round.pre_money, 0)), ("New money", money(r.round.new_money, 0)),
              ("Price per share", price(r.price)), ("Pool mode", r.round.pool_mode),
              ("Pool target", "none" if r.round.pool_target is None else pct(r.round.pool_target, 1)),
              ("New pool shares", num(r.pool_new)), ("Unallocated after", pct(r.pool_after_pct, 2)),
              ("Post-money at price", money(r.post_money, 0))]
        rows = "".join(f'<tr><td>{a}</td><td class="n num">{b}</td></tr>' for a, b in kv)
        conv = ""
        if r.conversions:
            crow = "".join(
                f'<tr><td>{escape(c.name)}</td><td>{escape(c.regime)}</td><td class="n num">{money(c.amount, 0)}</td>'
                f'<td class="n num">{price(c.price)}</td><td class="n num">{num(c.shares)}</td>'
                f'<td class="n num">{_short(c.effective_pre_money)}</td></tr>' for c in r.conversions)
            conv = (f'<h3>Conversions <span class="i" data-tip="conv" tabindex="0">?</span></h3><div class="scroll"><table>'
                    f'<thead><tr><th>Instrument</th><th>Regime</th><th class="n">Amount</th><th class="n">Price</th>'
                    f'<th class="n">Shares</th><th class="n">Eff. pre</th></tr></thead><tbody>{crow}</tbody></table></div>')
        dil = "".join(
            f'<tr><td>{escape(d["holder"])}</td><td class="n num">{pct(d["before"], 2)}</td>'
            f'<td class="n num">{pct(d["after"], 2)}</td><td class="n num">{pct(d["change"], 2)}</td></tr>'
            for d in r.dilution())
        cards.append(
            f'<section class="card panel-card solid-read"><h2>{escape(r.name)} <span class="pill flat">{escape(r.round.cls)}</span></h2>'
            f'<div class="scroll"><table><tbody>{rows}</tbody></table></div>{conv}'
            f'<h3>Dilution</h3><div class="scroll"><table><thead><tr><th>Holder</th><th class="n">Before</th>'
            f'<th class="n">After</th><th class="n">Change</th></tr></thead><tbody>{dil}</tbody></table></div></section>')
    return f'<div class="grid2">{"".join(cards)}</div>' if cards else '<p>No priced rounds.</p>'


def _final_table(model: Model) -> str:
    t = model.final
    rows = "".join(f'<tr><td>{escape(h.holder)}</td><td>{escape(h.cls)}</td><td class="n num">{num(h.shares)}</td>'
                   f'<td class="n num">{pct(t.pct(h.shares), 3)}</td></tr>' for h in t.holdings)
    return (f'<div class="scroll"><table><thead><tr><th>Holder</th><th>Class</th><th class="n">Shares</th>'
            f'<th class="n">Ownership</th></tr></thead><tbody>{rows}<tr class="total"><td>Total</td><td></td>'
            f'<td class="n num">{num(t.total)}</td><td class="n num">100.000%</td></tr></tbody></table></div>')


SHORT = {"preference": "pref", "participate": "part.", "participate (capped)": "capped", "convert": "conv."}


def explain_break(model: Model, b: Fraction) -> str:
    """Plain reason for a breakpoint: decision flips, or which classes start or stop receiving money."""
    terms, step = model.terms(), Fraction(1, 2)
    lo, mid, hi = (waterfall(model.final, terms, x) for x in (b - step, b, b + step))
    changed = [f"{k}: {lo.decisions[k]} to {hi.decisions[k]}" for k in lo.decisions if lo.decisions[k] != hi.decisions.get(k)]
    if changed:
        return "; ".join(changed)
    left = {k: mid.by_class().get(k, 0) - v for k, v in lo.by_class().items()}
    right = {k: v - mid.by_class().get(k, 0) for k, v in hi.by_class().items()}
    starts = [k for k in right if right[k] > 0 and left.get(k, 0) == 0]
    stops = [k for k in left if left[k] > 0 and right.get(k, 0) == 0]
    parts = []
    if stops:
        parts.append(", ".join(stops) + " stops receiving (preference full or cap reached)")
    if starts:
        parts.append(", ".join(starts) + " starts receiving")
    return "; ".join(parts) or "slope change (pro rata shares change)"


def _payout_table(model: Model, max_exit: Fraction, keys: list[str]) -> str:
    exits = [max_exit * f for f in (Fraction(1, 20), Fraction(1, 10), Fraction(1, 5), Fraction(2, 5),
                                    Fraction(3, 5), Fraction(1))]
    head = "".join(f'<th class="n">{escape(k)}</th>' for k in keys)
    body = []
    for e in exits:
        p = waterfall(model.final, model.terms(), e)
        bc = p.by_class()
        dec_s = ", ".join(f"{k.replace(' Preferred', '')}: {SHORT.get(v, v)}" for k, v in p.decisions.items())
        body.append(f'<tr><td class="num">{_short(e)}</td>' + "".join(
            f'<td class="n num">{_short(bc.get(k, Fraction(0)))}</td>' for k in keys) +
            f'<td class="small">{escape(dec_s)}</td></tr>')
    return (f'<div class="scroll"><table class="wide"><thead><tr><th>Exit</th>{head}<th>Decisions</th></tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def _breaks_list(model: Model, breaks: list[Fraction]) -> str:
    if not breaks:
        return "<p>No breakpoints in range.</p>"
    items = []
    for n, b in enumerate(breaks, 1):
        why = explain_break(model, b)
        items.append(f'<li><b class="num">{n}. {money(b, 0)}</b> <span class="note">{escape(why)}</span></li>')
    return f'<ol class="blist">{"".join(items)}</ol>'


CSS = r"""
:root {
  --wall: #cdb9a3; --wall-2: #e9ddcf; --wood: #6b4a33; --wood-2: #8a6447; --floor: #b89a80; --glow: #fff6e6; --leaf: #6f7f52; --sofa-1: #4a3a30; --sofa-2: #2c221c;
  --ink: #2a2019; --ink-2: rgba(42, 32, 25, .66); --ink-3: rgba(42, 32, 25, .42);
  --glass: rgba(255, 250, 244, .20); --glass-edge: rgba(255, 255, 255, .55); --card: rgba(255, 252, 248, .52); --card-hi: rgba(255, 255, 255, .78); --solidcard: rgba(255, 252, 248, .86);
  --shadow: rgba(70, 40, 20, .22);
  --me: #e2583a; --good: #1f8a66; --good-bg: rgba(31, 154, 114, .14); --bad: #c8452c; --bad-bg: rgba(226, 88, 58, .14); --warn: #9a5f0c; --warn-bg: rgba(200, 130, 20, .15);
  --solid: #2a2019; --solid-fg: #fbf5ee;
  --c0: #e2583a; --c1: #2f6f9f; --c2: #1f9a72; --c3: #b8860b; --c4: #7b4fa0; --c5: #c2477a; --c6: #4a7d2c; --c7: #8a6447; --c8: #3c8f9a; --c9: #6b6b6b; --c10: #5b5bd6; --c11: #8b8b2e;
  --f-ui: "Onest", "Segoe UI", system-ui, -apple-system, sans-serif; --f-num: "Geist Mono", ui-monospace, "Cascadia Mono", Consolas, monospace;
  --r-lg: 28px; --r-md: 18px; --r-pill: 999px; color-scheme: light;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --wall: #2a1f19; --wall-2: #3b2c22; --wood: #1d140e; --wood-2: #33241a; --floor: #241a14; --glow: #ffb867; --leaf: #2f3a24;
  --ink: #f6ece2; --ink-2: rgba(246, 236, 226, .70); --ink-3: rgba(246, 236, 226, .45);
  --glass: rgba(34, 24, 18, .32); --glass-edge: rgba(255, 255, 255, .14); --card: rgba(48, 36, 28, .55); --card-hi: rgba(70, 54, 42, .75); --solidcard: rgba(40, 30, 23, .9);
  --shadow: rgba(0, 0, 0, .45); --me: #ff7a55; --good: #4fd1a1; --good-bg: rgba(79, 209, 161, .14); --bad: #ff8a6a; --bad-bg: rgba(255, 122, 85, .16); --warn: #f0b45a; --warn-bg: rgba(240, 180, 90, .15);
  --solid: #f6ece2; --solid-fg: #2a2019;
  --c0: #ff7a55; --c1: #6fb0e0; --c2: #4fd1a1; --c3: #f0b45a; --c4: #b48ae0; --c5: #f07aa8; --c6: #9ccf6a; --c7: #d1a27a; --c8: #6fd0dc; --c9: #b0b0b0; --c10: #9a9af0; --c11: #c8c86a; color-scheme: dark } }
:root[data-theme="dark"] {
  --wall: #2a1f19; --wall-2: #3b2c22; --wood: #1d140e; --wood-2: #33241a; --floor: #241a14; --glow: #ffb867; --leaf: #2f3a24;
  --ink: #f6ece2; --ink-2: rgba(246, 236, 226, .70); --ink-3: rgba(246, 236, 226, .45);
  --glass: rgba(34, 24, 18, .32); --glass-edge: rgba(255, 255, 255, .14); --card: rgba(48, 36, 28, .55); --card-hi: rgba(70, 54, 42, .75); --solidcard: rgba(40, 30, 23, .9);
  --shadow: rgba(0, 0, 0, .45); --me: #ff7a55; --good: #4fd1a1; --good-bg: rgba(79, 209, 161, .14); --bad: #ff8a6a; --bad-bg: rgba(255, 122, 85, .16); --warn: #f0b45a; --warn-bg: rgba(240, 180, 90, .15);
  --solid: #f6ece2; --solid-fg: #2a2019;
  --c0: #ff7a55; --c1: #6fb0e0; --c2: #4fd1a1; --c3: #f0b45a; --c4: #b48ae0; --c5: #f07aa8; --c6: #9ccf6a; --c7: #d1a27a; --c8: #6fd0dc; --c9: #b0b0b0; --c10: #9a9af0; --c11: #c8c86a; color-scheme: dark }
* { box-sizing: border-box }
html, body { min-height: 100%; margin: 0 }
body { background: var(--wall); color: var(--ink); font-family: var(--f-ui); font-size: 14px; line-height: 1.5; -webkit-font-smoothing: antialiased }
.num { font-family: var(--f-num); font-variant-numeric: tabular-nums; letter-spacing: -.02em }
.room { position: fixed; inset: 0; z-index: 0; overflow: hidden;
  background: radial-gradient(60% 50% at 78% 18%, var(--glow), transparent 70%), linear-gradient(180deg, var(--wall-2) 0%, var(--wall) 62%, var(--floor) 62.2%, var(--floor) 100%) }
.room i { position: absolute; display: block }
.room .panel { left: 0; top: 0; width: 13%; height: 70%; background: repeating-linear-gradient(90deg, var(--wood) 0 18px, var(--wood-2) 18px 22px) }
.room .shelf { right: 6%; top: 8%; width: 30%; height: 46%; border-radius: 6px; background: linear-gradient(180deg, var(--wood-2), var(--wood)); box-shadow: inset 0 -14px 0 rgba(0,0,0,.18) }
.room .board { right: 9%; top: 11%; width: 24%; height: 34%; border-radius: 6px; background: var(--wall-2); box-shadow: inset 0 0 0 6px var(--wood-2) }
.room .pie { right: calc(9% + 7%); top: 16%; width: 10vw; height: 10vw; max-width: 160px; max-height: 160px; border-radius: 50%;
  background: conic-gradient(var(--c0) 0 42%, var(--c1) 42% 68%, var(--c2) 68% 84%, var(--c3) 84% 100%); opacity: .85 }
.room .sofa { left: -4%; bottom: 8%; width: 34%; height: 22%; border-radius: 40px 40px 12px 12px; background: linear-gradient(180deg, var(--sofa-1), var(--sofa-2)) }
.room .lamp { left: 26%; top: 18%; width: 160px; height: 160px; border-radius: 50%; background: radial-gradient(circle, var(--glow) 0%, transparent 65%) }
.room .plant { right: 2%; bottom: 14%; width: 120px; height: 240px; border-radius: 60px 60px 20px 20px; background: radial-gradient(ellipse at 50% 30%, var(--leaf), transparent 70%) }
.room .table { left: 40%; bottom: 4%; width: 26%; height: 9%; border-radius: 50%; background: radial-gradient(ellipse, var(--wood-2), var(--wood) 70%, transparent 72%) }
.glass { background: var(--glass); -webkit-backdrop-filter: blur(26px) saturate(150%); backdrop-filter: blur(26px) saturate(150%);
  border: 1px solid var(--glass-edge); box-shadow: inset 0 1px 0 var(--glass-edge), 0 24px 60px -20px var(--shadow) }
.card { background: var(--card); border: 1px solid var(--glass-edge); border-radius: var(--r-md); box-shadow: inset 0 1px 0 var(--glass-edge);
  transition: transform .25s cubic-bezier(.2,.8,.2,1), background .25s }
.card.lift:hover { transform: translateY(-4px); background: var(--card-hi) }
.card.solid-read { background: var(--solidcard) }
.app { position: relative; z-index: 1; max-width: 1180px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px;
  padding-block: 18px 110px; padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)) }
.bar { display: flex; align-items: center; gap: 12px; padding: 7px 8px; border-radius: var(--r-pill) }
.who { display: flex; align-items: center; gap: 10px; font-weight: 600; font-size: 13px; white-space: nowrap }
.who b { width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; background: var(--solid); color: var(--solid-fg); font-size: 11px; letter-spacing: .04em }
.mid { flex: 1; min-width: 0; display: flex; align-items: center; gap: 8px; max-width: 460px; margin: 0 auto; padding: 7px 14px; border-radius: var(--r-pill); background: var(--card); font-size: 13px; color: var(--ink-2); overflow: hidden; white-space: nowrap; text-overflow: ellipsis }
.mid .orb { flex: none; width: 14px; height: 14px; border-radius: 50%; background: conic-gradient(var(--c0) 0 45%, var(--c1) 45% 75%, var(--c2) 75% 100%) }
.chip { font: inherit; font-size: 12px; padding: 6px 12px; border-radius: var(--r-pill); background: var(--card); white-space: nowrap; color: var(--ink-2); border: 0; cursor: pointer }
.stage { border-radius: var(--r-lg); padding: clamp(18px, 3vw, 30px); min-height: 60vh }
.head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 12px; margin-bottom: 20px }
h1 { margin: 0; font-size: clamp(24px, 3.4vw, 32px); font-weight: 600; letter-spacing: -.025em; text-wrap: balance }
h3 { margin: 14px 0 6px; font-size: 13px; font-weight: 600; display: flex; gap: 6px; align-items: center }
.sub { margin: 4px 0 0; color: var(--ink-2); max-width: 70ch }
.tag { font-family: var(--f-num); font-size: 11px; padding: 7px 12px; border-radius: var(--r-pill); background: var(--solid); color: var(--solid-fg); white-space: nowrap }
.view { display: flex; flex-direction: column; gap: 14px; animation: unfrost .45s cubic-bezier(.2,.8,.2,1) both }
.view[hidden] { display: none }
@keyframes unfrost { from { filter: blur(14px); opacity: .25; transform: scale(.985) } to { filter: none; opacity: 1; transform: none } }
.tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px }
.tile { padding: 16px 18px; display: flex; flex-direction: column; gap: 6px; min-width: 0 }
.tile .lbl { font-size: 12px; color: var(--ink-2) }
.tile .big { font-size: 28px; font-weight: 500; overflow-wrap: anywhere }
.tile.solid { background: var(--solid); color: var(--solid-fg); border-color: transparent }
.tile.solid .lbl, .tile.solid .note { color: inherit; opacity: .78 }
.note { font-size: 12px; color: var(--ink-2) }
.pill { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: var(--r-pill); width: fit-content; white-space: nowrap }
.pill.good { background: var(--good-bg); color: var(--good) } .pill.warn { background: var(--warn-bg); color: var(--warn) }
.pill.flat { background: var(--card); color: var(--ink-2) }
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 360px), 1fr)); gap: 14px }
.panel-card { padding: 18px 20px; min-width: 0 }
.panel-card h2 { margin: 0 0 8px; font-size: 15px; font-weight: 600; display: flex; align-items: center; gap: 8px; flex-wrap: wrap }
.panel-card p { margin: 0 0 10px; max-width: 72ch } .panel-card p:last-child { margin-bottom: 0 }
.legend { display: flex; gap: 8px 14px; font-size: 12px; color: var(--ink-2); flex-wrap: wrap; margin-top: 10px }
.legend span { display: inline-flex; align-items: center; gap: 6px }
.sw { width: 14px; height: 8px; border-radius: 3px; display: inline-block }
.obars { display: flex; flex-direction: column; gap: 10px }
.obar { display: grid; grid-template-columns: minmax(110px, 180px) minmax(0, 1fr); gap: 14px; align-items: center }
.oname { font-size: 13px; font-weight: 500 } .oname small { display: block; font-size: 11px; color: var(--ink-3); font-weight: 400 }
.otrack { display: flex; height: 26px; border-radius: 8px; overflow: hidden; background: var(--card) }
.seg { display: block; height: 100%; border-right: 1px solid var(--solidcard) }
""" + "".join(f".c{i} {{ background: var(--c{i}) }} .s{i} {{ stroke: var(--c{i}) }}\n" for i in range(PALETTE)) + r"""
.wf { width: 100%; height: auto; display: block }
.wf .gl { stroke: var(--ink-3); stroke-opacity: .35; stroke-width: 1 }
.wf .axl { stroke: var(--ink-2); stroke-width: 1.2 }
.wf .ax { fill: var(--ink-2); font: 11px var(--f-num) }
.wf .ln { fill: none; stroke-width: 2.6; stroke-linejoin: round; stroke-linecap: round }
.wf .bk { stroke: var(--ink); stroke-opacity: .45; stroke-dasharray: 4 4; stroke-width: 1 }
.wf .bkm circle { fill: var(--solid) } .wf .bkm text { fill: var(--solid-fg); font: 600 10px var(--f-num) }
.blist { margin: 0; padding-left: 0; list-style: none; display: flex; flex-direction: column; gap: 6px }
.blist .note { display: block }
table { width: 100%; border-collapse: collapse; font-size: 13px }
th { text-align: left; font-weight: 500; color: var(--ink-2); font-size: 12px; padding: 0 10px 8px; white-space: nowrap }
td { padding: 8px 10px; border-top: 1px solid var(--glass-edge); vertical-align: top }
td.small { font-size: 11.5px; color: var(--ink-2) }
tbody tr:hover td { background: var(--card) }
td.n, th.n { text-align: right; white-space: nowrap }
tr.total td { font-weight: 600 }
.scroll { overflow-x: auto } .scroll table { min-width: 400px } .scroll table.wide { min-width: 640px }
.steps { margin: 0; padding-left: 20px; display: flex; flex-direction: column; gap: 8px; max-width: 78ch }
code { font: 12px var(--f-num); background: var(--card); padding: 1px 5px; border-radius: 6px }
.hint { font-size: 11.5px; color: var(--ink-3); margin-top: 10px }
[data-tip] { cursor: help }
.i { flex: none; display: inline-grid; place-items: center; width: 15px; height: 15px; border-radius: 50%; font-size: 10px; font-weight: 700; line-height: 1;
  border: 1px solid currentColor; opacity: .7; font-family: var(--f-ui) }
.tip { position: fixed; z-index: 30; left: 0; top: 0; max-width: min(320px, calc(100vw - 24px)); padding: 11px 13px; border-radius: 14px;
  background: var(--solid); color: var(--solid-fg); font-size: 12.5px; line-height: 1.5; box-shadow: 0 14px 34px -10px var(--shadow);
  pointer-events: none; opacity: 0; transform: translateY(4px); transition: opacity .15s, transform .15s }
.tip.on { opacity: 1; transform: none } .tip .t { display: block; font-weight: 600; margin-bottom: 3px }
.dock { position: fixed; z-index: 5; left: 50%; transform: translateX(-50%); bottom: calc(16px + env(safe-area-inset-bottom, 0px));
  display: flex; gap: 4px; padding: 6px; border-radius: var(--r-pill); max-width: calc(100vw - 24px); overflow-x: auto }
.dock button { font: inherit; font-size: 13px; font-weight: 500; color: var(--ink-2); background: transparent; border: 0; padding: 9px 15px; border-radius: var(--r-pill); cursor: pointer; transition: background .2s, color .2s; white-space: nowrap }
.dock button:hover { color: var(--ink) }
.dock button[aria-current="page"] { background: var(--card-hi); color: var(--ink); box-shadow: 0 4px 14px -6px var(--shadow) }
button:focus-visible, [tabindex]:focus-visible { outline: 2px solid var(--me); outline-offset: 2px }
@media (prefers-reduced-motion: reduce) { .view { animation: none } .card, .tip, .dock button { transition: none } .card.lift:hover { transform: none } }
@media (max-width: 860px) { .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)) } .bar .chip.src { display: none } }
@media (max-width: 520px) { .who span { display: none } .obar { grid-template-columns: minmax(0, 1fr) } .tile .big { font-size: 22px } .dock button { padding: 9px 11px; font-size: 12.5px } }
"""

JS = r"""
const TIPS = {
  conv: '<span class="t">How a SAFE or note converts</span>It converts at the lower of its cap price and its discount price. "round" means neither beat the round price. Eff. pre is the conversion price times the pre-money share count.',
  bars: '<span class="t">Ownership bars</span>Fully diluted: issued shares, granted options and the unallocated pool. One bar per stage; hover a segment for the holder and percent.',
  bk: '<span class="t">Breakpoints</span>Exit values where some class\'s payout line changes slope: a preference fills up, a class converts to common, a participation cap binds, or an option strike is reached.',
  net: '<span class="t">Options net of strike</span>Options are paid (price per share minus strike) when in the money, and nothing otherwise (treasury method).'
};
const tip = document.getElementById("tip");
let tipFor = null;
function showTip(el) {
  const html = TIPS[el.dataset.tip]; if (!html) return hideTip();
  tipFor = el; tip.innerHTML = html; tip.classList.add("on");
  const r = el.getBoundingClientRect(), t = tip.getBoundingClientRect(), pad = 12;
  let left = Math.max(pad, Math.min(r.left + r.width / 2 - t.width / 2, innerWidth - t.width - pad));
  let top = r.top - t.height - 10; if (top < pad) top = Math.min(r.bottom + 10, innerHeight - t.height - pad);
  tip.style.left = left + "px"; tip.style.top = Math.max(pad, top) + "px";
}
function hideTip() { tipFor = null; tip.classList.remove("on") }
document.addEventListener("pointerover", e => { if (e.pointerType !== "mouse") return; const el = e.target.closest("[data-tip]"); if (el && el !== tipFor) showTip(el); else if (!el && tipFor) hideTip() });
document.addEventListener("click", e => { const el = e.target.closest("[data-tip]"); if (el) { el === tipFor && e.pointerType !== "mouse" ? hideTip() : showTip(el) } else hideTip() });
document.addEventListener("focusin", e => { const el = e.target.closest("[data-tip]"); if (el && e.target === el) showTip(el) });
document.addEventListener("focusout", hideTip);
document.addEventListener("keydown", e => { if (e.key === "Escape") hideTip() });
addEventListener("scroll", hideTip, {passive: true});
const params = new URLSearchParams(location.search);
const root = document.documentElement, themeBtn = document.getElementById("theme");
function applyTheme(t) { if (t === "dark" || t === "light") root.dataset.theme = t; else delete root.dataset.theme; themeBtn.textContent = (effective() === "dark" ? "Light" : "Dark") + " mode" }
function effective() { return root.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light") }
let saved = params.get("theme"); if (!saved) { try { saved = localStorage.getItem("cap-table-theme") } catch (_) {} }
applyTheme(saved);
themeBtn.addEventListener("click", () => { const t = effective() === "dark" ? "light" : "dark"; applyTheme(t); try { localStorage.setItem("cap-table-theme", t) } catch (_) {} });
const views = [...document.querySelectorAll(".view")], buttons = [...document.querySelectorAll(".dock button")];
function show(name, keep) {
  hideTip();
  if (!views.some(v => v.dataset.view === name)) name = "overview";
  views.forEach(v => v.hidden = v.dataset.view !== name);
  buttons.forEach(b => b.dataset.view === name ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  if (!keep) { try { history.replaceState(null, "", location.search + "#" + name) } catch (_) {} scrollTo({top: 0}) }
}
buttons.forEach(b => b.addEventListener("click", () => show(b.dataset.view)));
addEventListener("hashchange", () => show(location.hash.slice(1), true));
show(location.hash.slice(1), true);
"""


def build_html(model: Model, max_exit) -> str:
    max_exit = Fraction(max_exit)
    company = escape(model.scenario.company)
    svg, breaks, keys = waterfall_svg(model, max_exit)
    rounds = ", ".join(escape(r.name) for r in model.rounds) or "no priced rounds"
    unconverted = ""
    if model.outstanding:
        unconverted = ('<p class="hint">Not yet converted (left out of the tables and the waterfall): '
                       + escape(", ".join(c.name for c in model.outstanding)) + "</p>")
    overview = f"""<section class="view" data-view="overview">
  <div class="head"><div><h1>{company}: cap table and dilution</h1>
    <p class="sub">Fully diluted ownership from the starting table through {rounds}, with SAFEs and notes converted at the
    better of cap and discount. Synthetic data; a portfolio model, not legal, tax or investment advice.</p></div>
    <span class="tag">{len(model.rounds)} round(s), {sum(len(r.conversions) for r in model.rounds)} conversion(s)</span></div>
  {_tiles(model)}
  <section class="card panel-card"><h2>Ownership by stage <span class="i" data-tip="bars" tabindex="0">?</span></h2>{ownership_bars(model)}</section>
  <section class="card panel-card solid-read"><h2>Fully diluted cap table after {escape(model.stages()[-1][0])}</h2>{_final_table(model)}{unconverted}</section>
</section>"""
    rounds_view = f"""<section class="view" data-view="rounds" hidden>
  <div class="head"><div><h1>Rounds, conversions and dilution</h1>
  <p class="sub">Price per share is the pre-money valuation over the pre-money fully diluted shares, solved exactly with the
  pool top-up and conversions inside that count (see Method).</p></div></div>
  {_round_cards(model)}
</section>"""
    wf_view = f"""<section class="view" data-view="waterfall" hidden>
  <div class="head"><div><h1>Exit waterfall</h1><p class="sub">Payout by class from $0 to {_short(max_exit)}. Each
  preferred class converts to common when that pays more, solved to a fixed point. Options are net of strike
  <span class="i" data-tip="net" tabindex="0">?</span>.</p></div><span class="tag">{len(breaks)} breakpoints</span></div>
  <section class="card panel-card"><h2>Payout by class <span class="i" data-tip="bk" tabindex="0">?</span></h2>{svg}
  <p class="hint">Numbered markers are breakpoints. Lines are exact payouts at {len(exit_grid(max_exit, 80))} grid points plus every breakpoint.</p></section>
  <section class="card panel-card solid-read"><h2>Breakpoints</h2>{_breaks_list(model, breaks)}</section>
  <section class="card panel-card solid-read"><h2>Payouts at sample exits</h2>{_payout_table(model, max_exit, keys)}
  <p class="hint">pref = takes its liquidation preference, part. = participates, capped = participation cap reached, conv. = converted to common.</p></section>
</section>"""
    method = """<section class="view" data-view="method" hidden>
  <div class="head"><div><h1>Method and limits</h1><p class="sub">How the numbers are made, in plain words.</p></div></div>
  <div class="grid2">
  <section class="card panel-card solid-read"><h2>Rounds</h2><ol class="steps">
    <li>Price per share = pre-money valuation / pre-money fully diluted shares. That share count includes the
      SAFE and note conversion shares and, in <code>pre-money</code> pool mode, the new pool shares.</li>
    <li>The pool top-up makes the unallocated pool equal the target share of the post-round total. In pre-money mode
      it only dilutes existing holders; in post-money mode it dilutes the new investors too.</li>
    <li>Post-money SAFE at the cap: shares = amount / cap of a capitalization that counts all converting
      securities but not the new pool top-up. Pre-money SAFE and default notes: price = cap / (pre-round shares +
      pool increase), not counting other converting securities.</li>
    <li>Everything is linear once each instrument's regime (cap or discount) is fixed, so it is solved exactly
      with fractions, then regimes are re-checked until none changes.</li>
    <li>Shares are rounded down; dropped fractions are reported as residue.</li></ol></section>
  <section class="card panel-card solid-read"><h2>Waterfall</h2><ol class="steps">
    <li>Preferences are paid by seniority tier, pari passu inside a tier.</li>
    <li>The rest goes per share to common, converted and participating preferred, and in-the-money options.</li>
    <li>Participation caps limit total return; the excess is shared by the others.</li>
    <li>Conversion decisions are best responses repeated until no class wants to switch.</li></ol></section>
  <section class="card panel-card solid-read"><h2>Limits</h2><ol class="steps">
    <li>Not legal, tax or investment advice; not reviewed by a lawyer or accountant. Real deal documents control.</li>
    <li>No vesting, no anti-dilution adjustments, no pay-to-play, no dividends, no warrants, no secondary sales.</li>
    <li>All granted options are treated as exercisable at exit.</li></ol></section>
  </div>
</section>"""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{company} cap table</title>
<style>{CSS}</style>
</head>
<body>
<div class="room" aria-hidden="true"><i class="panel"></i><i class="shelf"></i><i class="board"></i><i class="pie"></i><i class="lamp"></i><i class="sofa"></i><i class="plant"></i><i class="table"></i></div>
<div class="app">
  <header class="bar glass">
    <div class="who"><b>CT</b><span>cap-table</span></div>
    <div class="mid"><span class="orb" aria-hidden="true"></span>{company}: ownership, conversions, exit payouts</div>
    <span class="chip src">Synthetic data</span>
    <button type="button" class="chip" id="theme">Dark mode</button>
  </header>
  <main class="stage glass" id="stage">
{overview}
{rounds_view}
{wf_view}
{method}
  </main>
</div>
<nav class="dock glass" aria-label="Views">
  <button type="button" data-view="overview">Overview</button>
  <button type="button" data-view="rounds">Rounds</button>
  <button type="button" data-view="waterfall">Waterfall</button>
  <button type="button" data-view="method">Method</button>
</nav>
<div class="tip" id="tip" role="tooltip"></div>
<script>{JS}</script>
</body>
</html>
"""


__all__ = ["build_html", "ownership_bars", "waterfall_svg", "dec"]
