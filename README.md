# cap-table

Cap table and dilution modeler for startups, standard library only. It converts SAFEs and convertible notes, prices
rounds with the option pool shuffle, and runs exit waterfalls with liquidation preferences and conversion decisions.

> **A portfolio project.** It is not legal, tax or investment advice. It has not been reviewed by a lawyer or an
> accountant. Real deal documents (the SAFE, the note, the charter, the stock purchase agreement) control; where
> they differ from this model, they win. Every company and holder name in this repo is made up.

![Overview, light](docs/overview-light.png)

| Dark theme | Waterfall view |
| --- | --- |
| ![Overview, dark](docs/overview-dark.png) | ![Waterfall](docs/waterfall.png) |

A fourth screenshot, `docs/rounds-dark.png`, shows the per-round conversion and dilution cards. The full report is
`docs/example-report.html` (self-contained: no external fonts, scripts or images; light and dark with a toggle).

## Install and run

```bash
python -m pip install -e ".[dev]"      # Python 3.11+, no runtime dependencies
cap-table demo                          # built-in synthetic company
cap-table demo --html report.html       # glass HTML report
cap-table table examples/post_money_safe.toml -f md
cap-table round examples/note_discount.toml
cap-table waterfall examples/two_class_stack.toml -e 3M -e 15M -e 30M --breakpoints --max 40M
cap-table compare examples/pool_shuffle.toml examples/pool_shuffle_post.toml -e 50M
```

PyPI name: `https://pypi.org/pypi/cap-table/json` returned 404 when checked on 2026-12-05, so the distribution name
`cap-table` was free then. Nothing has been published.

| Command | What it shows |
| --- | --- |
| `table FILE [--stage NAME] [--html PATH]` | Fully diluted table after a stage, ownership by class, ownership by stage |
| `round FILE [--name NAME]` | Price per share, pool shuffle, each conversion (cap price, discount price, regime, effective valuation, residue), dilution per holder |
| `waterfall FILE [-e EXIT ...] [--max X --steps N] [--by class\|holder] [--breakpoints] [--gross]` | Payouts, each preferred class's decision, breakpoints |
| `compare FILE FILE ... [-e EXIT]` | Final ownership, round prices and payouts side by side |
| `demo [--html PATH]` | Everything above for the built-in company |

Every command takes `-f text|csv|json|md`. Amounts accept `25M`, `1.5B`, `250k`.

## Input format (TOML or JSON)

```toml
[company]
name = "Larkspur Fieldworks, Inc."

[[holders]]                      # common by default; give class + invested for existing preferred
name = "Mara Okonkwo-Vale"
shares = 4_500_000

[pool]
unallocated = 400_000
granted = [{ holder = "Staff option grants", shares = 600_000, strike = 0.05 }]

[[safes]]                        # type: post-money | pre-money | uncapped | mfn
investor = "Hollowbrook Angels"
amount = 750_000
type = "post-money"
cap = 8_000_000
discount = 0.0                   # optional
# converts_at = "Series B"       # optional; default is the first priced round

[[notes]]
investor = "Ridgeline Syndicate"
principal = 500_000
rate = 0.06
interest = "simple"              # or "compound" (periods_per_year, default 1)
issue_date = "2025-03-01"        # accrues to the round date; or give accrual_days
cap = 10_000_000
cap_basis = "pre-money"          # or "post-money"
discount = 0.20

[[rounds]]
name = "Series A"
class = "Series A Preferred"
date = "2026-09-01"
pre_money = 24_000_000
pool_target = 0.12               # unallocated pool as a share of the post-round fully diluted total
pool_mode = "pre-money"          # or "post-money"
investors = [{ name = "Northvane Capital", amount = 5_000_000 }]
preference = { multiple = 1, participating = false, seniority = 1 }
# participating = true, participation_cap = 3  -> total return capped at 3x invested
```

Existing preferred classes take terms from `[classes."Name"]` (same keys as `preference`). Higher `seniority` is paid
first; equal numbers are pari passu. See `src/cap_table/demo.toml` and `examples/`.

## Method

### Pricing a round (the pool shuffle)

Let C be the fully diluted shares before the round (issued shares, granted options, unallocated pool), V the
pre-money valuation, M the new money, U the unallocated pool and t the pool target. Unknowns: conversion shares
x_i per SAFE or note, new pool shares N, the pricing basis F (pre-money fully diluted shares) and the post-round
total P. Price per share is `p = V / F`.

```
F = C + sum(x) + N        pool_mode = "pre-money"   (top-up dilutes existing holders only)
F = C + sum(x)            pool_mode = "post-money"  (top-up added after pricing, dilutes the new money too)
P = F + M / p  (+ N in post-money pool mode)
N = t * P - U             (N = 0 if the existing pool already meets the target)
```

The circularity (the pool top-up depends on the post-round total, which depends on the price, which depends on
the pool) is not iterated numerically. For a fixed regime per instrument every equation above is linear, so the
system is solved exactly with `fractions.Fraction` by Gaussian elimination: a closed-form solve per regime.

### Converting SAFEs and notes

Each instrument converts at the **lower** of its cap price and its discount price (`(1 - discount) * p`; with no
discount that is the round price).

| Instrument | Cap price |
| --- | --- |
| Post-money SAFE | `cap / T`, T = C + all conversion shares. Equivalent to owning `amount / cap` of T. T counts other SAFEs and notes but not the new pool top-up. |
| Pre-money SAFE | `cap / (C + N)`: counts the pool increase, not other converting securities. |
| Note | `amount = principal + interest`; cap basis `pre-money` (default, as a pre-money SAFE) or `post-money` (as a post-money SAFE). |
| Uncapped SAFE | discount price only (round price if no discount). |
| MFN SAFE | takes the lowest cap (and that SAFE's basis) and the highest discount among SAFEs listed after it; with none it stays uncapped. |

Regime selection is a fixed point: start every capped instrument on its cap, solve, compare cap and discount
prices, switch any instrument whose other price is lower, and solve again until nothing changes. A cycle (not
seen in tests) falls back to trying every combination and keeping the first one consistent with itself.

Note interest uses actual/365. Simple: `P * r * days / 365`. Compound: whole compounding periods, then simple
interest on the leftover stub period.

The post-money SAFE semantics follow the Y Combinator documents page
(https://www.ycombinator.com/documents, read 2026-12-05): ownership is "the investment amount divided by the
valuation cap", and the post-money cap is measured after all SAFE money and the pre-existing option pool but not
the new money or the new or increased pool in the priced round. That page does not give a price-per-share formula
or say how convertible notes are counted; including notes in T and the pre-money SAFE definition above are this
project's modeling choices, not quotes from a document.

### Rounding

Price per share stays an exact fraction. Conversion shares, investor shares and new pool shares are rounded
**down**. Each conversion and purchase reports the dropped fraction of a share and its cash value ("residue").
Ownership percentages are computed from the whole-share table, so they sum to exactly 100%; the pool target can
miss by less than a share's worth.

### Exit waterfall

1. Preferences: each non-converted preferred class claims `multiple * invested`, paid tier by tier from the highest
   seniority down, pro rata to claims inside a tier.
2. Residual: shared per share by common, converted preferred, participating preferred and in-the-money options.
   A participating class with a cap stops at `cap * invested` total; the excess goes to the others. With options
   net of strike (default, treasury method) an option is in the money when its strike is below the price per share
   and pays `price - strike`; `--gross` treats options as plain shares. The capped set and the in-the-money set are
   iterated until they stop changing.
3. Conversion decisions: non-participating and capped participating classes may convert. Decisions interact, so
   they are found by best response: every class starts on its preference; each class in turn switches if switching
   pays strictly more with the others held fixed; repeat until no class wants to switch (a fixed point, so no class
   gains by switching alone). A cycle falls back to enumerating all combinations. Uncapped participating never
   converts.
4. Breakpoints: payouts are piecewise linear in the exit value. The range is gridded, any piece that is not linear
   for every class is bisected down to $1, and the kink is placed where the straight lines on either side meet.
   Kinks on grid points are found by comparing neighbouring slopes.

Everything uses Fractions, so payouts sum to the exit value exactly.

## Hand-checked examples

`tests/test_hand_checked.py` writes each expected number from separate arithmetic (formulas in the comments), not
from the engine.

| # | Scenario | Hand result |
| --- | --- | --- |
| 1 | 8M founder + 1M pool; $1M post-money SAFE at $10M cap; $5M at $20M pre | T = 9M / 0.9 = 10M, SAFE 1,000,000 sh at $1.00; price $2.00; Series A 2,500,000 sh; founder 64%, SAFE 8%, pool 8%, Series A 20% |
| 2 | $500k note, 8% simple, 365 days, 20% discount, $20M pre-money cap; $3M at $15M pre | interest $40,000; F = 10M / 0.955; price $1.4325; discount $1.146 beats cap $2.00; 471,204 note shares, 2,094,240 new shares. Same note with an $8M cap: $0.80, 675,000 shares |
| 3 | 9M founder + 1M pool; $4M at $16M pre; 20% pool target | pre-money pool: N = 2,000,000, price $1.3333, 3,000,000 new, founder 60%. post-money pool: price $1.60, 2,500,000 new, N = 1,875,000, founder 62.61% |
| 4 | 7M common; Series A 3M sh for $6M | 1x non-participating: max(min(E, 6M), 0.3E), converts above $20M ($6M at $10M, $15M at $50M). Participating: 6M + 0.3(E - 6M) ($7.2M at $10M, $19.2M at $50M). 3x capped: $18M at $50M, converts above $60M ($30M at $100M) |
| 5 | 7M common; Seed 1M sh / $1M; Series A 2M sh / $4M; both 1x non-participating | stacked at $3M: A $3M, Seed $0; pari passu: A $2.4M, Seed $0.6M. At $15M A keeps $4M, Seed converts for $1.375M, common $9.625M. Breakpoints $4M, $5M, $12M, $20M |
| 6 | 9M founders; 1M options at $1 strike | at $5M options get $0; at $20M price is (20M + 1M) / 10M = $2.10, options $1.1M, founders $18.9M; breakpoint $9M |

## Tests

```bash
pytest -q      # 228 tests
ruff check .
```

Hand-checked examples, conversion edge cases (pre-money vs post-money SAFE, MFN, uncapped, discount vs cap flips,
compound interest stubs), property checks over seeded random scenarios (ownership sums to 100% at every stage,
residue under one share, waterfall sums to the exit, class payouts non-decreasing in the exit value, every
conversion decision is a stable best response), breakpoints, CLI and output formats, HTML self-containment, and a
repo scan for the em dash character.

## Evaluation and limits

- **Checked against:** hand arithmetic in the tests only. It has not been compared with any external calculator or
  any real company's cap table, and no lawyer or accountant has reviewed it.
- **Mixed classes:** SAFE and note holders convert into the round's class with a preference equal to what they paid.
  The class converts as one block, so at the conversion breakpoint value can move between holders inside the class
  (new-money holders can get less just above the breakpoint than just below it, while SAFE holders get more). The
  class total stays monotonic. Real charters often create shadow series for SAFE holders; this model does not.
- **Not modeled:** vesting and repurchase, anti-dilution adjustments, pay-to-play, dividends (cumulative or not),
  warrants, secondary sales, redemption rights, pro rata rights, SAFE dissolution or liquidity events before
  conversion (unconverted instruments are listed but left out of the waterfall), side letters, taxes, and fees.
- **Simplifications:** all granted options are treated as exercisable at exit; each pool top-up target is measured
  on unallocated shares only; note interest is actual/365; MFN reads "best terms" as lowest cap plus highest
  discount among later SAFEs, which a real MFN clause may define differently.
- **Rounding:** shares are rounded down; some documents round to the nearest share or fix the price to a number of
  decimals first, which can move results by a share.
- **Equilibrium choice:** when several conversion outcomes are stable, the one reached from "everyone takes the
  preference" is reported.

## Cited sources

- Y Combinator, SAFE documents page: https://www.ycombinator.com/documents (fetched 2026-12-05).
- PyPI JSON API for the name check: https://pypi.org/pypi/cap-table/json (404 on 2026-12-05).

## Related projects

- [loan-amort](https://github.com/chasebuilds/loan-amort): loan amortization schedules and covenant tests

## License

MIT, copyright chasebuilds. See `LICENSE`.
