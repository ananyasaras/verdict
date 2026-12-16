"""Judge one submission: compile, run every test, compare, report ONE verdict.

Verdicts: AC WA TLE MLE RE CE, plus IE (internal error / tainted environment).
"""
import os
import shutil
import sys
import tempfile
from typing import Dict, Optional, Tuple

from .compare import compare
from .sandbox import Limits, RunResult, run_sandboxed

SCAN_ROOTS = ("/tmp", "/var/tmp", "/dev/shm")
TMP_BASE = os.environ.get("VERDICT_TMP", "/tmp")
MAX_WALK = 20000
CE_LOG_MAX = 1500


def fs_snapshot(exclude: str = "") -> Dict[str, Tuple]:
    snap: Dict[str, Tuple] = {}
    for root in SCAN_ROOTS:
        if not os.path.isdir(root):
            continue
        for dp, dns, fns in os.walk(root, followlinks=False):
            if exclude and (dp == exclude or dp.startswith(exclude + os.sep)):
                dns[:] = []
                continue
            for name in dns + fns:
                p = os.path.join(dp, name)
                if exclude and (p == exclude or p.startswith(exclude + os.sep)):
                    continue
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                snap[p] = (st.st_size if not os.path.isdir(p) else 0, st.st_mtime_ns, st.st_mode)
            if len(snap) > MAX_WALK:
                return snap
    return snap


def fs_diff_clean(before: Dict, workdir: str) -> list:
    """Return changed/new paths vs `before`; delete the new ones."""
    after = fs_snapshot(exclude=workdir)
    bad = [p for p, v in after.items() if before.get(p) != v]
    for p in sorted((p for p in bad if p not in before), key=len, reverse=True):
        try:
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.unlink(p)
        except OSError:
            pass
    return bad


LAMBDA_GXX = "/opt/usr/bin/g++"   # from the toolchain layer; see scripts/build_cpp_layer.sh


def cpp_compile(path: str, exe: str):
    """(argv, env_extra) for compiling: the layer toolchain on Lambda, system g++ otherwise (Docker image)."""
    if os.path.exists(LAMBDA_GXX):
        return ([LAMBDA_GXX, "-O2", "-std=c++17", "-pipe", "-fno-use-linker-plugin", "--sysroot=/opt",
                 "-B/opt/usr/bin", "-o", exe, path],
                {"LD_LIBRARY_PATH": "/opt/usr/lib64", "PATH": "/opt/usr/bin:/usr/bin:/bin"})
    return (["g++", "-O2", "-std=c++17", "-pipe", "-o", exe, path], None)


class _Tainted(Exception):
    pass


def _tol(sub: dict):
    t = sub.get("float_tol")
    return (float(t.get("abs", 0.0)), float(t.get("rel", 0.0))) if t else None


def _check_taint(res: RunResult, before: Dict, workdir: str) -> None:
    changed = fs_diff_clean(before, workdir)
    if res.survivors or changed:
        raise _Tainted(f"survivors={len(res.survivors)} fs_changes={len(changed)}")


def judge(sub: dict) -> dict:
    lang, source, tests = sub["lang"], sub["source"], sub["tests"]
    L = sub.get("limits", {})
    lim = Limits(cpu_s=float(L.get("cpu_s", 1.0)), mem_mb=int(L.get("mem_mb", 256)),
                 fsize_bytes=int(L.get("output_bytes", 1 << 20)))
    clim = Limits(cpu_s=float(L.get("compile_cpu_s", 10.0)), mem_mb=int(L.get("compile_mem_mb", 1024)),
                  fsize_bytes=64 << 20, nproc_extra=64, nofile=256)
    tol = _tol(sub)
    before = fs_snapshot()
    workdir = tempfile.mkdtemp(prefix="v-", dir=TMP_BASE)
    out = {"verdict": "IE", "failed_test": None, "time_ms": 0, "mem_kb": 0, "detail": "", "tainted": False}
    try:
        try:
            if lang == "python":
                path = os.path.join(workdir, "sol.py")
                with open(path, "w") as f:
                    f.write(source)
                cres = run_sandboxed([sys.executable, "-I", "-m", "py_compile", path], b"", workdir, clim)
                _check_taint(cres, before, workdir)
                if cres.status != "ok":
                    return _ce(out, cres)
                argv = [sys.executable, "-I", path]
            elif lang == "cpp":
                path = os.path.join(workdir, "sol.cpp")
                exe = os.path.join(workdir, "sol")
                with open(path, "w") as f:
                    f.write(source)
                cargv, cenv = cpp_compile(path, exe)
                cres = run_sandboxed(cargv, b"", workdir, clim, cenv)
                _check_taint(cres, before, workdir)
                if cres.status != "ok":
                    return _ce(out, cres)
                argv = [exe]
            else:
                out["detail"] = "unsupported language"
                return out

            max_cpu = 0.0
            max_rss = 0
            for i, t in enumerate(tests, 1):
                rundir = tempfile.mkdtemp(prefix="r-", dir=workdir)
                try:
                    res = run_sandboxed(argv, t["input"].encode(), rundir, lim)
                finally:
                    shutil.rmtree(rundir, ignore_errors=True)
                _check_taint(res, before, workdir)
                max_cpu, max_rss = max(max_cpu, res.cpu_s), max(max_rss, res.maxrss_kb)
                out.update(time_ms=int(max_cpu * 1000), mem_kb=max_rss)
                v = {"tle": "TLE", "mle": "MLE", "re": "RE", "ole": "RE"}.get(res.status)
                if v is None and not compare(t["expected"].encode(), res.stdout, tol):
                    v = "WA"
                if v:
                    out.update(verdict=v, failed_test=i)
                    out["detail"] = {"ole": "output limit exceeded"}.get(
                        res.status, f"signal {res.sig}" if res.sig else f"exit code {res.exit_code}" if v == "RE" else "")
                    return out
            out["verdict"] = "AC"
            return out
        except _Tainted as e:
            out.update(verdict="IE", tainted=True, detail=f"tainted environment: {e}")
            return out
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _ce(out: dict, cres: RunResult) -> dict:
    log = cres.stderr.decode("utf-8", "replace")
    log = log.replace("/tmp/", "").replace("v-", "")[:CE_LOG_MAX]
    out.update(verdict="CE", detail=log if cres.status == "re" else f"compile {cres.status}")
    return out
