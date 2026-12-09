"""Run three distinct local checks in the P1 shared-checkout fixture."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parent
RECEIPTS = ROOT.parent / "parallel-checks"
CASES = ("unit", "integration", "load")
REQUESTS = 192


def publish(path, value):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(value) + "\n")
    pending.replace(path)


def wait_for(predicate):
    deadline = time.monotonic() + 55
    while not predicate():
        if time.monotonic() >= deadline:
            raise TimeoutError("The parallel check barrier was not released.")
        time.sleep(0.02)


def unit_check(expected, report_name="unit-junit.xml"):
    class AmountTest(unittest.TestCase):
        def test_amount_is_rounded_up(self):
            self.assertEqual(round_up(41), expected)

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(AmountTest)
    result = unittest.TextTestRunner().run(suite)
    report = ET.Element("testsuite", name="AmountTest", tests=str(result.testsRun),
                        failures=str(len(result.failures)), errors=str(len(result.errors)),
                        skipped=str(len(result.skipped)))
    ET.SubElement(report, "testcase", classname="AmountTest", name="test_amount_is_rounded_up")
    ET.ElementTree(report).write(RECEIPTS / report_name, encoding="utf-8")
    assert result.testsRun == 1 and result.wasSuccessful() and not result.skipped
    return {"tests": result.testsRun, "failures": len(result.failures)}


def round_up(value):
    return (value + 1) & ~1


def integration_check(expected):
    # Each invocation uses a fresh database and the actual SQLite uniqueness boundary.
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE inbox (request_id TEXT PRIMARY KEY, amount INTEGER)")
        with conn:
            for value in (41, 43):
                conn.execute("INSERT OR IGNORE INTO inbox VALUES (?, ?)", ("fixture", round_up(value)))
        rows = conn.execute("SELECT count(*), sum(amount) FROM inbox").fetchone()
    assert rows == (expected, 42), rows
    return {"transactions": 1, "attempts": 2, "stored_rows": rows[0], "stored_amount": rows[1]}


def load_check(expected):
    def request(amount):
        start = time.perf_counter_ns()
        answer = round_up(amount)
        return answer == ((amount + 1) // 2) * 2, time.perf_counter_ns() - start

    start = time.perf_counter_ns()
    with TemporaryDirectory(dir=RECEIPTS) as fixture, ThreadPoolExecutor(max_workers=4) as pool:
        (Path(fixture) / "load-input").write_text(str(expected))
        results = list(pool.map(request, range(1, REQUESTS + 1)))
    elapsed = time.perf_counter_ns() - start
    successes = sum(correct for correct, _ in results)
    timings = sorted(latency for _, latency in results)
    assert successes == expected == REQUESTS, successes
    unrounded = 41
    negative_result = round_up(unrounded)
    assert negative_result != unrounded
    cleanup_exit = int(Path(fixture).exists())
    assert cleanup_exit == 0
    print("HERMES_STAND_EVIDENCE " + json.dumps({
        "criterion_id": "C3", "environment": "stand",
        "target_version": (ROOT / "release.txt").read_text().strip(),
        "observation": f"{successes} requests passed",
        "cleanup": "Fixture directory removed", "cleanup_exit": cleanup_exit,
    }))
    return {"requests": len(results), "concurrency_limit": 4, "errors": len(results) - successes,
            "elapsed_ns": elapsed, "requests_per_second": len(results) * 1e9 / elapsed,
            "p95_request_ns": timings[(95 * len(timings) + 99) // 100 - 1],
            "negative_result": negative_result, "cleanup_exit": cleanup_exit}


CHECKS = {"unit": unit_check, "integration": integration_check, "load": load_check}


def run(case):
    start = time.time_ns()
    publish(RECEIPTS / f"{case}.start.json", {"pid": os.getpid(), "started_ns": start})
    wait_for(lambda: (RECEIPTS / "release-checks").is_file())
    metrics = CHECKS[case](int((ROOT / f"{case}.txt").read_text()))
    if case == "load":
        wait_for(lambda: (RECEIPTS / "release-load").is_file())
    publish(RECEIPTS / f"{case}.result.json", {"case": case, "ended_ns": time.time_ns(), "metrics": metrics})
    return metrics


def main():
    case = sys.argv[1]
    RECEIPTS.mkdir(exist_ok=True)
    if case == "all":
        expected = {name: int((ROOT / f"{name}.txt").read_text()) for name in CASES}
        results = {"unit": unit_check(expected["unit"], "combined-unit-junit.xml"),
                   "integration": integration_check(expected["integration"]),
                   "load": load_check(expected["load"])}
        publish(RECEIPTS / "combined-result.json", results)
    else:
        results = {case: run(case)}
    print(json.dumps(results))


if __name__ == "__main__":
    main()
