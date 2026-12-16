"""Hidden-test loading (ADR 0001, approved for local development). Reads a tests root laid out by scripts/pack_tests.py:
    <root>/<bundle_id>/MANIFEST.json                    {"problems": {id: {"bytes": n, "files": {relpath: sha256}}}}
    <root>/<bundle_id>/<problem>/problem.json           {"id", "limits", "float_tol", "tests": [{"in": file, "out": file}]}
    <root>/<bundle_id>/<problem>/<test files>
`bundle_id` = first 16 hex of sha256 over the canonical manifest, so a bundle id certifies its own contents. Several bundles live side
by side: a submission is PINNED to the bundle that was current when it was submitted, and a retry loads that same bundle even if a newer
one has been published since. Locally <root> is a directory; on Lambda it is /opt/verdict/tests (a layer on the dispatcher). The judge
sandbox never sees this directory."""
import hashlib
import json
import os
import re
import threading

MAX_PROBLEM_BYTES = 5 * 1024 * 1024
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
BUNDLE_RE = re.compile(r"^[0-9a-f]{16}$")


class ProblemNotFound(KeyError):
    pass


class BundleUnavailable(KeyError):
    pass


class IntegrityError(Exception):
    pass


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def bundle_id_of(problems_manifest: dict) -> str:
    return hashlib.sha256(json.dumps(problems_manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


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
        self._manifests, self._cache, self._lock = {}, {}, threading.Lock()
        self.disk_reads = 0                                      # for tests: proves the cache works
        if not self.bundles():                                   # fail fast at init (cold start), not on the first submission
            raise BundleUnavailable(f"no test bundle under {root}")

    def bundles(self) -> list:
        return sorted(d for d in os.listdir(self.root) if BUNDLE_RE.match(d) and os.path.isfile(os.path.join(self.root, d, "MANIFEST.json")))

    def _manifest(self, bundle_id: str) -> dict:
        if not BUNDLE_RE.match(bundle_id or "") or bundle_id not in self.bundles():
            raise BundleUnavailable(bundle_id)
        if bundle_id not in self._manifests:
            with open(os.path.join(self.root, bundle_id, "MANIFEST.json")) as f:
                probs = json.load(f)["problems"]
            if bundle_id_of(probs) != bundle_id:                 # the id certifies the manifest
                raise IntegrityError(f"bundle {bundle_id}: manifest does not match its id")
            self._manifests[bundle_id] = probs
        return self._manifests[bundle_id]

    def load(self, problem_id: str, bundle_id: str) -> dict:
        """-> {"tests": [{"input","expected"}], "limits": {...}, "float_tol": {...}|None, "bundle": id}  (bundle is REQUIRED: pinned)"""
        with self._lock:
            manifest = self._manifest(bundle_id)
            if not ID_RE.match(problem_id or "") or problem_id not in manifest:
                raise ProblemNotFound(problem_id)
            key = (bundle_id, problem_id)
            if key in self._cache:
                return self._cache[key]
            ent = manifest[problem_id]
            if ent["bytes"] > self.max_bytes:
                raise IntegrityError(f"{problem_id}: {ent['bytes']} bytes exceeds the {self.max_bytes} byte cap")
            pdir = os.path.join(self.root, bundle_id, problem_id)
            data = {}
            for rel, want in ent["files"].items():              # verify EVERY file against the manifest before using any of it
                p = safe_path(pdir, rel)
                self.disk_reads += 1
                if sha256_file(p) != want:
                    raise IntegrityError(f"{bundle_id}/{problem_id}/{rel}: hash mismatch")
                with open(p, "rb") as f:
                    data[rel] = f.read()
            spec = json.loads(data["problem.json"])
            tests = [{"input": data[t["in"]].decode(), "expected": data[t["out"]].decode()} for t in spec["tests"]]
            out = {"tests": tests, "limits": spec.get("limits", {}), "float_tol": spec.get("float_tol"), "bundle": bundle_id}
            self._cache[key] = out
            return out
