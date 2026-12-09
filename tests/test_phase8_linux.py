"""Phase 8: Linux validation that does not need the whole launcher (user namespace + `/proc` mount).

* the seccomp tables are checked against the kernel's own syscall headers and the BPF programs are *executed*
  by a small interpreter for both architectures (an ARM64 machine is not needed to check the ARM64 program's logic;
  running it on a real ARM64 kernel is what `tests/test_phase8_linux.py` does in the arm64 CI job);
* Landlock itself (the kernel layer the launcher applies) and the seccomp filter are applied in a throw-away child
  and probed for real, so the kernel behaviour is tested even where the launcher cannot build its namespaces;
* the launcher fails closed.
"""

from __future__ import annotations

import importlib.util
import json
import platform
import re
import socket
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from rbit import sandbox

LINUX = sys.platform.startswith("linux")


def _launcher():
    path = Path(sandbox.__file__).with_name("_linux_exec.py")
    spec = importlib.util.spec_from_file_location("rbit_linux_exec_p8", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------ syscall tables vs. kernel headers


def _header_numbers(machine: str) -> dict[str, int] | None:
    if machine == "x86_64":
        candidates = ["/usr/include/x86_64-linux-gnu/asm/unistd_64.h", "/usr/include/asm/unistd_64.h"]
        pattern = re.compile(r"#define __NR_(\w+)\s+(\d+)")
    else:  # arm64 uses the generic table
        candidates = ["/usr/include/asm-generic/unistd.h"]
        pattern = re.compile(r"#define __NR(?:3264)?_(\w+)\s+(\d+)")
    for name in candidates:
        if Path(name).is_file():
            text = Path(name).read_text()
            return {m.group(1): int(m.group(2)) for m in pattern.finditer(text)}
    return None


@pytest.mark.parametrize("machine", ["x86_64", "aarch64"])
def test_denied_syscall_numbers_match_the_kernel_headers(machine: str) -> None:
    numbers = _header_numbers(machine)
    if numbers is None:
        pytest.skip("kernel syscall headers (linux-libc-dev) are not installed here")
    launcher = _launcher()
    wrong = {}
    for name, nr in launcher._DENIED_SYSCALLS[machine].items():
        if name in numbers and numbers[name] != nr:
            wrong[name] = (nr, numbers[name])
        # a name the headers do not know is only acceptable when the architecture lacks it (none are listed for arm)
        assert name in numbers or machine == "x86_64" and name in {"iopl", "ioperm", "modify_ldt"} or name in numbers, name
    assert not wrong, f"{machine}: table disagrees with the headers (table, kernel): {wrong}"
    for table, name in ((launcher._CLONE_NR, "clone"), (launcher._SOCKET_NR, "socket")):
        assert table[machine] == numbers[name]
    assert launcher._CLONE3_NR == numbers["clone3"]


# ------------------------------------------------------------ the BPF programs, executed


def _run_bpf(program, arch: int, nr: int, args=(0,) * 6) -> int:
    """Classic BPF over a `struct seccomp_data` (nr, arch, ip, args[6])."""
    data = bytearray(64)
    data[0:4] = nr.to_bytes(4, "little")
    data[4:8] = arch.to_bytes(4, "little")
    for i, a in enumerate(args):
        data[16 + 8 * i: 24 + 8 * i] = (a & (2**64 - 1)).to_bytes(8, "little")
    acc, pc = 0, 0
    while True:
        code, jt, jf, k = program[pc]
        if code == 0x20:  # ld abs
            acc = int.from_bytes(data[k:k + 4], "little")
        elif code == 0x15:  # jeq
            pc += jt if acc == k else jf
        elif code == 0x45:  # jset
            pc += jt if acc & k else jf
        elif code == 0x06:  # ret
            return k
        else:
            raise AssertionError(f"unexpected opcode {code:#x}")
        pc += 1


ALLOW, KILL = 0x7FFF0000, 0x80000000
ERRNO = 0x00050000


@pytest.mark.parametrize("machine", ["x86_64", "aarch64"])
def test_seccomp_program_decisions_for_each_architecture(machine: str) -> None:
    launcher = _launcher()
    program = launcher._seccomp_program(machine)
    arch = launcher.AUDIT_ARCH[machine]
    denied = launcher._DENIED_SYSCALLS[machine]
    for name, nr in denied.items():
        assert _run_bpf(program, arch, nr) == ERRNO | 1, f"{name} must be EPERM on {machine}"
    other = "aarch64" if machine == "x86_64" else "x86_64"
    # a call made through the other architecture's ABI is killed, whatever the number
    assert _run_bpf(program, launcher.AUDIT_ARCH[other], 0) == KILL
    assert _run_bpf(program, arch, 5 | 0x40000000) == KILL  # x32-style bit
    # ordinary calls are allowed: read/write/openat/execve exist on both, with their own numbers
    numbers = _header_numbers(machine)
    for name in ("read", "write", "openat", "execve", "exit_group", "futex"):
        if numbers and name in numbers:
            assert _run_bpf(program, arch, numbers[name]) == ALLOW, name
    # clone: plain fork flags pass, a namespace flag is refused
    assert _run_bpf(program, arch, launcher._CLONE_NR[machine], (0x11,)) == ALLOW
    assert _run_bpf(program, arch, launcher._CLONE_NR[machine], (0x10000000,)) == ERRNO | 1  # CLONE_NEWUSER
    assert _run_bpf(program, arch, launcher._CLONE3_NR) == ERRNO | 38
    # sockets: AF_UNIX/AF_INET pass, AF_VSOCK/AF_PACKET are refused
    for family, expected in ((1, ALLOW), (2, ALLOW), (40, ERRNO | 1), (17, ERRNO | 1)):
        assert _run_bpf(program, arch, launcher._SOCKET_NR[machine], (family,)) == expected, family


def test_seccomp_is_selected_by_the_running_machine_and_unknown_machines_get_none() -> None:
    launcher = _launcher()
    assert launcher._seccomp_program(platform.machine().lower().replace("arm64", "aarch64")) is not None or (
        platform.machine().lower() not in launcher.AUDIT_ARCH
    )
    for machine in ("riscv64", "ppc64le", "s390x", "armv7l", ""):
        assert launcher._seccomp_program(machine) is None


# ------------------------------------------------------------ Landlock and seccomp applied for real

_PROBE = textwrap.dedent(
    r"""
    import ctypes, errno, importlib.util, json, os, socket, sys
    spec = importlib.util.spec_from_file_location("le", sys.argv[1])
    le = importlib.util.module_from_spec(spec); spec.loader.exec_module(le)
    ws, outside, port = sys.argv[2], sys.argv[3], int(sys.argv[4])
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    assert libc.prctl(le.PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0
    abi = le._apply_landlock(libc, ["/usr", "/bin", "/lib", "/lib64", "/etc"], [ws], False)
    seccomp = le._apply_seccomp(libc)
    out = {"abi": abi, "seccomp": seccomp}

    def attempt(label, fn):
        try:
            fn(); out[label] = "ok"
        except OSError as e:
            out[label] = errno.errorcode.get(e.errno, str(e.errno))

    attempt("write_inside", lambda: open(os.path.join(ws, "a.txt"), "w").write("x"))
    attempt("write_outside", lambda: open(os.path.join(outside, "b.txt"), "w").write("x"))
    attempt("read_outside", lambda: open(os.path.join(outside, "secret.txt")).read())
    attempt("read_via_symlink", lambda: open(os.path.join(ws, "link_file")).read())
    attempt("write_via_symlink", lambda: open(os.path.join(ws, "link_file"), "w").write("x"))
    attempt("list_via_dir_symlink", lambda: os.listdir(os.path.join(ws, "link_dir")))
    attempt("create_via_dir_symlink", lambda: open(os.path.join(ws, "link_dir", "n.txt"), "w").write("x"))
    attempt("rename_out", lambda: os.rename(os.path.join(ws, "a.txt"), os.path.join(outside, "moved.txt")))
    attempt("hardlink_out", lambda: os.link(os.path.join(outside, "secret.txt"), os.path.join(ws, "hl")))
    attempt("symlink_create_inside", lambda: os.symlink("/etc/hostname", os.path.join(ws, "newlink")))
    attempt("read_system", lambda: open("/etc/hostname").read())
    attempt("dotdot_escape", lambda: open(os.path.join(ws, "..", os.path.basename(outside), "secret.txt")).read())

    def tcp():
        s = socket.socket(); s.settimeout(2); s.connect(("127.0.0.1", port))
    attempt("tcp_connect", tcp)
    if abi < 4:
        out["tcp_connect"] = "UNSUPPORTED_ABI"

    def ptrace():
        r = libc.ptrace(16, 1, 0, 0)
        if r != 0:
            raise OSError(ctypes.get_errno(), "ptrace")
    attempt("ptrace", ptrace)

    def unshare():
        if libc.unshare(0x10000000) != 0:  # CLONE_NEWUSER
            raise OSError(ctypes.get_errno(), "unshare")
    attempt("unshare_user", unshare)

    def mount():
        if libc.mount(b"none", b"/tmp", b"tmpfs", 0, None) != 0:
            raise OSError(ctypes.get_errno(), "mount")
    attempt("mount", mount)
    print(json.dumps(out))
    """
)


def _landlock_abi() -> int:
    libc = __import__("ctypes").CDLL(None, use_errno=True)
    return int(libc.syscall(444, None, 0, 1)) if LINUX else -1


@pytest.fixture
def landlock_run(tmp_path: Path):
    if not LINUX:
        pytest.skip("Linux only")
    if platform.machine().lower() not in ("x86_64", "aarch64", "arm64"):
        pytest.skip(f"no seccomp program for {platform.machine()}")
    abi = _landlock_abi()
    if abi < 1:
        pytest.skip("this kernel has no Landlock (needs Linux 5.13+ with CONFIG_SECURITY_LANDLOCK and lsm=landlock)")
    ws = tmp_path / "ws"
    outside = tmp_path / "outside"
    ws.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("TOP-SECRET")
    (ws / "link_file").symlink_to(outside / "secret.txt")
    (ws / "link_dir").symlink_to(outside, target_is_directory=True)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    helper = Path(sandbox.__file__).with_name("_linux_exec.py")
    proc = subprocess.run(
        [sys.executable, "-c", _PROBE, str(helper), str(ws), str(outside), str(listener.getsockname()[1])],
        capture_output=True, text=True, timeout=60, check=False,
    )
    listener.close()
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    return result, ws, outside, abi


def test_landlock_filesystem_rules_hold_on_this_kernel(landlock_run) -> None:
    result, ws, outside, abi = landlock_run
    assert result["abi"] == abi >= 1
    assert result["write_inside"] == "ok" and (ws / "a.txt").read_text() == "x"
    assert result["read_system"] == "ok"
    for label in ("write_outside", "read_outside", "dotdot_escape", "rename_out", "hardlink_out"):
        assert result[label] in ("EACCES", "EXDEV", "EPERM"), (label, result[label])
    assert not (outside / "moved.txt").exists() and not (outside / "b.txt").exists()
    # a symlink inside the workspace does not carry the access along to its target
    for label in ("read_via_symlink", "write_via_symlink", "list_via_dir_symlink", "create_via_dir_symlink"):
        assert result[label] == "EACCES", (label, result[label])
    assert (outside / "secret.txt").read_text() == "TOP-SECRET" and not (outside / "n.txt").exists()


def test_landlock_blocks_tcp_where_the_abi_supports_it(landlock_run) -> None:
    result, *_rest, abi = landlock_run
    if abi < 4:
        pytest.skip(f"Landlock ABI {abi} < 4: this kernel cannot restrict TCP (the launcher also says so in `sandbox check`)")
    assert result["tcp_connect"] == "EACCES"


def test_seccomp_filter_blocks_ptrace_mount_and_new_user_namespaces_for_real(landlock_run) -> None:
    result, *_ = landlock_run
    assert result["seccomp"] is True
    for label in ("ptrace", "unshare_user", "mount"):
        assert result[label] == "EPERM", (label, result[label])


# ------------------------------------------------------------ the launcher fails closed


@pytest.mark.skipif(not LINUX, reason="Linux only")
def test_launcher_that_cannot_confine_does_not_run_the_command(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    spec = {"workspace": str(tmp_path), "root": str(tmp_path / "no-such-root" / "x"), "network": False,
            "read": ["/usr"], "write": [str(tmp_path)]}
    helper = Path(sandbox.__file__).with_name("_linux_exec.py")
    proc = subprocess.run(
        [sys.executable, str(helper), json.dumps(spec), "--", "/bin/sh", "-c", f"touch {marker}"],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert proc.returncode == 126 and "rbit-sandbox" in proc.stderr
    assert not marker.exists()


@pytest.mark.skipif(not LINUX, reason="Linux only")
def test_probe_reports_why_the_launcher_is_unavailable_instead_of_guessing() -> None:
    helper = Path(sandbox.__file__).with_name("_linux_exec.py")
    proc = subprocess.run([sys.executable, str(helper), "--probe"], capture_output=True, text=True, timeout=30, check=False)
    assert (proc.returncode == 0) == sandbox.linux.landlock_available()
    if proc.returncode != 0:
        assert proc.returncode == 126 and proc.stderr.startswith("rbit-sandbox:")  # a reason, never silence


@pytest.mark.skipif(not LINUX, reason="Linux only")
def test_strict_never_runs_unconfined_when_no_backend_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox.linux, "backend", lambda: None)
    policy = sandbox.policy_for({"shell_sandbox": "strict"}, tmp_path)
    with pytest.raises(sandbox.SandboxUnavailable):
        sandbox.run_sync(["/bin/sh", "-c", f"touch {tmp_path}/ran"], policy, timeout=10)
    assert not (tmp_path / "ran").exists()
