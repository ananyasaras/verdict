#!/usr/bin/env bash
# Package the judge as a Lambda zip (direct upload, no S3).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
python3 - <<'PY'
import zipfile, pathlib
out = pathlib.Path("build/judge.zip")
out.unlink(missing_ok=True)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.write("judge/lambda_handler.py", "lambda_handler.py")
    for p in sorted(pathlib.Path("judge/verdict_judge").glob("*.py")):
        z.write(p, f"verdict_judge/{p.name}")
print(f"judge.zip: {out.stat().st_size/1024:.1f} KB")
PY
