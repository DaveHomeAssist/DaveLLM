"""Run the CI coverage command in parallel on one runner, then verify the pytest selections."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

import coverage
import pytest


def partition(items: list[pytest.Item], count: int) -> list[list[pytest.Item]]:
    # router_factory reloads the application. Spread those setups and each group of
    # parametrized cases round robin, then retain pytest's order within each shard.
    order = sorted(range(len(items)), key=lambda i: ("router_factory" in items[i].fixturenames, items[i].nodeid))
    owner = {index: rank % count for rank, index in enumerate(order)}
    shards = [[] for _ in range(count)]
    for index, item in enumerate(items):
        shards[owner[index]].append(item)
    return shards


def check_selection(expected: list[str], selections: list[list[str]]) -> None:
    collected = Counter(expected)
    actual = Counter(node for selection in selections for node in selection)
    if actual != collected:
        raise ValueError(
            "Shard selections differ from the full pytest collection: "
            f"{(collected - actual).total()} missing, {(actual - collected).total()} extra"
        )


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """Loaded only in the worker processes via pytest's -p option."""
    index = int(os.environ["CI_SHARD_INDEX"])
    directory = Path(os.environ["COVERAGE_FILE"]).parent
    if index == 0:
        (directory / "collection.json").write_text(json.dumps([item.nodeid for item in items]))
    shards = partition(items, int(os.environ["CI_SHARD_COUNT"]))
    items[:] = shards.pop(index)
    config.hook.pytest_deselected(items=[item for shard in shards for item in shard])


def pytest_collection_finish(session):
    path = Path(os.environ["COVERAGE_FILE"]).parent / f"{os.environ['CI_SHARD_INDEX']}.json"
    path.write_text(json.dumps([item.nodeid for item in session.items]))


def run_shards(count: int, directory: Path, command: list[str]) -> None:
    directory.mkdir()

    def run(index):
        worker = directory / str(index)
        worker.mkdir()
        env = dict(os.environ, CI_SHARD_INDEX=str(index), CI_SHARD_COUNT=str(count),
                   COVERAGE_FILE=str(directory / f".coverage.{index}"),
                   HYPOTHESIS_STORAGE_DIRECTORY=str(worker / "hypothesis"))
        return subprocess.run(
            [*command, "-p", "scripts.ci_shards", "-o", f"cache_dir={worker / 'cache'}",
             f"--basetemp={worker / 'tmp'}"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )

    # Drain every worker, including on failure. Keep tracebacks from different workers separate.
    failed = []
    with ThreadPoolExecutor(max_workers=count) as pool:
        for index, result in enumerate(pool.map(run, range(count))):
            print(f"Shard {index + 1}/{count}", result.stdout, sep="\n", flush=True)
            if result.returncode:
                failed.append(index + 1)
    if failed:
        raise SystemExit(f"Failed pytest shards: {failed}")

    expected = json.loads((directory / "collection.json").read_text())
    check_selection(expected, [json.loads((directory / f"{i}.json").read_text()) for i in range(count)])
    for index in range(count):
        data = coverage.CoverageData(basename=str(directory / f".coverage.{index}"))
        data.read()
        if not data.measured_files():
            raise SystemExit(f"Missing coverage for shard {index + 1}")
    print(f"Verified all {len(expected)} collected cases across {count} shards.")


if __name__ == "__main__":
    run_shards(int(sys.argv[1]), Path(sys.argv[2]).resolve(), sys.argv[3:])
