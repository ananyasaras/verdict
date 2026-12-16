#!/usr/bin/env bash
# Build the two application zips for Lambda (direct upload, no S3):
#   build/api.zip         verdict_svc + web + statements + argon2-cffi (Linux x86_64, CPython 3.12 wheels, downloaded from PyPI; boto3 comes from the runtime)
#   build/dispatcher.zip  verdict_svc only (no argon2, no web)
# Plus the tests layer (the PUBLIC sample problem; a real contest packs data/hidden_tests with scripts/pack_tests.py instead):
#   build/sample-tests-layer.zip
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build; rm -rf build/api-deps; PY=${PYTHON:-.venv/bin/python}
$PY -m pip install --quiet --disable-pip-version-check --target build/api-deps --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 --only-binary=:all: -r services/requirements-lambda.txt
$PY scripts/pack_tests.py examples/problems build/sample-tests-layer.zip --allow-tracked
$PY - <<'PY'
import pathlib, zipfile
EXCLUDE = {"devstack.py", "container.py", "throttle_sim.py", "worker_main.py"}      # local-only modules (Docker, test stack)
def add_tree(z, src, dst, pats=("*.py",), skip=()):
    for pat in pats:
        for p in sorted(pathlib.Path(src).rglob(pat)):
            if "__pycache__" in p.parts or p.name in skip:
                continue
            z.write(p, f"{dst}/{p.relative_to(src)}")
def build(out, api):
    out = pathlib.Path(out); out.unlink(missing_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        add_tree(z, "services/verdict_svc", "verdict_svc", skip=EXCLUDE)
        if api:
            add_tree(z, "web", "web", pats=("*.html", "*.js", "*.css", "*.svg"))
            add_tree(z, "examples/statements", "statements", pats=("*.md",))
            for p in sorted(pathlib.Path("build/api-deps").rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts and not p.name.endswith(".pyc"):
                    z.write(p, p.relative_to("build/api-deps"))
    print(f"{out.name}: {out.stat().st_size/1048576:.2f} MB zipped (direct-upload limit 50 MB)")
build("build/api.zip", True); build("build/dispatcher.zip", False)
PY
