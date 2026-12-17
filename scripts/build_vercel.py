#!/usr/bin/env python3
"""Assemble the Vercel project directory (deploy/vercel/, git-ignored, regenerated every time):
  public/            the static site (served by Vercel's CDN, not by the function)
  api/index.py       the WSGI entry (the only function)
  verdict_svc/       the backend package;  statements/   public problem statements
  tests_bundle/      the packed problem tests (the function reads them; they are NOT in public/, so visitors cannot fetch them)
usage: build_vercel.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.join(REPO, "deploy", "vercel")

CSP = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
SEC = [{"key": "X-Content-Type-Options", "value": "nosniff"}, {"key": "Referrer-Policy", "value": "no-referrer"}, {"key": "Content-Security-Policy", "value": CSP}]


def main():
    if os.path.isdir(OUT):                       # keep .vercel (the project link); everything else is regenerated
        for n in os.listdir(OUT):
            if n != ".vercel":
                p = os.path.join(OUT, n)
                shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    os.makedirs(os.path.join(OUT, "api"))
    shutil.copytree(os.path.join(REPO, "web"), os.path.join(OUT, "public"))
    shutil.copytree(os.path.join(REPO, "services", "verdict_svc"), os.path.join(OUT, "verdict_svc"), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(os.path.join(REPO, "examples", "statements"), os.path.join(OUT, "statements"))
    with tempfile.TemporaryDirectory() as t:
        z = os.path.join(t, "layer.zip")
        r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "pack_tests.py"), os.path.join(REPO, "examples", "problems"), z, "--allow-tracked"], capture_output=True, text=True)
        if r.returncode:
            sys.exit(r.stderr)
        zipfile.ZipFile(z).extractall(t)
        shutil.copytree(os.path.join(t, "verdict", "tests"), os.path.join(OUT, "tests_bundle"))
        bundle = r.stdout.split()[1].rstrip(":")
    with open(os.path.join(OUT, "api", "index.py"), "w") as f:
        f.write('import os, sys\nsys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))\n'
                'os.environ.setdefault("VERDICT_ROOT", os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))\n'
                "from verdict_svc.vercel_entry import build\napp = build()\n")
    with open(os.path.join(OUT, "requirements.txt"), "w") as f:
        f.write("psycopg[binary]>=3.2\nargon2-cffi>=23\nboto3>=1.34\nvercel>=0.13\n")
    cfg = {"rewrites": [{"source": "/api/(.*)", "destination": "/api/index.py"}],
           "headers": [{"source": "/(.*)", "headers": SEC}, {"source": "/api/(.*)", "headers": [{"key": "Cache-Control", "value": "private, no-store"}]}],
           "functions": {"api/index.py": {"maxDuration": 300, "includeFiles": "{verdict_svc,statements,tests_bundle,public}/**"}}}
    with open(os.path.join(OUT, "vercel.json"), "w") as f:
        json.dump(cfg, f, indent=2)
    print(f"built {OUT} (bundle {bundle})")


if __name__ == "__main__":
    main()
