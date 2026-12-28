"""DLQ-110: the parallel run must cover the same tests and combine all their measurements."""

import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import coverage
import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_shards_balance_router_setups_and_parametrized_cases_in_any_collection_order():
    from scripts.ci_shards import partition

    items = [SimpleNamespace(nodeid=f"tests/a.py::test_it[{n}]",
                             fixturenames=["router_factory"] if n < 13 else [])
             for n in range(31)]
    shards = partition(items, 4)
    assert sorted(item.nodeid for shard in shards for item in shard) == sorted(item.nodeid for item in items)
    assert sorted(map(len, shards)) == [7, 8, 8, 8]
    assert sorted(sum("router_factory" in item.fixturenames for item in shard) for shard in shards) == [3, 3, 3, 4]
    for shard, reversed_shard in zip(shards, partition(items[::-1], 4), strict=True):
        assert shard == reversed_shard[::-1]  # Stable membership, original order within a worker.


def test_an_incomplete_or_duplicated_selection_fails_even_when_counts_match():
    from scripts.ci_shards import check_selection

    check_selection(["a", "b"], [["b"], ["a"]])
    for shards in ([["a"], []], [["a"], ["a"]], [["a", "b"], ["c"]]):
        with pytest.raises(ValueError, match="collection"):
            check_selection(["a", "b"], shards)


@pytest.mark.parametrize("fail", [False, True])
def test_parallel_run_propagates_one_failure_and_combines_distinct_lines(tmp_path, fail):
    # A tiny independent suite. Both workers must finish, even when the first one fails.
    (tmp_path / "sample.py").write_text("def left():\n    return 1\n\ndef right():\n    return 2\n")
    (tmp_path / "test_sample.py").write_text(
        "import sample\n"
        f"def test_left():\n    assert sample.left() == {0 if fail else 1}\n"
        "def test_right():\n    assert sample.right() == 2\n"
    )
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    for key in ("PYTEST_ADDOPTS", "COVERAGE_FILE"):
        env.pop(key, None)
    result = subprocess.run(
        [sys.executable, "-m", "scripts.ci_shards", "2", "shards",
         sys.executable, "-m", "coverage", "run", "-m", "pytest", "-q"],
        cwd=tmp_path, env=env, text=True, capture_output=True, timeout=60,
    )
    log = result.stdout + result.stderr
    assert (result.returncode != 0) == fail, log
    assert log.count("1 passed") == (1 if fail else 2), log
    if fail:
        assert "test_left" in log
        return
    subprocess.run([sys.executable, "-m", "coverage", "combine", "shards"],
                   cwd=tmp_path, env=env, check=True, timeout=30)
    data = coverage.CoverageData(basename=str(tmp_path / ".coverage"))
    data.read()
    assert {2, 5} <= set(data.lines(str(tmp_path / "sample.py")))
