"""Build real test bundles with scripts/pack_tests.py (what the Lambda layer will contain), for tests."""
import json
import os
import subprocess
import sys
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK = [sys.executable, os.path.join(REPO, "scripts", "pack_tests.py")]


def write_problem(base, pid, tests, limits=None):
    d = base / pid; d.mkdir(parents=True)
    spec = {"id": pid, "limits": limits or {"cpu_s": 1, "mem_mb": 256, "compile_cpu_s": 10}, "tests": []}
    for i, (inp, out) in enumerate(tests, 1):
        (d / f"{i:02d}.in").write_text(inp); (d / f"{i:02d}.out").write_text(out)
        spec["tests"].append({"in": f"{i:02d}.in", "out": f"{i:02d}.out"})
    (d / "problem.json").write_text(json.dumps(spec))
    return base


def build_bundles(tmp_path, problem_dirs):
    """Pack each source dir as the next bundle version (older ones carried over). Returns (tests_root, [bundle ids oldest..newest])."""
    ids, keep = [], None
    for n, src in enumerate(problem_dirs):
        z = tmp_path / f"layer{n}.zip"
        cmd = [*PACK, str(src), str(z), "--allow-tracked"] + (["--keep", keep] if keep else [])
        r = subprocess.run(cmd, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        ids.append(r.stdout.split()[1].rstrip(":"))
        root = tmp_path / f"opt{n}"
        zipfile.ZipFile(z).extractall(root)
        keep = str(root / "verdict" / "tests")
    return keep, ids
