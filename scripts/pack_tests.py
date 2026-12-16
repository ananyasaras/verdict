#!/usr/bin/env python3
"""Pack problems into a versioned test bundle inside a Lambda layer zip (extracts to /opt/verdict/tests/<bundle_id>/...).
Hidden tests must come from a gitignored directory. Bundle ids are content hashes; older bundles are carried over with --keep so
submissions pinned to them can still be retried.
usage: pack_tests.py <problems_dir> <out.zip> [--allow-tracked] [--keep <extracted tests root with older bundles>]"""
import hashlib
import json
import shutil
import os
import re
import subprocess
import sys
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "services"))
from verdict_svc import wire  # noqa: E402
from verdict_svc.problems import BUNDLE_RE, bundle_id_of  # noqa: E402

MAX_PROBLEM_BYTES = 5 * 1024 * 1024
MAX_ZIP_BYTES = 45 * 1024 * 1024        # under the 50 MB direct-upload limit with headroom
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def die(msg):
    sys.exit(f"pack_tests: {msg}")


def main():
    argv = sys.argv[1:]
    keep = None
    if "--keep" in argv:
        i = argv.index("--keep"); keep = argv[i + 1]; del argv[i:i + 2]
    args = [a for a in argv if not a.startswith("--")]
    allow_tracked = "--allow-tracked" in argv
    if len(args) != 2:
        die(__doc__)
    src, out = os.path.abspath(args[0]), args[1]
    repo = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=src, capture_output=True, text=True)
    if repo.returncode == 0 and not allow_tracked:
        ignored = subprocess.run(["git", "check-ignore", "-q", src + "/x"], cwd=repo.stdout.strip()).returncode == 0
        if not ignored:
            die(f"{src} is inside a git repo and NOT ignored. Hidden tests must live in a gitignored dir (data/hidden_tests/). "
                "Use --allow-tracked only for the public sample.")
    manifest, total = {}, 0
    for pid in sorted(os.listdir(src)):
        pdir = os.path.join(src, pid)
        if not os.path.isdir(pdir):
            continue
        if not ID_RE.match(pid):
            die(f"bad problem id {pid!r}")
        spec = json.load(open(os.path.join(pdir, "problem.json")))
        if spec.get("id") != pid or not spec.get("tests"):
            die(f"{pid}: problem.json must have id == directory name and a non-empty tests list")
        files = {"problem.json"} | {t[k] for t in spec["tests"] for k in ("in", "out")}
        entry, size = {}, 0
        for rel in sorted(files):
            if os.path.isabs(rel) or ".." in rel.split("/") or "\\" in rel:
                die(f"{pid}: unsafe path {rel!r}")
            p = os.path.join(pdir, rel)
            if os.path.islink(p) or not os.path.isfile(p):
                die(f"{pid}: {rel} missing or a symlink")
            size += os.path.getsize(p)
            entry[rel] = hashlib.sha256(open(p, "rb").read()).hexdigest()
        if size > MAX_PROBLEM_BYTES:
            die(f"{pid}: {size} bytes of test data exceeds the {MAX_PROBLEM_BYTES} byte per-problem cap (6 MB invoke payload)")
        tests = [{"input": open(os.path.join(pdir, t["in"]), encoding="utf-8").read(),
                  "expected": open(os.path.join(pdir, t["out"]), encoding="utf-8").read()} for t in spec["tests"]]
        try:                                                    # the REAL serialized request, worst-case source included
            wire.tests_budget_ok(tests)
        except wire.RequestTooLarge as e:
            die(f"{pid}: {e}")
        manifest[pid] = {"bytes": size, "files": entry}
        total += size
    if not manifest:
        die("no problems found")
    bid = bundle_id_of(manifest)
    base = f"verdict/tests/{bid}"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(f"{base}/MANIFEST.json", json.dumps({"problems": manifest}, indent=1, sort_keys=True))
        for pid, ent in manifest.items():
            for rel in ent["files"]:
                z.write(os.path.join(src, pid, rel), f"{base}/{pid}/{rel}")
        carried = []
        if keep:
            for d in sorted(os.listdir(keep)):
                if BUNDLE_RE.match(d) and d != bid and os.path.isfile(os.path.join(keep, d, "MANIFEST.json")):
                    for dp, _, fns in os.walk(os.path.join(keep, d)):
                        for fn in fns:
                            full = os.path.join(dp, fn)
                            z.write(full, f"verdict/tests/{os.path.relpath(full, keep)}")
                    carried.append(d)
    zsize = os.path.getsize(out)
    if zsize > MAX_ZIP_BYTES:
        os.unlink(out)
        die(f"zip is {zsize} bytes, over the {MAX_ZIP_BYTES} byte budget for one layer")
    print(f"bundle {bid}: {len(manifest)} problem(s), {total} bytes of tests, carried-over bundles {carried}, zip {zsize} bytes -> {out}")


if __name__ == "__main__":
    main()
