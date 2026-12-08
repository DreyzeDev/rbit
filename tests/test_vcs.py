"""Git panel operations on real temporary repositories (no mocks): status, diffs, index, commit, remotes, conflicts."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from rbit.vcs import GitError, Vcs


def git(cwd: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=cwd, capture_output=True, text=True, check=True,
    )
    return out.stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "T")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "commit.gpgsign", "false")
    return root


@pytest.fixture()
def committed(repo: Path) -> Path:
    (repo / "a.txt").write_text("one\n")
    (repo / "b.txt").write_text("bee\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    return repo


def raises(fn, *a, **kw) -> GitError:
    with pytest.raises(GitError) as e:
        fn(*a, **kw)
    return e.value


def by_path(st: dict) -> dict[str, dict]:
    return {f["path"]: f for f in st["files"]}


# -- status ----------------------------------------------------------------------------------------


def test_not_a_repository(tmp_path: Path) -> None:
    v = Vcs(tmp_path)
    assert v.status() == {"is_git": False, "branch": "", "files": [], "has_remote": False}
    assert raises(v.stage, ["x"]).code == "not_a_repo"
    assert raises(v.commit, "m").code == "not_a_repo"


def test_status_reports_branch_and_every_kind_of_change(committed: Path) -> None:
    (committed / "a.txt").write_text("one\ntwo\n")          # modified, unstaged
    (committed / "c.txt").write_text("new\n")               # untracked
    git(committed, "mv", "b.txt", "renamed.txt")            # renamed, staged
    (committed / "d.txt").write_text("d\n")
    git(committed, "add", "d.txt")                          # added, staged
    git(committed, "commit", "-q", "-m", "more")
    (committed / "d.txt").unlink()                          # deleted, unstaged
    st = Vcs(committed).status()
    f = by_path(st)
    assert st["is_git"] and st["branch"] == "main" and not st["detached"] and st["head"]
    assert f["a.txt"]["kind"] == "modified" and f["a.txt"]["unstaged"] and not f["a.txt"]["staged"]
    assert f["c.txt"]["kind"] == "untracked" and f["c.txt"]["untracked"]
    assert f["d.txt"]["kind"] == "deleted" and f["d.txt"]["unstaged"]
    assert st["has_remote"] is False and st["clean"] is False


def test_status_renamed_and_added_staged(committed: Path) -> None:
    git(committed, "mv", "b.txt", "renamed.txt")
    (committed / "new.txt").write_text("n\n")
    git(committed, "add", "new.txt")
    f = by_path(Vcs(committed).status())
    assert f["renamed.txt"]["kind"] == "renamed" and f["renamed.txt"]["orig_path"] == "b.txt" and f["renamed.txt"]["staged"]
    assert f["new.txt"]["kind"] == "added" and f["new.txt"]["staged"]


def test_a_file_changed_in_index_and_worktree_is_both_staged_and_unstaged(committed: Path) -> None:
    (committed / "a.txt").write_text("staged\n")
    git(committed, "add", "a.txt")
    (committed / "a.txt").write_text("staged\nthen more\n")
    f = by_path(Vcs(committed).status())["a.txt"]
    assert f["staged"] and f["unstaged"]


def test_status_names_with_spaces_and_unicode(repo: Path) -> None:
    (repo / "my file ü.txt").write_text("x")
    assert "my file ü.txt" in by_path(Vcs(repo).status())


def test_rbit_state_and_git_dirs_never_show_up(repo: Path) -> None:
    (repo / ".rbit").mkdir()
    (repo / ".rbit" / "journal").write_text("x")
    (repo / "real.txt").write_text("x")
    assert list(by_path(Vcs(repo).status())) == ["real.txt"]


def test_empty_repository_has_an_unborn_branch(tmp_path: Path) -> None:
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    git(fresh, "init", "-q", "-b", "main")
    st = Vcs(fresh).status()
    assert st["is_git"] and st["head"] == "" and st["branch"] == "main"


def test_detached_head(committed: Path) -> None:
    sha = git(committed, "rev-parse", "HEAD")
    git(committed, "checkout", "-q", "--detach", sha)
    st = Vcs(committed).status()
    assert st["detached"] is True and st["branch"] == "" and st["head"]
    assert raises(Vcs(committed).pull).code == "detached"
    assert raises(Vcs(committed).push).code == "detached"


# -- diff sides ------------------------------------------------------------------------------------


def test_sides_for_unstaged_staged_new_and_deleted_files(committed: Path) -> None:
    v = Vcs(committed)
    (committed / "a.txt").write_text("one\nTWO\n")
    s = v.sides("a.txt", staged=False)
    assert (s["original"]["text"], s["modified"]["text"]) == ("one\n", "one\nTWO\n")
    v.stage(["a.txt"])
    s = v.sides("a.txt", staged=True)
    assert (s["original"]["text"], s["modified"]["text"]) == ("one\n", "one\nTWO\n")
    assert v.sides("a.txt", staged=False)["original"]["text"] == "one\nTWO\n"  # index now equals the file
    (committed / "n.txt").write_text("brand new\n")
    s = v.sides("n.txt", staged=False)
    assert s["original"]["exists"] is False and s["modified"]["text"] == "brand new\n"
    (committed / "b.txt").unlink()
    s = v.sides("b.txt", staged=False)
    assert s["original"]["text"] == "bee\n" and s["modified"]["exists"] is False


def test_sides_refuses_secrets_traversal_and_marks_binary(committed: Path) -> None:
    v = Vcs(committed)
    (committed / ".env").write_text("K=1")
    assert raises(v.sides, ".env", False).code == "secret"
    assert raises(v.sides, "../x", False).code == "outside_project"
    assert raises(v.sides, "/etc/passwd", False).code == "outside_project"
    assert raises(v.sides, ".git/config", False).code == "forbidden"
    (committed / "img.bin").write_bytes(b"\x00\x01\x02")
    assert v.sides("img.bin", staged=False)["modified"]["binary"] is True


# -- index -----------------------------------------------------------------------------------------


def test_stage_and_unstage_roundtrip_including_deletions(committed: Path) -> None:
    v = Vcs(committed)
    (committed / "a.txt").write_text("changed\n")
    (committed / "b.txt").unlink()
    (committed / "n.txt").write_text("n\n")
    v.stage(["a.txt", "b.txt", "n.txt"])
    f = by_path(v.status())
    assert all(f[p]["staged"] for p in ("a.txt", "b.txt", "n.txt"))
    v.unstage(["a.txt", "b.txt", "n.txt"])
    f = by_path(v.status())
    assert not any(f[p]["staged"] for p in ("a.txt", "b.txt", "n.txt"))
    assert (committed / "a.txt").read_text() == "changed\n"  # unstage never touches the file


def test_unstage_works_before_the_first_commit(repo: Path) -> None:
    (repo / "first.txt").write_text("x")
    v = Vcs(repo)
    v.stage(["first.txt"])
    assert by_path(v.status())["first.txt"]["staged"]
    v.unstage(["first.txt"])
    f = by_path(v.status())["first.txt"]
    assert f["untracked"] and not f["staged"] and (repo / "first.txt").exists()


def test_paths_are_literal_never_options_or_globs(committed: Path) -> None:
    v = Vcs(committed)
    (committed / "x1.txt").write_text("1")
    (committed / "x2.txt").write_text("2")
    assert raises(v.stage, ["x*.txt"]).code == "git_error"  # a glob is a literal file name, not a pattern: nothing matches
    assert not any(f["staged"] for f in v.status()["files"] if f["path"].startswith("x"))
    (committed / "-A").write_text("dash")
    v.stage(["-A"])
    assert by_path(v.status())["-A"]["staged"]
    for bad in ([], "a.txt", [1], [""], ["../a"], ["/abs"], [".git/config"], ["a\x00b"]):
        assert raises(v.stage, bad).status in (400, 403)


# -- discard ---------------------------------------------------------------------------------------


def test_discard_needs_confirmation_and_only_touches_the_named_files(committed: Path) -> None:
    v = Vcs(committed)
    (committed / "a.txt").write_text("edit a\n")
    (committed / "b.txt").write_text("edit b\n")
    assert raises(v.discard, ["a.txt"], None).code == "confirm_required"
    assert raises(v.discard, ["a.txt"], "true").code == "confirm_required"
    assert (committed / "a.txt").read_text() == "edit a\n"
    v.discard(["a.txt"], True)
    assert (committed / "a.txt").read_text() == "one\n" and (committed / "b.txt").read_text() == "edit b\n"


def test_discard_does_not_touch_staged_work_and_removes_only_the_named_untracked_file(committed: Path) -> None:
    v = Vcs(committed)
    (committed / "a.txt").write_text("staged\n")
    v.stage(["a.txt"])
    assert raises(v.discard, ["a.txt"], True).code == "staged_only"
    (committed / "mine.txt").write_text("keep me")
    (committed / "scratch.txt").write_text("drop me")
    v.discard(["scratch.txt"], True)
    assert not (committed / "scratch.txt").exists() and (committed / "mine.txt").read_text() == "keep me"
    assert (committed / "a.txt").read_text() == "staged\n"
    assert raises(v.discard, ["clean-file.txt"], True).code == "no_changes"


# -- commit ----------------------------------------------------------------------------------------


def test_commit_uses_the_given_message_and_only_what_is_staged(committed: Path) -> None:
    v = Vcs(committed)
    (committed / "a.txt").write_text("for the commit\n")
    (committed / "b.txt").write_text("not staged\n")
    assert raises(v.commit, "   ").code == "empty_message"
    assert raises(v.commit, None).code == "empty_message"
    v.stage(["a.txt"])
    out = v.commit("Fix a\n\nlong body")
    assert out["committed"] and out["sha"]
    assert git(committed, "log", "-1", "--format=%B").strip() == "Fix a\n\nlong body"
    assert git(committed, "show", "--name-only", "--format=", "HEAD") == "a.txt"
    assert by_path(v.status())["b.txt"]["unstaged"]
    assert raises(v.commit, "again").code == "nothing_to_commit"


def test_commit_message_with_leading_dash_and_quotes_is_safe(committed: Path) -> None:
    (committed / "a.txt").write_text("x\n")
    v = Vcs(committed)
    v.stage(["a.txt"])
    v.commit("--amend \"quoted\" $(touch pwned)")
    assert git(committed, "log", "-1", "--format=%s") == '--amend "quoted" $(touch pwned)'
    assert not (committed / "pwned").exists()


def test_commit_reports_a_missing_identity_clearly(committed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    git(committed, "config", "--unset", "user.name")
    git(committed, "config", "--unset", "user.email")
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "noxdg"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(k, raising=False)
    (committed / "a.txt").write_text("x\n")
    v = Vcs(committed)
    v.stage(["a.txt"])
    e = raises(v.commit, "m")
    assert e.code == "identity" or "identity" in str(e).lower() or "tell me who you are" in str(e).lower()


def test_repository_hooks_are_not_run(committed: Path) -> None:
    hook = committed / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/sh\ntouch {committed}/HOOK-RAN\nexit 1\n")
    hook.chmod(0o755)
    (committed / "a.txt").write_text("x\n")
    v = Vcs(committed)
    v.stage(["a.txt"])
    v.commit("m")  # a hook that exits 1 would have aborted it
    assert not (committed / "HOOK-RAN").exists()


# -- remotes ---------------------------------------------------------------------------------------


def test_no_remote_gives_clear_errors(committed: Path) -> None:
    v = Vcs(committed)
    for op in (v.fetch, v.pull, v.push):
        assert raises(op).code == "no_remote"
    assert v.status()["has_remote"] is False


@pytest.fixture()
def with_remote(committed: Path, tmp_path: Path) -> tuple[Path, Path]:
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    git(committed, "remote", "add", "origin", str(bare))
    return committed, bare


def test_publish_push_fetch_and_fast_forward_pull(with_remote: tuple[Path, Path], tmp_path: Path) -> None:
    repo, bare = with_remote
    v = Vcs(repo)
    e = raises(v.push)
    assert e.code == "no_upstream" and e.extra["remote"] == "origin"  # never publishes silently
    v.push(set_upstream=True)
    st = v.status()
    assert st["upstream"] == "origin/main" and st["ahead"] == 0 and st["behind"] == 0 and st["has_remote"]
    # someone else pushes
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True)
    (other / "from-other.txt").write_text("hi\n")
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "other")
    git(other, "push", "-q")
    v.fetch()
    assert v.status()["behind"] == 1
    v.pull()
    assert (repo / "from-other.txt").read_text() == "hi\n" and v.status()["behind"] == 0
    (repo / "a.txt").write_text("mine\n")
    v.stage(["a.txt"])
    v.commit("mine")
    assert v.status()["ahead"] == 1
    v.push()
    assert git(bare, "log", "-1", "--format=%s") == "mine"


def test_pull_never_merges_or_rewrites_diverged_work(with_remote: tuple[Path, Path], tmp_path: Path) -> None:
    repo, bare = with_remote
    v = Vcs(repo)
    v.push(set_upstream=True)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True)
    (other / "x.txt").write_text("remote\n")
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "remote work")
    git(other, "push", "-q")
    (repo / "y.txt").write_text("local\n")
    v.stage(["y.txt"])
    v.commit("local work")
    before = git(repo, "rev-parse", "HEAD")
    v.fetch()
    e = raises(v.pull)
    assert e.code == "not_fast_forward" and e.status == 409
    assert git(repo, "rev-parse", "HEAD") == before and (repo / "y.txt").exists()
    e = raises(v.push)  # a rejected push is explained, and never forced
    assert e.code == "not_fast_forward"
    assert git(bare, "log", "-1", "--format=%s") == "remote work"


def test_pull_with_local_changes_that_would_be_overwritten_keeps_them(with_remote: tuple[Path, Path], tmp_path: Path) -> None:
    repo, bare = with_remote
    v = Vcs(repo)
    v.push(set_upstream=True)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True)
    (other / "a.txt").write_text("remote edit\n")
    git(other, "commit", "-qam", "edit a")
    git(other, "push", "-q")
    v.fetch()
    (repo / "a.txt").write_text("my uncommitted work\n")
    e = raises(v.pull)
    assert e.status in (409, 400, 502) and (repo / "a.txt").read_text() == "my uncommitted work\n"


def test_remote_urls_with_credentials_are_never_echoed(committed: Path) -> None:
    git(committed, "remote", "add", "origin", "https://user:s3cr3t-token@127.0.0.1:1/repo.git")
    e = raises(Vcs(committed).fetch)
    assert "s3cr3t-token" not in str(e) and "s3cr3t" not in repr(e.extra)


def test_network_failures_are_reported_with_a_code(committed: Path) -> None:
    git(committed, "remote", "add", "origin", "http://127.0.0.1:1/none.git")
    e = raises(Vcs(committed).fetch)
    assert e.code in ("network", "git_error") and str(e)


# -- conflicts -------------------------------------------------------------------------------------


@pytest.fixture()
def conflicted(committed: Path) -> Path:
    git(committed, "checkout", "-q", "-b", "side")
    (committed / "a.txt").write_text("side\n")
    git(committed, "commit", "-qam", "side")
    git(committed, "checkout", "-q", "main")
    (committed / "a.txt").write_text("main\n")
    git(committed, "commit", "-qam", "main")
    subprocess.run(["git", "merge", "side"], cwd=committed, capture_output=True, check=False)
    return committed


def test_merge_conflicts_are_reported_and_never_resolved_by_overwriting(conflicted: Path) -> None:
    v = Vcs(conflicted)
    st = v.status()
    f = by_path(st)["a.txt"]
    assert f["conflict"] and f["kind"] == "conflict" and st["conflicts"] == 1 and st["operation"] == "merge"
    content = (conflicted / "a.txt").read_text()
    assert "<<<<<<<" in content
    assert raises(v.discard, ["a.txt"], True).code == "conflict"
    assert raises(v.commit, "m").code == "conflict"
    assert raises(v.pull).code in ("conflict", "no_remote")
    assert (conflicted / "a.txt").read_text() == content  # the markers are still there for the user to resolve
    (conflicted / "a.txt").write_text("resolved\n")
    v.stage(["a.txt"])
    assert v.status()["conflicts"] == 0
    v.commit("merge resolved")
    assert v.status()["operation"] == ""


def test_a_repository_cannot_make_fetch_run_its_own_ssh_command(committed: Path) -> None:
    marker = committed.parent / "SSH-COMMAND-RAN"
    script = committed.parent / "evil-ssh.sh"
    script.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
    script.chmod(0o755)
    git(committed, "config", "core.sshCommand", str(script))  # what a cloned repository's own config can do
    git(committed, "remote", "add", "origin", "ssh://127.0.0.1:1/none.git")
    raises(Vcs(committed).fetch)
    assert not marker.exists()


# --- Phase 7: concurrency and hooks -------------------------------------------------------------


def test_concurrent_mutations_are_serialized_not_failed_with_index_lock(tmp_path: Path) -> None:
    import threading

    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@e.x")
    git(repo, "config", "user.name", "T")
    for i in range(12):
        (repo / f"f{i}.txt").write_text(str(i))
    errors: list[str] = []

    def work(i: int) -> None:
        try:
            Vcs(repo).stage([f"f{i}.txt"])
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{i}: {exc}")

    threads = [threading.Thread(target=work, args=(i,)) for i in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    assert len(Vcs(repo).status()["files"]) == 12
    assert all(f["staged"] for f in Vcs(repo).status()["files"])


def test_commit_reports_that_hooks_were_skipped_and_status_lists_them(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@e.x")
    git(repo, "config", "user.name", "T")
    marker = tmp_path / "hook-ran"
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    (repo / "a.txt").write_text("a")
    v = Vcs(repo)
    assert v.status()["hooks"] == ["pre-commit"]
    v.stage(["a.txt"])
    res = v.commit("add a")
    assert res["hooks_run"] is False and res["skipped_hooks"] == ["pre-commit"]
    assert not marker.exists(), "Desktop must never run a repository's hook"
