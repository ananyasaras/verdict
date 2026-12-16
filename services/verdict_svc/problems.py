"""Hidden-test loading (ADR 0001). Reads a directory laid out by scripts/pack_tests.py:
    <root>/MANIFEST.json                      {"problems": {id: {"bytes": n, "files": {relpath: sha256}}}}
    <root>/<id>/problem.json                  {"id", "limits", "float_tol", "tests": [{"in": file, "out": file}]}
    <root>/<id>/<test files>
Locally <root> is a directory; on Lambda it is /opt/verdict/tests (a layer on the dispatcher). Never read by the judge sandbox."""
import hashlib
import json
import os
import re
import threading

MAX_PROBLEM_BYTES = 5 * 1024 * 1024
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


class ProblemNotFound(KeyError):
    pass


class IntegrityError(Exception):
    pass


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_path(root: str, rel: str) -> str:
    """Resolve rel inside root; reject traversal, absolute paths and symlinks."""
    if os.path.isabs(rel) or ".." in rel.split("/") or "\\" in rel:
        raise IntegrityError(f"unsafe path: {rel!r}")
    p = os.path.join(root, rel)
    if os.path.islink(p) or not os.path.realpath(p).startswith(os.path.realpath(root) + os.sep):
        raise IntegrityError(f"unsafe path: {rel!r}")
    return p


class ProblemStore:
    def __init__(self, root: str, max_bytes: int = MAX_PROBLEM_BYTES):
        self.root, self.max_bytes = root, max_bytes
        with open(os.path.join(root, "MANIFEST.json")) as f:     # fail fast at init (cold start), not on the first submission
            self.manifest = json.load(f)["problems"]
        self._cache, self._lock = {}, threading.Lock()
        self.disk_reads = 0                                      # for tests: proves the cache works

    def load(self, problem_id: str) -> dict:
        """-> {"tests": [{"input","expected"}], "limits": {...}, "float_tol": {...}|None, "sha": manifest hash}"""
        if not ID_RE.match(problem_id or "") or problem_id not in self.manifest:
            raise ProblemNotFound(problem_id)
        with self._lock:
            if problem_id in self._cache:
                return self._cache[problem_id]
            ent = self.manifest[problem_id]
            if ent["bytes"] > self.max_bytes:
                raise IntegrityError(f"{problem_id}: {ent['bytes']} bytes exceeds the {self.max_bytes} byte cap")
            pdir = os.path.join(self.root, problem_id)
            data = {}
            for rel, want in ent["files"].items():              # verify EVERY file against the manifest before using any of it
                p = safe_path(pdir, rel)
                self.disk_reads += 1
                if sha256_file(p) != want:
                    raise IntegrityError(f"{problem_id}/{rel}: hash mismatch")
                with open(p, "rb") as f:
                    data[rel] = f.read()
            spec = json.loads(data["problem.json"])
            tests = [{"input": data[t["in"]].decode(), "expected": data[t["out"]].decode()} for t in spec["tests"]]
            out = {"tests": tests, "limits": spec.get("limits", {}), "float_tol": spec.get("float_tol"),
                   "sha": hashlib.sha256(json.dumps(ent["files"], sort_keys=True).encode()).hexdigest()}
            self._cache[problem_id] = out
            return out
