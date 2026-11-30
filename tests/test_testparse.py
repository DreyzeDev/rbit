import asyncio
import json
import sys

from rbit.testparse import detect_runner, format_report, parse_test_output
from rbit.models import Session
from rbit.storage import StorageManager
from rbit.tools import ToolExecutor

PYTEST = """\
============================= test session starts ==============================
FAILED tests/test_a.py::test_two - assert 1 == 2
ERROR tests/test_b.py::test_boom - RuntimeError: x
tests/test_a.py:12: AssertionError
=========== 1 failed, 3 passed, 1 skipped, 1 error in 0.12s ===========
"""

CARGO = """\
running 2 tests
test a ... ok
test b ... FAILED
failures:
---- b stdout ----
thread 'b' panicked at src/lib.rs:9:5:
assertion failed
test result: FAILED. 1 passed; 1 failed; 0 ignored; 0 measured
"""

GO = """\
--- PASS: TestA (0.00s)
--- FAIL: TestB (0.00s)
    b_test.go:14: want 1 got 2
FAIL
"""

JEST = """\
  ● math › adds
    expect(received).toBe(expected)
      at Object.<anonymous> (src/math.test.js:7:20)
Tests:       1 failed, 4 passed, 5 total
Test Suites: 1 failed, 1 total
"""


def test_pytest_counts_and_failures():
    r = parse_test_output(PYTEST, "pytest -q")
    assert (r["passed"], r["failed"], r["skipped"], r["errors"]) == (3, 1, 1, 1)
    two = [f for f in r["failures"] if f["name"] == "test_two"][0]
    assert two["file"] == "tests/test_a.py" and two["line"] == 12 and "1 == 2" in two["message"]


def test_cargo_go_jest():
    c = parse_test_output(CARGO, "cargo test")
    assert (c["passed"], c["failed"]) == (1, 1) and c["failures"][0]["line"] == 9
    g = parse_test_output(GO, "go test ./...")
    assert (g["passed"], g["failed"]) == (1, 1) and g["failures"][0]["line"] == 14
    j = parse_test_output(JEST, "npx jest")
    assert (j["passed"], j["failed"]) == (4, 1) and j["failures"][0]["file"] == "src/math.test.js"


def test_go_json_events():
    out = "\n".join(json.dumps(e) for e in [
        {"Action": "pass", "Test": "TestA", "Package": "p"}, {"Action": "fail", "Test": "TestB", "Package": "p"}])
    r = parse_test_output(out, "go test -json ./...")
    assert (r["passed"], r["failed"]) == (1, 1)


def test_unknown_and_garbage_never_raise():
    assert parse_test_output("hello", "make check")["runner"] == "unknown"
    assert parse_test_output("\x1b[31mFAILED\x1b[0m ???", "pytest")["runner"] == "pytest"
    assert detect_runner("", "running 1 tests\ntest result: ok. 1 passed;") == "cargo"


def test_failure_list_is_capped():
    out = "\n".join(f"FAILED t.py::t{i} - x" for i in range(80)) + "\n80 failed in 1s"
    r = parse_test_output(out, "pytest")
    assert len(r["failures"]) == 50 and r["truncated"] and "more than 50" in format_report(r)


def _run(ex, **kw):
    return asyncio.run(ex.execute("run_tests", kw))


def test_run_tests_tool_parses_and_goes_through_bash(tmp_path):
    (tmp_path / "test_x.py").write_text("def test_ok():\n    assert True\n\ndef test_bad():\n    assert 1 == 2\n")
    ex = ToolExecutor(workspace=tmp_path, session=Session(), storage=StorageManager(tmp_path))
    ex.always_allow_bash = True
    res = _run(ex, command=f"{sys.executable} -m pytest -q")
    assert not res.ok and res.summary.startswith("pytest: 1 passed, 1 failed")
    assert "FAIL test_bad" in res.output and "--- raw output ---" in res.output


def test_run_tests_rejects_shell_in_filter_and_respects_readonly(tmp_path):
    ex = ToolExecutor(workspace=tmp_path, session=Session(), storage=StorageManager(tmp_path))
    ex.always_allow_bash = True
    assert _run(ex, command="pytest", filter="a; rm -rf x").summary == "bad filter"
    ex.session_readonly = True
    assert "read-only" in _run(ex, command="pytest").summary
