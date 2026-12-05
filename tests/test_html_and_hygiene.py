import os
import re
from pathlib import Path

from cap_table import run
from cap_table.cli import default_max, demo_scenario
from cap_table.html_report import build_html

ROOT = Path(__file__).resolve().parents[1]


def demo_html():
    m = run(demo_scenario())
    return build_html(m, default_max(m))


def test_html_is_self_contained():
    html = demo_html()
    assert not re.search(r"https?://", html)
    assert "<link" not in html
    assert not re.search(r"""\ssrc\s*=""", html)
    assert "@import" not in html and "url(" not in html


def test_html_has_both_themes_toggle_and_reduced_motion():
    html = demo_html()
    assert "prefers-color-scheme: dark" in html
    assert ':root[data-theme="dark"]' in html
    assert ':root:not([data-theme="light"])' in html
    assert "prefers-reduced-motion: reduce" in html
    assert 'id="theme"' in html


def test_html_has_views_bars_and_chart():
    html = demo_html()
    for view in ("overview", "rounds", "waterfall", "method"):
        assert f'data-view="{view}"' in html
    assert html.count('class="obar"') == 3  # Start, Series A, Series B
    assert "<svg" in html and 'class="bk"' in html
    assert "Larkspur Fieldworks" in html


def test_html_escapes_names():
    from cap_table import scenario_from_dict

    m = run(scenario_from_dict({"company": {"name": "<script>x</script>"},
                                "holders": [{"name": "A & B <i>", "shares": 10}]}))
    html = build_html(m, 1000)
    assert "<script>x</script>" not in html
    assert "A &amp; B &lt;i&gt;" in html


def test_example_report_matches_generator():
    saved = (ROOT / "docs" / "example-report.html").read_text(encoding="utf-8")
    assert saved == demo_html()


SKIP_DIRS = {"venv", ".venv", "env", "build", "dist", "node_modules", "__pycache__"}
TEXT_EXT = {".py", ".md", ".toml", ".json", ".yml", ".yaml", ".txt", ".html", ".cfg", ".ini", ""}


def test_no_em_dash_anywhere():
    bad = chr(0x2014)
    hits = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")
                       and not d.endswith(".egg-info")] + [d for d in dirnames if d == ".github"]
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix.lower() not in TEXT_EXT and name not in {".gitattributes", ".gitignore", "LICENSE"}:
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if bad in text:
                hits.append(str(p.relative_to(ROOT)))
    assert hits == []


def test_hygiene_scan_covers_github_and_dotfiles():
    assert (ROOT / ".github" / "workflows" / "ci.yml").exists()
    assert (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines() == ["* text=auto eol=lf", "*.png binary"]


def test_ci_workflow_shape():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in ci
    assert "actions/checkout@v7" in ci and "actions/setup-python@v7" in ci
    assert '"3.11", "3.14"' in ci and "ubuntu-latest, windows-latest" in ci
    assert 'pip install -e ".[dev]"' in ci and "ruff check ." in ci and "pytest -q" in ci
