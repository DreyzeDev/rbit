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


def _ex(tmp_path):
    ex = ToolExecutor(workspace=tmp_path, session=Session(), storage=StorageManager(tmp_path))
    ex.always_allow_bash = True
    return ex


def test_background_job_logs_wait_and_stop(tmp_path):
    import pytest

    if sys.platform == "win32":
        pytest.skip("job logs are POSIX only")

    async def go():
        ex = _ex(tmp_path)
        started = await ex.execute("bash", {"command": "echo booting; echo READY; sleep 30", "background": True})
        assert started.ok and "job 1" in started.summary
        waited = await ex.execute("job", {"action": "wait", "id": 1, "match": "READY", "timeout": 10})
        assert waited.ok and "log matched" in waited.summary and "booting" in waited.output
        listed = await ex.execute("job", {"action": "list"})
        assert "running" in listed.output
        stopped = await ex.execute("job", {"action": "stop", "id": 1})
        assert stopped.summary == "job 1 stopped"
        return await ex.execute("job", {"action": "logs", "id": 1})

    logs = asyncio.run(go())
    assert "exited" in logs.summary and "READY" in logs.output


def test_job_wait_for_port_reports_exit_and_timeout(tmp_path):
    import pytest

    if sys.platform == "win32":
        pytest.skip("job logs are POSIX only")

    async def go():
        ex = _ex(tmp_path)
        await ex.execute("bash", {"command": "exit 3", "background": True})
        done = await ex.execute("job", {"action": "wait", "id": 1, "port": 9, "timeout": 5})
        await ex.execute("bash", {"command": "sleep 30", "background": True})
        slow = await ex.execute("job", {"action": "wait", "id": 2, "match": "never", "timeout": 1})
        bad = await ex.execute("job", {"action": "wait", "id": 2, "match": "("})
        missing = await ex.execute("job", {"action": "logs", "id": 99})
        await ex.terminate_background()
        return done, slow, bad, missing

    done, slow, bad, missing = asyncio.run(go())
    assert not done.ok and "exited 3" in done.summary
    assert not slow.ok and "not ready" in slow.summary
    assert bad.summary == "bad match" and not missing.ok


def test_parse_conflict_blocks_handles_diff3_and_unterminated():
    from rbit.tools import parse_conflict_blocks

    lines = ["a", "<<<<<<< HEAD", "x", "||||||| base", "b", "=======", "y", "z", ">>>>>>> feature", "tail",
             "<<<<<<< HEAD", "open"]
    blocks = parse_conflict_blocks(lines)
    assert blocks == [(2, 9, "HEAD", "feature", ["x"], ["y", "z"])]


def test_git_conflicts_and_listing_actions(tmp_path):
    import subprocess

    def git(*a):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=tmp_path, check=True,
                       capture_output=True)

    git("init", "-q", "-b", "main")
    (tmp_path / "f.txt").write_text("one\n")
    git("add", ".")
    git("commit", "-qm", "base")
    git("checkout", "-qb", "side")
    (tmp_path / "f.txt").write_text("side\n")
    git("commit", "-qam", "side")
    git("checkout", "-q", "main")
    (tmp_path / "f.txt").write_text("main\n")
    git("commit", "-qam", "main")
    subprocess.run(["git", "merge", "side"], cwd=tmp_path, capture_output=True)

    async def go():
        ex = _ex(tmp_path)
        return [await ex.execute("git", {"action": a}) for a in ("conflicts", "branches", "stash_list", "reflog")]

    conflicts, branches, stash, reflog = asyncio.run(go())
    assert conflicts.summary == "1 conflict(s) in 1 file(s)"
    assert "f.txt:1-5" in conflicts.output and "ours:   main" in conflicts.output and "theirs: side" in conflicts.output
    assert branches.ok and "side" in branches.output and stash.ok and reflog.ok


def test_shell_normalisation_reaches_a_fixpoint_for_lone_escape_tokens():
    from rbit.tools import normalize_shell_statement

    for cmd in ('\\"0', "\\ 0", "\\ sudo rm -rf x", "'' sudo rm x"):
        once = normalize_shell_statement(cmd)
        assert normalize_shell_statement(once) == once
    assert normalize_shell_statement("\\ sudo rm -rf x") == "rm -rf x"


def test_job_wait_sees_a_match_that_scrolled_past_the_last_lines(tmp_path):
    import pytest

    if sys.platform == "win32":
        pytest.skip("job logs are POSIX only")

    async def go():
        ex = _ex(tmp_path)
        await ex.execute("bash", {"command": "echo READY; seq 1 500; sleep 20", "background": True})
        await asyncio.sleep(1)
        res = await ex.execute("job", {"action": "wait", "id": 1, "match": "READY", "timeout": 5})
        await ex.terminate_background()
        return res

    assert asyncio.run(go()).ok


def test_git_conflicts_from_a_subdirectory_workspace(tmp_path):
    import subprocess

    def git(*a):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=tmp_path, check=True,
                       capture_output=True)

    sub = tmp_path / "pkg"
    sub.mkdir()
    git("init", "-q", "-b", "main")
    (sub / "f.txt").write_text("one\n")
    git("add", ".")
    git("commit", "-qm", "base")
    git("checkout", "-qb", "side")
    (sub / "f.txt").write_text("side\n")
    git("commit", "-qam", "side")
    git("checkout", "-q", "main")
    (sub / "f.txt").write_text("main\n")
    git("commit", "-qam", "main")
    subprocess.run(["git", "merge", "side"], cwd=tmp_path, capture_output=True)
    res = asyncio.run(_ex(sub).execute("git", {"action": "conflicts"}))
    assert res.summary == "1 conflict(s) in 1 file(s)", res.output


def test_sql_tool_is_read_only(tmp_path):
    import sqlite3

    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.execute("create table t (id integer, name text)")
    con.executemany("insert into t values (?, ?)", [(i, f"n{i}") for i in range(300)])
    con.commit()
    con.close()
    ex = _ex(tmp_path)

    def sql(query, **kw):
        return asyncio.run(ex.execute("sql", {"database": "app.db", "query": query, **kw}))

    ok = sql("select id, name from t order by id", limit=3)
    assert ok.ok and ok.summary == "sql · 3 row(s)" and "n2" in ok.output and "more rows" in ok.output
    assert sql("select count(*) from t").output.count("300") == 1
    for bad in ("delete from t", "drop table t", "attach database 'x.db' as x", "pragma writable_schema=1",
                "select 1; delete from t", "insert into t values (1, 'x')", "vacuum into 'copy.db'"):
        res = sql(bad)
        assert not res.ok, bad
    assert sqlite3.connect(db).execute("select count(*) from t").fetchone()[0] == 300
    assert not (tmp_path / "copy.db").exists() and not (tmp_path / "x.db").exists()
    missing = asyncio.run(ex.execute("sql", {"database": "nope.db", "query": "select 1"}))
    assert not missing.ok and "not found" in missing.summary


def test_plaintext_secret_warnings_name_the_key_but_never_the_value():
    from rbit.configcheck import plaintext_secret_warnings

    cfg = {
        "api_key": "sk-live-1234567890",
        "profiles": {"work": {"api_key": "keyring"}, "alt": {"token": "abcdefghijkl"}},
        "mcp": {"srv": {"env": {"GITHUB_TOKEN": "$GITHUB_TOKEN"}, "headers": {"Authorization": "Bearer aaaaaaaaaaaa"}}},
        "model": "x",
    }
    warns = plaintext_secret_warnings(cfg)
    joined = "\n".join(warns)
    assert "`api_key`" in joined and "profiles.alt.token" in joined and "mcp.srv.headers.Authorization" in joined
    assert "keyring" not in joined.replace("(keyring)", "") and "GITHUB_TOKEN" not in joined
    assert "sk-live" not in joined and "abcdefghijkl" not in joined and "aaaaaaaa" not in joined
    assert plaintext_secret_warnings({"api_key": "keyring", "x": [1, {"y": 2}]}) == []


def test_tool_arguments_are_repaired_but_never_completed():
    from rbit.toolargs import load_tool_args

    ok = {"path": "a.py", "n": 1}
    assert load_tool_args('{"path": "a.py", "n": 1}') == (ok, "")
    assert load_tool_args('```json\n{"path": "a.py", "n": 1}\n```')[0] == ok
    assert load_tool_args('{"path": "a.py", "n": 1,}')[0] == ok
    assert load_tool_args('Sure! {"path": "a.py", "n": 1} done')[0] == ok
    assert load_tool_args('"{\\"path\\": \\"a.py\\", \\"n\\": 1}"')[0] == ok
    py, note = load_tool_args("{'a': 1}")
    assert py is None and note == ""
    lit, note = load_tool_args('{"a": True, "b": None, "c": "True, }"}')
    assert lit == {"a": True, "b": None, "c": "True, }"} and "Python literals" in note
    # text inside strings is never touched
    assert load_tool_args('{"c": "x,}", }')[0] == {"c": "x,}"}
    # cut-off or non-object input stays invalid
    for bad in ('{"path": "a.py", "content": "half', '{"a": [1, 2', "[1, 2]", "null", "no json here"):
        assert load_tool_args(bad)[0] is None, bad
    assert load_tool_args("") == ({}, "") and load_tool_args(None) == ({}, "")


def test_engine_accepts_repaired_arguments_and_still_flags_truncated_ones():
    from rbit.agent import AgentEngine

    assert AgentEngine._parse_tool_args('{"a": 1,}') == {"a": 1}
    assert not AgentEngine._tool_args_invalid('```json\n{"a": 1}\n```')
    assert AgentEngine._tool_args_invalid('{"a": "cut')


def test_repo_map_ranks_the_most_imported_files_first():
    from rbit.repomap import build_repo_map

    src = {
        "pkg/core.py": "class Engine:\n    def run(self): ...\n    def stop(self): ...\n\ndef helper(): ...\n",
        "pkg/__init__.py": "",
        "pkg/a.py": "from .core import Engine\nimport pkg.core\n",
        "pkg/b.py": "from pkg import core\ndef b(): ...\n",
        "pkg/leaf.py": "def lonely(): ...\n",
        "tests/test_core.py": "from pkg.core import Engine\ndef test_x(): ...\n",
        "web/util.ts": "export function fmt() {}\nexport const X = 1\n",
        "web/app.ts": "import { fmt } from './util'\nexport class App {}\n",
        "web/page.tsx": "import { fmt } from './util.js'\nimport App from './app'\nexport default function Page() {}\n",
        "broken.py": "def (:\n",
    }
    out = build_repo_map(sorted(src), lambda p: src.get(p), budget_chars=4000)
    lines = out.splitlines()
    assert lines[0].startswith("pkg/core.py (imported by 3)") and "class Engine(run, stop)" in lines[0] and "def helper" in lines[0]
    assert any(ln.startswith("web/util.ts (imported by 2)") and "export fmt" in ln for ln in lines)
    assert lines.index(next(ln for ln in lines if ln.startswith("tests/test_core.py"))) > lines.index(
        next(ln for ln in lines if ln.startswith("pkg/leaf.py")))
    assert not any(ln.startswith("broken.py") for ln in lines)
    narrow = build_repo_map(sorted(src), lambda p: src.get(p), prefix="web/")
    assert "pkg/" not in narrow and narrow.startswith("web/util.ts")
    tiny = build_repo_map(sorted(src), lambda p: src.get(p), budget_chars=60)
    assert "more file(s)" in tiny


def test_repo_map_tool_skips_secret_files_and_respects_prefix(tmp_path):
    (tmp_path / "m.py").write_text("def visible(): ...\n")
    (tmp_path / "secrets.py").write_text("API_KEY = 'x'\ndef leaked_name(): ...\n")
    (tmp_path / ".env").write_text("TOKEN=abc\n")
    res = asyncio.run(_ex(tmp_path).execute("repo_map", {}))
    assert res.ok and "def visible" in res.output and ".env" not in res.output


def test_review_fixes_for_toolargs_repomap_and_config_warnings():
    from rbit.configcheck import plaintext_secret_warnings
    from rbit.repomap import build_repo_map
    from rbit.toolargs import load_tool_args

    assert load_tool_args('{"a": 1}{"b": 2}')[0] is None
    assert load_tool_args('{"a": 1} ok')[0] == {"a": 1}
    # a bare stdlib-style name must not link to a nested local module of the same name
    src = {"pkg/types.py": "class T: ...\n", "pkg/x.py": "import types\n", "pkg/y.py": "import pkg.types\n"}
    out = build_repo_map(sorted(src), lambda p: src.get(p))
    assert "pkg/types.py (imported by 1)" in out
    assert plaintext_secret_warnings({"api_key_env": "OPENAI_API_KEY", "token_file": "~/.tok", "api_key": "OPENAI_API_KEY"}) == []


def test_repo_map_prefix_keeps_leading_dots(tmp_path):
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "m.py").write_text("def inside(): ...\n")
    (tmp_path / "other.py").write_text("def outside(): ...\n")
    ex = _ex(tmp_path)
    res = asyncio.run(ex.execute("repo_map", {"path": "./.hidden"}))
    assert "def outside" not in res.output


def test_tokenize_splits_identifiers():
    from rbit.search_index import tokenize

    assert tokenize("parseToolArgs") == ["parse", "tool", "args"]
    assert tokenize("parse_tool_args HTTPServer v2") == ["parse", "tool", "args", "http", "server"]


def test_search_ranks_definitions_and_refreshes_incrementally(tmp_path):
    (tmp_path / "retry.py").write_text(
        "import time\n\ndef retry_failed_request(call, attempts=3):\n    for i in range(attempts):\n"
        "        try:\n            return call()\n        except Exception:\n            time.sleep(i)\n")
    (tmp_path / "other.py").write_text("def unrelated():\n    return 'a request is mentioned here once'\n")
    (tmp_path / "blob.bin").write_bytes(b"\0\1\2retry")
    (tmp_path / ".env").write_text("RETRY_TOKEN=abc\n")
    ex = _ex(tmp_path)

    def search(q, **kw):
        return asyncio.run(ex.execute("search", {"query": q, **kw}))

    res = search("retry failed request")
    assert res.ok and res.output.splitlines()[0].startswith("retry.py:1-8")
    assert ".env" not in res.output and "blob.bin" not in res.output
    assert search("zzzz nothing").summary == "search · 0 hit(s)"
    (tmp_path / "late.py").write_text("def brand_new_widget_factory():\n    pass\n")
    ex.invalidate_file_cache()
    assert "late.py" in search("widget factory").output  # picked up without rebuilding everything
    (tmp_path / "late.py").unlink()
    ex.invalidate_file_cache()
    assert "late.py" not in search("widget factory").output
    assert not search("").ok
    assert "other.py" not in search("request", path="retry").output  # prefix narrows


def test_mermaid_import_graph_and_checker():
    from rbit.diagram import check_mermaid, imports_to_mermaid

    edges = {("pkg/a.py", "pkg/core.py"), ("pkg/b.py", "pkg/core.py"), ("web/app.ts", "web/util.ts"), ("x.py", "pkg/core.py")}
    out = imports_to_mermaid(edges)
    assert out.startswith("flowchart LR") and 'subgraph n_pkg["pkg/"]' in out
    assert "n_pkg_a_py --> n_pkg_core_py" in out and check_mermaid(out) == []
    narrow = imports_to_mermaid(edges, prefix="web/")
    assert "pkg" not in narrow and "n_web_app_ts --> n_web_util_ts" in narrow
    small = imports_to_mermaid(edges, max_nodes=2)
    assert "omitted" in small
    assert "no imports" in imports_to_mermaid(set())
    assert check_mermaid("```mermaid\nflowchart LR\n```")[0].startswith("remove the code fence")
    assert "unknown diagram type" in check_mermaid("flow A-->B")[0]
    assert any("unbalanced" in p for p in check_mermaid('flowchart LR\n  A["x --> B'))
    assert any("subgraph" in p for p in check_mermaid("flowchart LR\n  subgraph a\n  A --> B"))
    assert check_mermaid("sequenceDiagram\n  A->>B: hi") == []


def test_diagram_tool_draws_the_real_imports(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "core.py").write_text("def f(): ...\n")
    (tmp_path / "pkg" / "a.py").write_text("from .core import f\n")
    ex = _ex(tmp_path)
    res = asyncio.run(ex.execute("diagram", {"action": "imports"}))
    assert res.ok and "n_pkg_a_py --> n_pkg_core_py" in res.output
    bad = asyncio.run(ex.execute("diagram", {"action": "check", "source": "flowchart LR\n  A[\"x"}))
    assert not bad.ok
    assert not asyncio.run(ex.execute("diagram", {"action": "nope"})).ok


def test_search_index_survives_parallel_refresh_and_search():
    import threading

    from rbit.search_index import SearchIndex

    index = SearchIndex()
    errors: list[BaseException] = []

    def worker(n: int) -> None:
        try:
            for i in range(60):
                files = [(f"f{(n * 7 + i + k) % 40}.py", (float(i), 1)) for k in range(25)]
                index.refresh(files, lambda p: f"def func_{p[:-3]}():\n    return 'widget {n}'\n")
                index.search("widget func", limit=3)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors


def test_diagram_labels_never_contain_a_double_quote():
    from rbit.diagram import check_mermaid, imports_to_mermaid

    out = imports_to_mermaid({('d/a"b.py', "d/c.py")})
    assert check_mermaid(out) == [] and 'a"b' not in out


def test_parse_cprofile_output():
    from rbit.profiling import format_profile, parse_cprofile

    out = """hello from the script
         1234 function calls (1200 primitive calls) in 0.512 seconds

   Ordered by: cumulative time

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
        1    0.001    0.001    0.512    0.512 slow.py:1(<module>)
      200    0.400    0.002    0.400    0.002 slow.py:5(crunch)
"""
    parsed = parse_cprofile(out, top=5)
    assert parsed["calls"] == 1234 and parsed["total_seconds"] == 0.512 and parsed["program_output"] == "hello from the script"
    assert [r["where"] for r in parsed["rows"]] == ["slow.py:1(<module>)", "slow.py:5(crunch)"]
    assert "crunch" in format_profile(parsed, "cumulative")
    assert parse_cprofile("Traceback ...", 5)["rows"] == []


def test_profile_tool_finds_the_hot_function(tmp_path):
    (tmp_path / "slow.py").write_text(
        "def crunch(n):\n    return sum(i * i for i in range(n))\n\nfor _ in range(30):\n    crunch(20000)\nprint('done')\n")
    ex = _ex(tmp_path)
    res = asyncio.run(ex.execute("profile", {"script": "slow.py", "top": 6}))
    assert res.ok and res.summary.startswith("profile ·") and "crunch" in res.output and "done" in res.output
    assert not asyncio.run(ex.execute("profile", {"script": "slow.txt"})).ok
    assert not asyncio.run(ex.execute("profile", {"script": "missing.py"})).ok
    ex.session_readonly = True
    assert "read-only" in asyncio.run(ex.execute("profile", {"script": "slow.py"})).summary


def test_default_max_output_tokens_follows_the_model_family():
    from rbit.models import default_max_output_tokens as d

    assert d("claude-3-opus-20240229") == 4096 and d("anthropic/claude-3-haiku") == 4096
    assert d("claude-3-5-sonnet-latest") == 8192 and d("claude-3.5-haiku") == 8192
    assert d("claude-sonnet-4-5") == 16000 and d("claude-opus-4-1") == 16000 and d("claude-3-7-sonnet") == 16000
    assert d("gemini-1.5-pro") == 8192 and d("gemini-2.0-flash") == 8192 and d("models/gemini-2.5-pro") == 32768
    assert d("something-else") == 8192 and d("") == 8192


def test_rename_identifier_changes_names_only():
    from rbit.codemod import rename_identifier, valid_identifier

    src = ('def old(x):\n    """old docs"""\n    return old_value + old(x - 1)  # old again\n\n'
           'class K:\n    def run(self):\n        return mod.old(self.old, old=1)\n\n__all__ = ["old"]\nf"{old}"\n')
    out, n, in_strings = rename_identifier(src, "old", "fresh")
    assert n in (5, 6), out  # def, recursive call, mod.old, self.old, old=1 (+ the f-string expression on 3.12+)
    assert "def fresh(x)" in out and "old_value" in out and '"old docs"' not in out.replace('"""old docs"""', "")
    assert "# old again" in out and '__all__ = ["old"]' in out and in_strings >= 2
    assert valid_identifier("x_1") and not valid_identifier("class") and not valid_identifier("a-b")


def test_codemod_tool_returns_an_applicable_patch(tmp_path):
    (tmp_path / "lib.py").write_text("def old_name(a):\n    return a\n\nVALUE = old_name(1)\n")
    (tmp_path / "use.py").write_text("from lib import old_name\nprint(old_name(2), 'old_name')\n")
    (tmp_path / "bad.py").write_text("def old_name(:\n")
    ex = _ex(tmp_path)
    res = asyncio.run(ex.execute("codemod", {"old": "old_name", "new": "new_name"}))
    assert res.ok and res.summary == "codemod · 4 rename(s) in 2 file(s)", res.summary
    assert "bad.py: could not be tokenized" in res.output and "string literal" in res.output
    assert (tmp_path / "lib.py").read_text().startswith("def old_name")  # nothing written
    patch = res.output[res.output.index("--- a/"):]
    applied = asyncio.run(ex.execute("apply_patch", {"patch": patch}))
    assert applied.ok, applied.output
    assert "def new_name(a)" in (tmp_path / "lib.py").read_text() and "import new_name" in (tmp_path / "use.py").read_text()
    assert not asyncio.run(ex.execute("codemod", {"old": "class", "new": "x"})).ok
    assert asyncio.run(ex.execute("codemod", {"old": "ghost", "new": "x"})).summary == "no uses of ghost found"


def test_project_secret_warning_respects_gitignore(tmp_path):
    import json
    import subprocess

    from rbit.configcheck import project_secret_warnings

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".rbit").mkdir()
    cfg = tmp_path / ".rbit" / "config.json"
    assert project_secret_warnings(tmp_path) == []
    cfg.write_text(json.dumps({"api_key": "sk-live-1234567890"}))
    warns = project_secret_warnings(tmp_path)
    assert len(warns) == 1 and "sk-live" not in warns[0]
    (tmp_path / ".gitignore").write_text(".rbit/\n")
    assert project_secret_warnings(tmp_path) == []
    (tmp_path / ".gitignore").write_text("")
    cfg.write_text(json.dumps({"api_key": "sk-live-1234567890", "warn_plaintext_secrets": False}))
    assert project_secret_warnings(tmp_path) == []
    cfg.write_text("{not json")
    assert project_secret_warnings(tmp_path) == []


def test_project_secret_warning_is_quiet_outside_a_git_repository(tmp_path):
    import json

    from rbit.configcheck import project_secret_warnings

    (tmp_path / ".rbit").mkdir()
    (tmp_path / ".rbit" / "config.json").write_text(json.dumps({"api_key": "sk-live-1234567890"}))
    assert project_secret_warnings(tmp_path) == []


def test_audit_log_is_hash_chained_and_verify_finds_tampering(tmp_path):
    import json

    from rbit.audit import AuditLog

    log = AuditLog(tmp_path)
    for i in range(5):
        log.tool_call("read", {"n": i}, ok=True, summary=f"step {i}")
    report = log.verify()
    assert report["ok"] and report["entries"] == 5 and report["chained"] == 5 and report["head"]
    day = next(log.dir.glob("*.jsonl"))
    lines = day.read_text().splitlines()
    assert json.loads(lines[0])["prev"] == "" and json.loads(lines[1])["prev"]

    edited = [*lines[:2], lines[2].replace('"ok": true', '"ok": false').replace('"ok":true', '"ok":false'), *lines[3:]]
    day.write_text("\n".join(edited) + "\n")
    broken = log.verify()
    assert not broken["ok"] and any(":4:" in p for p in broken["problems"])  # the line AFTER the edit

    day.write_text("\n".join(lines[:2] + lines[3:]) + "\n")  # a deleted line
    assert not log.verify()["ok"]
    day.write_text("\n".join(lines[:3] + ['{"event": "forged"}'] + lines[3:]) + "\n")  # an inserted line
    assert not log.verify()["ok"]
    day.write_text("\n".join(lines) + "\n")
    assert log.verify()["ok"]


def test_audit_chain_spans_day_files_and_accepts_legacy_entries(tmp_path):
    import json

    from rbit.audit import AuditLog, _line_hash

    log = AuditLog(tmp_path)
    log.dir.mkdir(parents=True)
    old = json.dumps({"ts": "2020-01-01T00:00:00.000+00:00", "event": "tool", "tool": "read"})
    (log.dir / "2020-01-01.jsonl").write_text(old + "\n")  # written before the chain existed
    log.tool_call("write", {}, ok=True)
    report = log.verify()
    assert report["ok"] and report["legacy"] == 1 and report["chained"] == 1
    newest = next(p for p in log.dir.glob("*.jsonl") if p.name != "2020-01-01.jsonl")
    assert json.loads(newest.read_text().splitlines()[0])["prev"] == _line_hash(old)
    (log.dir / "2020-01-01.jsonl").write_text(old.replace("read", "bash") + "\n")  # legacy line edited afterwards
    assert not log.verify()["ok"]
    assert AuditLog(tmp_path / "none").verify() == {"ok": True, "entries": 0, "chained": 0, "legacy": 0, "head": "", "problems": []}


def test_audit_verify_command(tmp_path, capsys):
    import json

    from rbit.audit import AuditLog
    from rbit.cli import _run_audit

    log = AuditLog(tmp_path)
    for i in range(3):
        log.tool_call("read", {"n": i}, ok=True)
    assert _run_audit(tmp_path, "verify", day=None, lines=40, as_json=True) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    day = next(log.dir.glob("*.jsonl"))
    day.write_text(day.read_text().replace('"read"', '"bash"', 1))
    assert _run_audit(tmp_path, "verify", day=None, lines=40, as_json=True) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_audit_chain_handles_very_long_lines_and_parallel_writers(tmp_path):
    import threading

    from rbit.audit import AuditLog

    log = AuditLog(tmp_path)
    log.record("note", blob="x" * 300_000)  # longer than one read chunk (clipped or not, the chain must hold)
    log.tool_call("read", {}, ok=True)
    assert log.verify()["ok"]

    def writer(n: int) -> None:
        mine = AuditLog(tmp_path)
        for i in range(25):
            mine.tool_call("read", {"w": n, "i": i}, ok=True)

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    report = log.verify()
    assert report["ok"], report["problems"][:3]
    assert report["entries"] == 102


def test_auth_throttle_locks_out_after_repeated_failures():
    from rbit.throttle import AuthThrottle

    t = AuthThrottle(max_failures=3, window=10, lockout=30)
    for i in range(2):
        t.failure("10.0.0.5", 100 + i)
    assert t.retry_after("10.0.0.5", 102) == 0
    t.failure("10.0.0.5", 102)
    assert 25 < t.retry_after("10.0.0.5", 103) <= 30
    assert t.retry_after("10.0.0.6", 103) == 0  # other addresses are not affected
    assert t.retry_after("10.0.0.5", 133) == 0  # lock expires
    t.failure("10.0.0.7", 200)
    t.failure("10.0.0.7", 215)  # the first failure aged out of the window
    t.failure("10.0.0.7", 216)
    assert t.retry_after("10.0.0.7", 217) == 0
    t.success("10.0.0.7")
    for i in range(50):
        t.failure("127.0.0.1", 300 + i)
    assert t.retry_after("127.0.0.1", 351) == 0  # loopback is exempt


def test_auth_throttle_memory_stays_bounded():
    from rbit.throttle import AuthThrottle

    t = AuthThrottle(max_keys=50)
    for i in range(500):
        t.failure(f"10.1.{i // 250}.{i % 250}", 1000 + i * 100)
    assert len(t._failures) <= 100


def test_xml_diagnostics_refuse_entity_declarations_but_accept_normal_documents():
    from rbit.tools import ToolExecutor

    bomb = '<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]><l>&b;</l>'
    issues = ToolExecutor.diagnose_content("x.xml", bomb)
    assert issues and "entity" in issues[0].lower()
    assert ToolExecutor.diagnose_content("ok.xml", "<a><b/></a>") == []
    assert ToolExecutor.diagnose_content("bad.svg", "<svg><g></svg>")


def test_ci_runs_bandit_and_security_policy_lists_the_nosec_reasons():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "bandit -q -r rbit -ll" in ci
    policy = (root / "SECURITY.md").read_text(encoding="utf-8")
    for rule in ("B602", "B104", "B108", "B310", "B314"):
        assert rule in policy
    for path in (root / "rbit").rglob("*.py"):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "hashlib.sha1(" in line or "hashlib.md5(" in line:
                assert "usedforsecurity=False" in line, f"{path.name}:{number} uses a weak hash for a non-security digest without saying so"


def test_auth_throttle_forgets_expired_lockouts():
    from rbit.throttle import AuthThrottle

    t = AuthThrottle(max_failures=1, lockout=10, max_keys=20)
    for i in range(100):
        t.failure(f"10.2.0.{i}", 1000.0)  # each address locked at once
    t.failure("10.9.9.9", 5000.0)  # long after every lockout ended
    assert len(t._locked_until) <= 25


def test_security_workflow_audits_dependencies_and_publishes_an_sbom():
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")
    for needle in ("pip-audit", "cyclonedx-py environment", "upload-artifact", "schedule:", "workflow_dispatch"):
        assert needle in text
    assert "contents: read" in text and "contents: write" not in text


def test_untrusted_content_gate_asks_once_per_taint_and_spares_read_only_work(tmp_path):
    asked: list[tuple[str, str]] = []
    answer = {"ok": True}

    async def cb(action: str, resource: str) -> bool:
        asked.append((action, resource))
        return answer["ok"]

    cfg: dict = {}
    ex = ToolExecutor(workspace=tmp_path, session=Session(), storage=StorageManager(tmp_path),
                      get_config=lambda: cfg, permission_cb=cb)
    ex.always_allow_bash = True

    def run(name, args):
        return asyncio.run(ex.execute(name, args))

    assert run("write", {"filePath": "a.txt", "content": "1"}).ok and not asked  # nothing tainted yet
    ex._note_untrusted("webfetch", {}, False)
    assert run("bash", {"command": "ls"}).ok and not asked  # read-only commands pass
    assert run("bash", {"command": "echo hi > b.txt"}).ok and [a for a, _ in asked] == ["untrusted"]
    assert run("write", {"filePath": "c.txt", "content": "2"}).ok and len(asked) == 1  # one yes covers the turn
    ex._note_untrusted("websearch", {}, False)  # new outside content: ask again
    answer["ok"] = False
    blocked = run("write", {"filePath": "d.txt", "content": "3"})
    assert not blocked.ok and "untrusted content" in blocked.summary and not (tmp_path / "d.txt").exists()
    ex.reset_taint()  # a new user message
    answer["ok"] = True
    assert run("write", {"filePath": "d.txt", "content": "3"}).ok and len(asked) == 2


def test_untrusted_content_policy_deny_off_and_headless_confirm(tmp_path):
    def make(policy, cb=None):
        cfg = {"untrusted_content_policy": policy} if policy else {}
        ex = ToolExecutor(workspace=tmp_path, session=Session(), storage=StorageManager(tmp_path),
                          get_config=lambda: cfg, permission_cb=cb)
        ex.always_allow_bash = True
        ex._note_untrusted("mcp_tool", {}, True)
        return ex

    async def yes(*_a):
        return True

    run = lambda ex: asyncio.run(ex.execute("write", {"filePath": "x.txt", "content": "1"}))  # noqa: E731
    assert not run(make("deny", yes)).ok  # deny never asks
    assert run(make("off", yes)).ok
    assert run(make("confirm", None)).ok  # headless: no confirmation channel, nothing changes
    (tmp_path / "x.txt").unlink()
    assert not run(make("deny")).ok
    from rbit.configcheck import validate_config

    assert validate_config({"untrusted_content_policy": "sometimes"}) and not validate_config({"untrusted_content_policy": "deny"})


def test_a_real_webfetch_call_taints_the_turn(tmp_path):
    ex = ToolExecutor(workspace=tmp_path, session=Session(), storage=StorageManager(tmp_path), get_config=lambda: {})
    assert not ex._tainted
    asyncio.run(ex.execute("webfetch", {"url": "http://127.0.0.1:9/never"}))  # fails, but the call itself taints
    assert ex._tainted and ex._taint_source == "webfetch"
    ex.reset_taint()
    assert not ex._tainted
