#!/usr/bin/env python3
"""Pack problems into a Lambda layer zip (extracts to /opt/verdict/tests). Hidden tests must come from a gitignored directory.
usage: pack_tests.py <problems_dir> <out.zip> [--allow-tracked]"""
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile

MAX_PROBLEM_BYTES = 5 * 1024 * 1024
MAX_ZIP_BYTES = 45 * 1024 * 1024        # under the 50 MB direct-upload limit with headroom
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def die(msg):
    sys.exit(f"pack_tests: {msg}")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    allow_tracked = "--allow-tracked" in sys.argv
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
        manifest[pid] = {"bytes": size, "files": entry}
        total += size
    if not manifest:
        die("no problems found")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("verdict/tests/MANIFEST.json", json.dumps({"problems": manifest}, indent=1, sort_keys=True))
        for pid, ent in manifest.items():
            for rel in ent["files"]:
                z.write(os.path.join(src, pid, rel), f"verdict/tests/{pid}/{rel}")
    zsize = os.path.getsize(out)
    if zsize > MAX_ZIP_BYTES:
        os.unlink(out)
        die(f"zip is {zsize} bytes, over the {MAX_ZIP_BYTES} byte budget for one layer")
    print(f"packed {len(manifest)} problem(s), {total} bytes of tests, zip {zsize} bytes -> {out}")


if __name__ == "__main__":
    main()
