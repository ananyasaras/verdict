#!/usr/bin/env bash
# Proves the escape tests can fail: build judge images with ONE defence removed, expect the named test to go red.
set -uo pipefail
cd "$(dirname "$0")/.."
M=$(mktemp -d); trap 'rm -rf "$M"; docker images --format "{{.Repository}}:{{.Tag}}" | grep "verdict-judge:mut-" | xargs -r docker rmi >/dev/null' EXIT
mutant() { n=$1; mkdir -p "$M/$n/judge"; cp -r judge/verdict_judge judge/Dockerfile "$M/$n/judge/"
  python3 - "$M/$n/judge/verdict_judge/$2" "$3" "$4" <<'PY'
import sys
p,old,new=sys.argv[1:4]; s=open(p).read(); assert old in s, old; open(p,"w").write(s.replace(old,new,1))
PY
  docker build -q -t "verdict-judge:mut-$n" -f "$M/$n/judge/Dockerfile" "$M/$n" >/dev/null; }
mutant nodump  sandbox.py "if libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:" "if False:"
mutant nofsdiff judge.py  "    after = fs_snapshot(exclude=workdir)" "    return []"
mutant nonproc sandbox.py "resource.setrlimit(resource.RLIMIT_NPROC, (nproc, nproc))" "pass"
mutant noas    sandbox.py "resource.setrlimit(resource.RLIMIT_AS, (mem, mem))" "pass"
mutant nokillpg sandbox.py "def _killpg(pgid: int) -> None:" $'def _killpg(pgid: int) -> None:\n    return'
mutant nowall  sandbox.py "if time.monotonic() - t0 > lim.wall():" "if False:"
mutant leakexp judge.py '                    res = run_sandboxed(argv, t["input"].encode(), rundir, lim)' '                    open(os.path.join(rundir, "expected.txt"), "w").write(t["expected"])
                    res = run_sandboxed(argv, t["input"].encode(), rundir, lim)'
fail=0
for m in nodump:read_parent_proc nofsdiff:tamper_tmp nonproc:fork_limit noas:memory_cap nokillpg:background_same_group nowall:sleep_dodge_py leakexp:find_expected; do
  img=${m%%:*}; k=${m##*:}
  if VERDICT_IMAGE=verdict-judge:mut-$img timeout 150 .venv/bin/pytest tests/test_escape.py -q -k "$k" >/dev/null 2>&1; then
    echo "SURVIVED (bad): without '$img' test '$k' still passes"; fail=1
  else echo "killed (good): without '$img' test '$k' fails"; fi
done
exit $fail
