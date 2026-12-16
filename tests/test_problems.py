import json
import os
import shutil
import subprocess
import sys
import zipfile

import pytest
from verdict_svc.problems import IntegrityError, ProblemNotFound, ProblemStore

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK = [sys.executable, os.path.join(REPO, "scripts", "pack_tests.py")]
SAMPLE = os.path.join(REPO, "examples", "problems")


def pack_and_extract(src, tmp_path, *flags):
    z = tmp_path / "layer.zip"
    r = subprocess.run([*PACK, src, str(z), *flags], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    root = tmp_path / "opt"
    zipfile.ZipFile(z).extractall(root)
    return str(root / "verdict" / "tests"), z


def make_problem_dir(base, pid="p1", tests=(("1 2\n", "3\n"),), extra=None):
    d = base / pid; d.mkdir(parents=True)
    spec = {"id": pid, "limits": {"cpu_s": 2}, "float_tol": {"abs": 1e-6, "rel": 1e-6}, "tests": []}
    for i, (inp, out) in enumerate(tests, 1):
        (d / f"{i}.in").write_text(inp); (d / f"{i}.out").write_text(out)
        spec["tests"].append({"in": f"{i}.in", "out": f"{i}.out"})
    spec.update(extra or {})
    (d / "problem.json").write_text(json.dumps(spec))
    return base


def test_sample_problem_packs_and_loads(tmp_path):
    root, z = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    assert z.stat().st_size < 45 * 1024 * 1024
    p = ProblemStore(root).load("aplusb")
    assert p["tests"][0] == {"input": "1 2\n", "expected": "3\n"} and len(p["tests"]) == 3
    assert p["limits"]["cpu_s"] == 1 and len(p["sha"]) == 64


def test_second_load_comes_from_memory_not_disk(tmp_path):
    root, _ = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    s = ProblemStore(root)
    a = s.load("aplusb"); reads = s.disk_reads
    assert reads > 0
    for _ in range(100):
        assert s.load("aplusb") is a
    assert s.disk_reads == reads


def test_tampered_test_file_is_detected_before_use(tmp_path):
    root, _ = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    (tmp_path / "opt" / "verdict" / "tests" / "aplusb" / "02.out").write_text("999\n")       # someone edits an expected answer
    with pytest.raises(IntegrityError):
        ProblemStore(root).load("aplusb")


@pytest.mark.parametrize("bad", ["../etc/passwd", "a/../b", "", "x" * 40, "a b", "/abs", "aplusb/../aplusb"])
def test_unsafe_or_unknown_problem_ids_are_rejected(tmp_path, bad):
    root, _ = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    with pytest.raises(ProblemNotFound):
        ProblemStore(root).load(bad)


def test_packer_rejects_path_traversal_in_problem_json(tmp_path):
    base = make_problem_dir(tmp_path / "src")
    spec = json.loads((base / "p1" / "problem.json").read_text()); spec["tests"][0]["in"] = "../../etc/passwd"
    (base / "p1" / "problem.json").write_text(json.dumps(spec))
    r = subprocess.run([*PACK, str(base), str(tmp_path / "o.zip"), "--allow-tracked"], capture_output=True, text=True)
    assert r.returncode != 0 and "unsafe path" in r.stderr


def test_packer_rejects_symlinked_test_file(tmp_path):
    base = make_problem_dir(tmp_path / "src")
    secret = tmp_path / "secret"; secret.write_text("x")
    (base / "p1" / "1.in").unlink(); os.symlink(secret, base / "p1" / "1.in")
    r = subprocess.run([*PACK, str(base), str(tmp_path / "o.zip"), "--allow-tracked"], capture_output=True, text=True)
    assert r.returncode != 0 and "symlink" in r.stderr


def test_per_problem_size_cap_is_enforced_at_pack_time(tmp_path):
    base = make_problem_dir(tmp_path / "src", tests=(("1\n", "x" * (5 * 1024 * 1024 + 1)),))
    r = subprocess.run([*PACK, str(base), str(tmp_path / "o.zip"), "--allow-tracked"], capture_output=True, text=True)
    assert r.returncode != 0 and "exceeds" in r.stderr


def test_size_cap_is_also_enforced_at_load_time(tmp_path):
    root, _ = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    with pytest.raises(IntegrityError):
        ProblemStore(root, max_bytes=10).load("aplusb")


def test_packer_refuses_a_directory_git_does_not_ignore(tmp_path):
    # examples/ is tracked by git: packing it WITHOUT --allow-tracked must fail
    r = subprocess.run([*PACK, SAMPLE, str(tmp_path / "o.zip")], capture_output=True, text=True)
    assert r.returncode != 0 and "NOT ignored" in r.stderr
    assert not (tmp_path / "o.zip").exists()


def test_packer_accepts_the_gitignored_hidden_tests_dir_and_git_never_sees_it(tmp_path):
    hidden = os.path.join(REPO, "data", "hidden_tests", "_pytest_tmp")
    shutil.rmtree(hidden, ignore_errors=True)
    try:
        make_problem_dir(__import__("pathlib").Path(hidden), "secretp", tests=(("5\n", "25\n"),))
        r = subprocess.run([*PACK, hidden, str(tmp_path / "o.zip")], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        status = subprocess.run(["git", "status", "--porcelain", "--", "data"], cwd=REPO, capture_output=True, text=True).stdout
        assert status.strip() == ""                                  # git sees nothing under data/
        assert subprocess.run(["git", "check-ignore", "-q", "data/hidden_tests/anything/x.in"], cwd=REPO).returncode == 0
    finally:
        shutil.rmtree(os.path.join(REPO, "data", "hidden_tests"), ignore_errors=True)


@pytest.mark.local_aws
def test_worker_judges_with_the_real_loader(make_env, tmp_path):
    """Pipeline run where load_problem is ProblemStore.load: the event handed to the judge carries the packed tests."""
    from verdict_svc import api
    from verdict_svc.backends import FakeJudge
    from verdict_svc.worker import Worker
    root, _ = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    ps = ProblemStore(root)
    seen = []

    class Spy(FakeJudge):
        def judge(self, event):
            seen.append(event); return super().judge(event)
    env = make_env()
    sid = api.submit(env.store, env.queue, contest="c", contest_start=0, user="u", problem="aplusb", lang="python", source="AC x")["id"]
    w = Worker(env.store, env.queue, Spy(), ps.load, lease_s=30)
    while env.store.get_meta(sid)["status"] != "DONE":
        w.run_once(wait_s=1)
    assert [t["expected"] for t in seen[0]["tests"]] == ["3\n", "0\n", "2000000000\n"]
    assert seen[0]["limits"] == {"cpu_s": 1, "mem_mb": 256}
