import json
import os
import shutil
import subprocess
import sys
import zipfile

import pytest
from verdict_svc import wire
from verdict_svc.problems import BundleUnavailable, IntegrityError, ProblemNotFound, ProblemStore

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK = [sys.executable, os.path.join(REPO, "scripts", "pack_tests.py")]
SAMPLE = os.path.join(REPO, "examples", "problems")


def pack(src, tmp_path, *flags, name="layer.zip", into="opt"):
    z = tmp_path / name
    r = subprocess.run([*PACK, str(src), str(z), *flags], capture_output=True, text=True)
    return r, z


def pack_and_extract(src, tmp_path, *flags, into="opt"):
    r, z = pack(src, tmp_path, *flags)
    assert r.returncode == 0, r.stderr
    root = tmp_path / into
    zipfile.ZipFile(z).extractall(root)
    tests_root = root / "verdict" / "tests"
    bundle = [d for d in os.listdir(tests_root)]
    return str(tests_root), z, r.stdout.split()[1].rstrip(":")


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
    root, z, bid = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    assert z.stat().st_size < 45 * 1024 * 1024
    p = ProblemStore(root).load("aplusb", bid)
    assert p["tests"][0] == {"input": "1 2\n", "expected": "3\n"} and len(p["tests"]) == 3
    assert p["limits"]["cpu_s"] == 1 and p["bundle"] == bid


def test_second_load_comes_from_memory_not_disk(tmp_path):
    root, _, bid = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    s = ProblemStore(root)
    a = s.load("aplusb", bid); reads = s.disk_reads
    assert reads > 0
    for _ in range(100):
        assert s.load("aplusb", bid) is a
    assert s.disk_reads == reads


def test_bundle_id_certifies_its_contents_and_tampering_is_detected(tmp_path):
    root, _, bid = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    (tmp_path / "opt" / "verdict" / "tests" / bid / "aplusb" / "02.out").write_text("999\n")     # someone edits an expected answer
    with pytest.raises(IntegrityError):
        ProblemStore(root).load("aplusb", bid)
    root2, _, bid2 = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked", into="opt2")
    m = tmp_path / "opt2" / "verdict" / "tests" / bid2 / "MANIFEST.json"
    d = json.loads(m.read_text()); d["problems"]["aplusb"]["files"]["02.out"] = "0" * 64; m.write_text(json.dumps(d))
    with pytest.raises(IntegrityError):                                                          # manifest edited: id no longer matches
        ProblemStore(root2).load("aplusb", bid2)


@pytest.mark.parametrize("bad", ["../etc/passwd", "a/../b", "", "x" * 40, "a b", "/abs", "aplusb/../aplusb"])
def test_unsafe_or_unknown_problem_ids_are_rejected(tmp_path, bad):
    root, _, bid = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    with pytest.raises(ProblemNotFound):
        ProblemStore(root).load(bad, bid)


@pytest.mark.parametrize("bad", ["", None, "../x", "0" * 16, "f" * 15, "zzzzzzzzzzzzzzzz"])
def test_unknown_or_unsafe_bundle_ids_are_rejected(tmp_path, bad):
    root, _, _ = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    with pytest.raises(BundleUnavailable):
        ProblemStore(root).load("aplusb", bad)


def test_packer_rejects_path_traversal_in_problem_json(tmp_path):
    base = make_problem_dir(tmp_path / "src")
    spec = json.loads((base / "p1" / "problem.json").read_text()); spec["tests"][0]["in"] = "../../etc/passwd"
    (base / "p1" / "problem.json").write_text(json.dumps(spec))
    r, _ = pack(base, tmp_path, "--allow-tracked")
    assert r.returncode != 0 and "unsafe path" in r.stderr


def test_packer_rejects_symlinked_test_file(tmp_path):
    base = make_problem_dir(tmp_path / "src")
    secret = tmp_path / "secret"; secret.write_text("x")
    (base / "p1" / "1.in").unlink(); os.symlink(secret, base / "p1" / "1.in")
    r, _ = pack(base, tmp_path, "--allow-tracked")
    assert r.returncode != 0 and "symlink" in r.stderr


def test_per_problem_file_size_cap_is_enforced_at_pack_time(tmp_path):
    base = make_problem_dir(tmp_path / "src", tests=(("1\n", "x" * (5 * 1024 * 1024 + 1)),))
    r, _ = pack(base, tmp_path, "--allow-tracked")
    assert r.returncode != 0 and "exceeds" in r.stderr


def test_size_cap_is_also_enforced_at_load_time(tmp_path):
    root, _, bid = pack_and_extract(SAMPLE, tmp_path, "--allow-tracked")
    with pytest.raises(IntegrityError):
        ProblemStore(root, max_bytes=10).load("aplusb", bid)


def test_packer_refuses_a_directory_git_does_not_ignore(tmp_path):
    r, z = pack(SAMPLE, tmp_path)
    assert r.returncode != 0 and "NOT ignored" in r.stderr and not z.exists()


def test_packer_accepts_the_gitignored_hidden_tests_dir_and_git_never_sees_it(tmp_path):
    hidden = os.path.join(REPO, "data", "hidden_tests", "_pytest_tmp")
    shutil.rmtree(hidden, ignore_errors=True)
    try:
        make_problem_dir(__import__("pathlib").Path(hidden), "secretp", tests=(("5\n", "25\n"),))
        r, _ = pack(hidden, tmp_path)
        assert r.returncode == 0, r.stderr
        assert subprocess.run(["git", "status", "--porcelain", "--", "data"], cwd=REPO, capture_output=True, text=True).stdout.strip() == ""
        assert subprocess.run(["git", "check-ignore", "-q", "data/hidden_tests/anything/x.in"], cwd=REPO).returncode == 0
    finally:
        shutil.rmtree(os.path.join(REPO, "data", "hidden_tests"), ignore_errors=True)


# ---- the request-size rule: file size alone proves nothing ----------------------------------------------------------------
def test_a_problem_under_the_file_cap_can_still_blow_the_request_limit(tmp_path):
    # 1 MB of control bytes is far under the 5 MB file cap but serializes to 6 MB of \u0001 escapes
    base = make_problem_dir(tmp_path / "src", tests=(("\x01" * (1024 * 1024), "1\n"),))
    r, _ = pack(base, tmp_path, "--allow-tracked")
    assert r.returncode != 0 and "worst-case request" in r.stderr


def test_worst_case_source_is_budgeted_at_pack_time_to_the_exact_character(tmp_path):
    # quotes serialize to 2 bytes, so the FILE stays under the 5 MB cap while the REQUEST approaches the limit.
    def fits(n):
        try:
            wire.tests_budget_ok([{"input": '"' * n, "expected": "b" * 1000}]); return True
        except wire.RequestTooLarge:
            return False
    lo, hi = 1, 3_000_000
    assert fits(lo) and not fits(hi)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if fits(mid) else (lo, mid)
    assert lo * 1 + 1000 < 5 * 1024 * 1024                    # the largest passing file is under the file cap: only the request budget bites
    ok = make_problem_dir(tmp_path / "ok", tests=(('"' * lo, "b" * 1000),))
    r, _ = pack(ok, tmp_path, "--allow-tracked")
    assert r.returncode == 0, r.stderr                        # exactly at the boundary: accepted
    bad = make_problem_dir(tmp_path / "bad", tests=(('"' * hi, "b" * 1000),))
    r2, _ = pack(bad, tmp_path, "--allow-tracked", name="b.zip")
    assert r2.returncode != 0 and "worst-case request" in r2.stderr     # one character more: rejected


def test_serialization_is_the_single_source_of_truth_for_size():
    ev = {"id": "x" * 36, "lang": "cpp", "source": "\x01" * 100, "tests": [{"input": "é\n", "expected": "\"q\""}], "limits": {}, "float_tol": None}
    raw = wire.serialize_request(ev)
    assert len(raw) == len(wire.check_request(ev, len(raw)))
    with pytest.raises(wire.RequestTooLarge):
        wire.check_request(ev, len(raw) - 1)                # exactly one byte over the limit is rejected, at the byte
    assert json.loads(raw) == ev                            # and the bytes are valid JSON that round-trips


# ---- bundles side by side ----------------------------------------------------------------------------------------------------
def test_old_bundle_is_carried_over_and_both_load(tmp_path):
    v1 = make_problem_dir(tmp_path / "v1src", tests=(("1 2\n", "3\n"),))
    root1, _, b1 = pack_and_extract(v1, tmp_path, "--allow-tracked", into="o1")
    v2 = make_problem_dir(tmp_path / "v2src", tests=(("1 2\n", "4\n"),))                  # the answer was "fixed": a different bundle
    r, z2 = pack(v2, tmp_path, "--allow-tracked", "--keep", root1, name="l2.zip")
    assert r.returncode == 0, r.stderr
    zipfile.ZipFile(z2).extractall(tmp_path / "o2")
    root2 = str(tmp_path / "o2" / "verdict" / "tests")
    b2 = [b for b in ProblemStore(root2).bundles() if b != b1][0]
    ps = ProblemStore(root2)
    assert ps.load("p1", b1)["tests"][0]["expected"] == "3\n"
    assert ps.load("p1", b2)["tests"][0]["expected"] == "4\n"
    assert b1 != b2
