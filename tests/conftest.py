from pathlib import Path

import pytest

from cap_table import load, run

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


@pytest.fixture
def example():
    def _load(name):
        return run(load(EXAMPLES / name))

    return _load
