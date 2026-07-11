import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

EXAMPLE = REPO_ROOT / "examples" / "simple_spool" / "demo_spool.pcf"
SPLIT_A = REPO_ROOT / "examples" / "split_merge_demo" / "lower_run.pcf"
SPLIT_B = REPO_ROOT / "examples" / "split_merge_demo" / "upper_riser.pcf"


@pytest.fixture
def example_path() -> Path:
    return EXAMPLE


@pytest.fixture
def example_doc():
    from pcf import load

    return load(EXAMPLE)


@pytest.fixture
def split_paths() -> tuple[Path, Path]:
    return SPLIT_A, SPLIT_B
