"""Run one untrusted process under rlimits, with wall timeout, process-group kill and a survivor scan.

Linux only. Must NOT run as root in production: limits are soft==hard so an unprivileged child can't raise them.
"""
import ctypes
import os
import resource
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from typing import List, Optional

STDERR_KEEP = 4096


@dataclass
class Limits:
    cpu_s: float = 1.0
    wall_s: Optional[float] = None      # default: 2*cpu + 1
    mem_mb: int = 256
    fsize_bytes: int = 1 << 20          # cap on stdout/stderr/any file the child writes
    nproc_extra: int = 24               # tasks the child may create beyond the uid's current count
    nofile: int = 64
    stack_mb: int = 64

    def wall(self) -> float:
        return self.wall_s if self.wall_s is not None else 2 * self.cpu_s + 1.0


@dataclass
class RunResult:
    status: str                 # ok | tle | mle | re | ole
    exit_code: Optional[int] = None
    sig: Optional[int] = None
    cpu_s: float = 0.0
    wall_s: float = 0.0
    maxrss_kb: int = 0
    stdout: bytes = b""
    stderr: bytes = b""
    survivors: List[int] = field(default_factory=list)   # pids that outlived killpg (taint!)


def set_non_dumpable() -> None:
    """Make /proc/<me>/{mem,environ,...} unreadable to same-uid children and block ptrace of us."""
    libc = ctypes.CDLL(None, use_errno=True)
    PR_SET_DUMPABLE = 4
    if libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_DUMPABLE) failed")


def set_subreaper() -> None:
    """Orphaned descendants reparent to us (not PID 1), so we can kill AND reap them (zombies still count toward NPROC)."""
    libc = ctypes.CDLL(None, use_errno=True)
    PR_SET_CHILD_SUBREAPER = 36
    if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_CHILD_SUBREAPER) failed")


def reap_orphans() -> None:
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid == 0:
            return


def uid_tasks(uid: int) -> dict:
    """pid -> thread count for live (non-zombie) processes with real uid == uid."""
    out = {}
    for n in os.listdir("/proc"):
        if not n.isdigit():
            continue
        try:
            with open(f"/proc/{n}/status") as f:
                txt = f.read()
        except OSError:
            continue
        real_uid = state = None
        threads = 1
        for line in txt.splitlines():
            if line.startswith("Uid:"):
                real_uid = int(line.split()[1])
            elif line.startswith("State:"):
                state = line.split()[1]
            elif line.startswith("Threads:"):
                threads = int(line.split()[1])
        if real_uid == uid and state not in ("Z", "X"):
            out[int(n)] = threads
    return out


def _child_env(home: str, extra: Optional[dict] = None) -> dict:
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "TMPDIR": home}
    if os.path.isdir("/var/lang/lib"):  # Lambda python runtime: its libpython lives here
        env["LD_LIBRARY_PATH"] = "/var/lang/lib:/lib64:/usr/lib64"
    env.update(extra or {})
    return env


def run_sandboxed(argv: List[str], stdin_data: bytes, cwd: str, lim: Limits, env_extra: Optional[dict] = None) -> RunResult:
    uid = os.getuid()
    baseline = uid_tasks(uid)
    nproc = sum(baseline.values()) + lim.nproc_extra
    mem = lim.mem_mb * 1024 * 1024
    cpu_soft = max(1, int(lim.cpu_s + 0.999))

    def preexec():  # runs in the child between fork and exec
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_soft, cpu_soft + 1))
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        resource.setrlimit(resource.RLIMIT_FSIZE, (lim.fsize_bytes + 1, lim.fsize_bytes + 1))
        resource.setrlimit(resource.RLIMIT_NPROC, (nproc, nproc))
        resource.setrlimit(resource.RLIMIT_NOFILE, (lim.nofile, lim.nofile))
        resource.setrlimit(resource.RLIMIT_STACK, (lim.stack_mb << 20, lim.stack_mb << 20))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    # unlinked temp files: the child gets fds but no path to find or tamper with
    fin = tempfile.TemporaryFile(dir=cwd)
    fout = tempfile.TemporaryFile(dir=cwd)
    ferr = tempfile.TemporaryFile(dir=cwd)
    try:
        fin.write(stdin_data)
        fin.flush()
        fin.seek(0)
        t0 = time.monotonic()
        proc = subprocess.Popen(
            argv, stdin=fin, stdout=fout, stderr=ferr, cwd=cwd, env=_child_env(cwd, env_extra),
            start_new_session=True, close_fds=True, preexec_fn=preexec,
        )
        pgid = proc.pid  # new session => pgid == pid
        timed_out = False
        status = ru = None
        while True:
            pid, status, ru = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                break
            if time.monotonic() - t0 > lim.wall():
                timed_out = True
                _killpg(pgid)
                _, status, ru = os.wait4(proc.pid, 0)
                break
            time.sleep(0.002)
        wall = time.monotonic() - t0
        _killpg(pgid)  # always: kill anything left in the group

        # survivors: our uid's new live processes (e.g. daemons that called setsid)
        survivors = _scan_survivors(uid, baseline, pgid)
        reap_orphans()

        out_size = os.fstat(fout.fileno()).st_size
        fout.seek(0)
        stdout = fout.read(lim.fsize_bytes)
        ferr.seek(0)
        stderr = ferr.read(STDERR_KEEP)
    finally:
        fin.close(); fout.close(); ferr.close()

    cpu = ru.ru_utime + ru.ru_stime
    sig = os.WTERMSIG(status) if os.WIFSIGNALED(status) else None
    code = os.WEXITSTATUS(status) if os.WIFEXITED(status) else None
    rss = ru.ru_maxrss  # KB on Linux
    res = RunResult("ok", code, sig, cpu, wall, rss, stdout, stderr, survivors)

    if timed_out or cpu > lim.cpu_s or sig == signal.SIGXCPU:
        res.status = "tle"
    elif out_size > lim.fsize_bytes:
        res.status = "ole"
    elif _looks_like_oom(stderr, rss, lim.mem_mb, sig):
        res.status = "mle"
    elif sig is not None or code != 0:
        res.status = "re"
    return res


def _looks_like_oom(stderr: bytes, rss_kb: int, mem_mb: int, sig) -> bool:
    if b"MemoryError" in stderr or b"bad_alloc" in stderr or b"Cannot allocate memory" in stderr:
        return True
    return rss_kb * 1024 >= 0.9 * mem_mb * 1024 * 1024


def _killpg(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _pgrp(pid: int) -> Optional[int]:
    try:
        with open(f"/proc/{pid}/stat") as f:
            raw = f.read()
        return int(raw[raw.rindex(")") + 2:].split()[2])  # fields after comm: state ppid pgrp ...
    except (OSError, ValueError):
        return None


def _scan_survivors(uid: int, baseline: dict, pgid: int, settle_s: float = 1.0) -> List[int]:
    """Find processes of our uid that outlived the run.

    - New process still in the child's process group: it was hit by killpg and is just finishing exit. Wait for it.
    - New process in a DIFFERENT group/session: it escaped the group (setsid, daemonised). Kill it and REPORT it,
      even if the kill works: the submission broke out, so the environment is tainted.
    - Anything of the group still alive after `settle_s` is also reported.
    """
    escaped: set = set()
    deadline = time.monotonic() + settle_s
    while True:
        new = [p for p in uid_tasks(uid) if p not in baseline]
        if not new:
            return sorted(escaped)
        lingering = []
        for p in new:
            if _pgrp(p) == pgid:
                lingering.append(p)
            else:
                escaped.add(p)
                try:
                    os.kill(p, signal.SIGKILL)
                except OSError:
                    pass
        _killpg(pgid)
        time.sleep(0.01)
        reap_orphans()
        if time.monotonic() > deadline:
            escaped.update(lingering)
            return sorted(escaped)
