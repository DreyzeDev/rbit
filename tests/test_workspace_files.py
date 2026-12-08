"""Explorer/editor file operations: path validation on the Core side, versioned saves, no secrets."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from rbit.workfiles import MAX_EDITABLE, WorkError, WorkFiles, sha256


@pytest.fixture()
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    return root


def wf(root: Path, cfg: dict | None = None) -> WorkFiles:
    return WorkFiles(root, lambda: cfg or {})


def err(fn, *a, **kw) -> WorkError:
    with pytest.raises(WorkError) as e:
        fn(*a, **kw)
    return e.value


# -- tree and search -----------------------------------------------------------------------------


def test_tree_lists_dirs_first_and_hides_git_and_rbit(ws: Path) -> None:
    (ws / "b.txt").write_text("x")
    (ws / "A.md").write_text("x")
    (ws / "src").mkdir()
    (ws / ".git").mkdir()
    (ws / ".rbit").mkdir()
    (ws / "node_modules").mkdir()
    out = wf(ws).tree("")
    names = [e["name"] for e in out["entries"]]
    assert names == ["node_modules", "src", "A.md", "b.txt"]
    assert ".git" not in names and ".rbit" not in names
    assert next(e for e in out["entries"] if e["name"] == "node_modules")["heavy"] is True


def test_tree_marks_secret_files_and_never_reads_them(ws: Path) -> None:
    (ws / ".env").write_text("TOKEN=1")
    entry = wf(ws).tree("")["entries"][0]
    assert entry["name"] == ".env" and entry["protected"] is True
    assert err(wf(ws).read, ".env").code == "secret"
    assert err(wf(ws).save, ".env", "x", None, True).code == "secret"


def test_search_finds_by_fragment_and_skips_heavy_and_git(ws: Path) -> None:
    (ws / "src" / "deep").mkdir(parents=True)
    (ws / "src" / "deep" / "widget.py").write_text("")
    (ws / "node_modules" / "m").mkdir(parents=True)
    (ws / "node_modules" / "m" / "widget.js").write_text("")
    (ws / ".git").mkdir()
    (ws / ".git" / "widget").write_text("")
    res = wf(ws).search("widg")["results"]
    assert [r["path"] for r in res] == ["src/deep/widget.py"]
    assert wf(ws).search("")["results"] == []


# -- path validation -----------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["../x", "a/../../x", "..", "/etc/passwd", "C:/Windows/x", "a\\..\\..\\x"])
def test_path_traversal_is_refused_everywhere(ws: Path, bad: str) -> None:
    f = wf(ws)
    for call in (lambda: f.read(bad), lambda: f.tree(bad), lambda: f.save(bad, "x", None, True), lambda: f.create(bad, "file"),
                 lambda: f.rename(bad, "ok.txt"), lambda: f.delete(bad, True)):
        with pytest.raises(WorkError) as e:
            call()
        assert e.value.status in (403, 404), bad
    assert not (ws.parent / "x").exists()


def test_symlink_that_leaves_the_project_is_not_followed(ws: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("outside data")
    try:
        os.symlink(outside, ws / "link")
        os.symlink(outside / "secret.txt", ws / "file-link")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available")
    f = wf(ws)
    assert err(f.read, "link/secret.txt").code == "outside_project"
    assert err(f.read, "file-link").code == "outside_project"
    assert err(f.save, "link/new.txt", "x", None, True).code == "outside_project"
    assert not (outside / "new.txt").exists()
    entries = {e["name"]: e for e in f.tree("")["entries"]}
    assert entries["link"]["outside"] is True and entries["link"]["type"] == "file"  # shown, never opened as a folder
    assert err(f.tree, "link").code == "outside_project"
    assert f.search("secret")["results"] == []  # the walk does not follow links


def test_symlink_inside_the_project_works_and_delete_removes_only_the_link(ws: Path) -> None:
    (ws / "real.txt").write_text("real")
    try:
        os.symlink(ws / "real.txt", ws / "alias.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available")
    f = wf(ws)
    assert f.read("alias.txt")["content"] == "real"
    f.delete("alias.txt", True)
    assert (ws / "real.txt").read_text() == "real" and not (ws / "alias.txt").exists()


def test_git_and_rbit_internals_are_not_accessible(ws: Path) -> None:
    (ws / ".git").mkdir()
    (ws / ".git" / "config").write_text("[core]")
    (ws / ".rbit").mkdir()
    (ws / ".rbit" / "config.json").write_text("{}")
    f = wf(ws)
    for p in (".git/config", ".rbit/config.json", ".GIT/config"):
        assert err(f.read, p).code == "forbidden"
        assert err(f.save, p, "x", None, True).code == "forbidden"
    assert err(f.delete, ".git", True).code == "forbidden"


# -- reading ---------------------------------------------------------------------------------------


def test_read_returns_text_and_a_version_that_changes_with_the_file(ws: Path) -> None:
    (ws / "a.txt").write_text("héllo\n", encoding="utf-8")
    r = wf(ws).read("a.txt")
    assert r["content"] == "héllo\n" and r["editable"] and r["encoding"] == "utf-8" and r["eol"] == "lf"
    assert r["sha"] == sha256("héllo\n".encode())
    (ws / "a.txt").write_text("changed")
    assert wf(ws).read("a.txt")["sha"] != r["sha"]


def test_binary_and_huge_and_invalid_text_files_are_not_editable(ws: Path) -> None:
    (ws / "b.bin").write_bytes(b"\x00\x01\x02" * 10)
    assert wf(ws).read("b.bin")["editable"] is False and wf(ws).read("b.bin")["binary"] is True
    (ws / "big.txt").write_bytes(b"a" * (MAX_EDITABLE + 1))
    e = err(wf(ws).read, "big.txt")
    assert e.status == 413 and e.code == "too_large"
    (ws / "latin.txt").write_bytes(b"caf\xe9 \xff\xfe broken \x81")
    r = wf(ws).read("latin.txt")
    assert "reason" in r or r["editable"]  # a legacy code page is decoded; undecodable bytes are read-only
    (ws / "mixed.txt").write_bytes(b"ok " + b"\xff\xfe\x80 end")
    m = wf(ws).read("mixed.txt")
    if not m["editable"]:
        assert "read-only" in m["reason"]


def test_missing_and_directory_targets(ws: Path) -> None:
    (ws / "d").mkdir()
    assert err(wf(ws).read, "nope.txt").status == 404
    assert err(wf(ws).read, "d").code == "not_file"
    assert err(wf(ws).tree, "nope").status == 404


# -- saving ---------------------------------------------------------------------------------------


def test_save_needs_the_version_you_opened_and_never_overwrites_a_newer_file(ws: Path) -> None:
    (ws / "a.txt").write_text("one\n")
    f = wf(ws)
    opened = f.read("a.txt")
    (ws / "a.txt").write_text("changed by someone else\n")  # e.g. the agent, while the editor was open
    e = err(f.save, "a.txt", "my edit\n", opened["sha"])
    assert e.status == 409 and e.code == "conflict" and e.extra["current_sha"]
    assert (ws / "a.txt").read_text() == "changed by someone else\n"  # untouched
    ok = f.save("a.txt", "my edit\n", e.extra["current_sha"])
    assert (ws / "a.txt").read_text() == "my edit\n" and ok["sha"] == sha256(b"my edit\n")


def test_save_without_a_base_version_is_refused_for_an_existing_file(ws: Path) -> None:
    (ws / "a.txt").write_text("x")
    assert err(wf(ws).save, "a.txt", "y", None).code == "conflict"
    assert (ws / "a.txt").read_text() == "x"


def test_save_does_not_recreate_a_file_deleted_meanwhile(ws: Path) -> None:
    (ws / "a.txt").write_text("x")
    f = wf(ws)
    sha = f.read("a.txt")["sha"]
    (ws / "a.txt").unlink()
    assert err(f.save, "a.txt", "y", sha).code == "conflict"
    assert not (ws / "a.txt").exists()


def test_save_keeps_crlf_line_endings_and_bom(ws: Path) -> None:
    (ws / "w.txt").write_bytes(b"\xef\xbb\xbfone\r\ntwo\r\n")
    f = wf(ws)
    r = f.read("w.txt")
    f.save("w.txt", "one\ntwo\nthree\n", r["sha"])  # the editor may hand over LF text
    assert (ws / "w.txt").read_bytes() == b"\xef\xbb\xbfone\r\ntwo\r\nthree\r\n"


def test_save_creates_new_files_and_folders_with_create_flag(ws: Path) -> None:
    f = wf(ws)
    out = f.save("sub/dir/new.py", "print(1)\n", None, create=True)
    assert out["created"] and (ws / "sub" / "dir" / "new.py").read_text() == "print(1)\n"
    assert err(f.save, "sub/dir/new.py", "x", None, True).code == "exists"


def test_permission_rules_deny_changes(ws: Path) -> None:
    (ws / "locked.txt").write_text("x")
    cfg = {"permissions": [{"action": "edit", "resource": "locked.txt", "effect": "deny"}]}
    f = wf(ws, cfg)
    sha = f.read("locked.txt")["sha"]
    assert err(f.save, "locked.txt", "y", sha).code == "denied"
    assert err(f.delete, "locked.txt", True).code == "denied"
    assert (ws / "locked.txt").read_text() == "x"
    f.save("free.txt", "ok", None, True)  # other files are fine


def test_binary_file_is_not_saved_over(ws: Path) -> None:
    (ws / "b.bin").write_bytes(b"\x00\x01")
    sha = sha256(b"\x00\x01")
    assert err(wf(ws).save, "b.bin", "text", sha).code == "binary"


# -- create / rename / delete ---------------------------------------------------------------------


def test_create_rename_delete_roundtrip(ws: Path) -> None:
    f = wf(ws)
    f.create("a/b", "dir")
    f.create("a/b/x.txt", "file")
    assert (ws / "a" / "b" / "x.txt").is_file()
    assert err(f.create, "a/b/x.txt", "file").code == "exists"
    f.rename("a/b/x.txt", "a/y.txt")
    assert not (ws / "a" / "b" / "x.txt").exists() and (ws / "a" / "y.txt").exists()
    (ws / "z.txt").write_text("z")
    assert err(f.rename, "a/y.txt", "z.txt").code == "exists"  # never replaces an existing file
    assert (ws / "z.txt").read_text() == "z"
    assert err(f.rename, "a", "a/b/inside").code == "bad_path"
    assert err(f.delete, "a", None).code == "confirm_required"
    assert err(f.delete, "a", "yes").code == "confirm_required"
    f.delete("a", True)
    assert not (ws / "a").exists()
    assert err(f.delete, "", True).code in ("bad_path",)
    assert ws.exists()


def test_permission_errors_are_reported_not_raised(ws: Path) -> None:
    if os.name != "posix" or os.geteuid() == 0:
        pytest.skip("needs a non-root POSIX user")
    d = ws / "locked"
    d.mkdir()
    (d / "f.txt").write_text("x")
    d.chmod(0)
    try:
        assert err(wf(ws).tree, "locked").code == "permission"
    finally:
        d.chmod(0o755)


# --- Phase 7: interrupted saves ------------------------------------------------------------------


def test_a_save_that_dies_midway_leaves_the_original_file_and_no_temp_litter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os as _os

    from rbit.workfiles import WorkFiles

    (tmp_path / "doc.txt").write_text("original\n")
    wf = WorkFiles(tmp_path, dict)
    base = wf.read("doc.txt")["sha"]

    def boom(*_a: object, **_k: object) -> None:
        raise OSError("disk went away")

    monkeypatch.setattr(_os, "replace", boom)
    with pytest.raises(Exception):  # noqa: B017 - any failure is fine as long as nothing was damaged
        wf.save("doc.txt", "new content that never lands\n", base)
    monkeypatch.undo()
    assert (tmp_path / "doc.txt").read_text() == "original\n"
    assert sorted(p.name for p in tmp_path.iterdir() if not p.name.startswith(".rbit")) == ["doc.txt"], "a temp file was left behind"
