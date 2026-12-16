#!/usr/bin/env bash
# Proves the pipeline tests can fail: copy services/, remove ONE defence, expect the named tests to go red.
set -uo pipefail
cd "$(dirname "$0")/.."
M=$(mktemp -d); trap 'rm -rf "$M"' EXIT
fail=0
run() { # name  file  old  new  test-selector  [old2 new2]   (second pair for defences that exist in two layers)
  name=$1; rm -rf "$M/$name"; mkdir -p "$M/$name"; cp -r services "$M/$name/services"
  python3 - "$M/$name/services/verdict_svc/$2" "$3" "$4" "${6:-}" "${7:-}" <<'PY'
import sys
p,old,new,old2,new2=sys.argv[1:6]; s=open(p).read(); assert old in s, "mutation target not found: "+old
s=s.replace(old,new,1)
if old2:
    assert old2 in s, "mutation target not found: "+old2
    s=s.replace(old2,new2,1)
open(p,"w").write(s)
PY
  if timeout 300 .venv/bin/pytest ${TESTS:-tests/test_pipeline.py} -q -x -o pythonpath="judge $M/$name/services tests" -k "$5" >/dev/null 2>&1; then
    echo "SURVIVED (bad): $name  (tests '$5' still pass)"; fail=1
  else echo "killed (good): $name"; fi
}
run claim_no_guard    store.py  'ConditionExpression="attribute_exists(PK) AND (#s=:pend OR (#s=:run AND lease_until < :now))"' 'ConditionExpression="attribute_exists(PK)"' "delivered_twice"
run no_lease_takeover store.py  'ConditionExpression="attribute_exists(PK) AND (#s=:pend OR (#s=:run AND lease_until < :now))"' 'ConditionExpression="attribute_exists(PK) AND #s=:pend"' "killed_mid_judge"
# the lease-token check exists twice (Python pre-check + DynamoDB condition): removing ONE is survivable by design, remove BOTH:
run complete_no_token store.py  'or meta.get("lease_token") != token' '' "lost_its_lease" '"ConditionExpression": "#s=:run AND lease_token=:tok"' '"ConditionExpression": "#s=:run"'
run ack_before_done   worker.py '        self.stats["claimed"] += 1' '        self.stats["claimed"] += 1
        self.queue.delete(msg)' "killed_mid_judge"
run no_optimistic_lock store.py 'cond = "attribute_not_exists(PK)" if cur is None else "ver = :ev"' 'cond = "attribute_exists(PK) OR attribute_not_exists(PK)"' "many_verdicts"
run non_atomic        store.py  'self.c.transact_write_items(TransactItems=items)' '[self.c.transact_write_items(TransactItems=[i]) for i in items]' "rolls_back"
run no_ledger_keying  store.py  'ledger[sid] = {"ts": int(meta["submitted_at"]), "cls": cls}' 'ledger[sid + str(time.time())] = {"ts": int(meta["submitted_at"]), "cls": cls}' "delivered_twice or redelivery"

# ---- sweeper mutants ----
TESTS=tests/test_sweeper.py
run sweeper_no_cas      sweeper.py 'elif self.store.mark_requeued(m, now):' 'elif True:' "two_sweepers"
run sweeper_no_backoff  sweeper.py '            if now < due_at:' '            if False:' "backoff"
run no_marker_on_create store.py   '                {"Put": {"TableName": self.t, "Item": _item(mk)}},' '' "acceptance"
run marker_kept_after_done store.py 'items = [done, {"Delete": {"TableName": self.t, "Key": _item(marker_key(meta["submitted_at"], sid))}}]' 'items = [done]' "late_original"
run marker_cas_ignored  store.py   'ConditionExpression="attribute_exists(PK) AND n = :n",' 'ConditionExpression="attribute_exists(PK)",' "two_sweepers or backoff"

# ---- hidden-test loader mutants ----
TESTS=tests/test_problems.py
run loader_no_hash_check problems.py '                if sha256_file(p) != want:' '                if False:' "tampered"
run loader_no_cache      problems.py '            if problem_id in self._cache:
                return self._cache[problem_id]' '            if False:
                return self._cache[problem_id]' "memory_not_disk"
# the id check exists twice (regex + manifest membership); removing only the regex survives by design, so remove BOTH:
run loader_no_id_checks  problems.py 'if not ID_RE.match(problem_id or "") or problem_id not in self.manifest:' 'if False:' "unsafe_or_unknown"
run loader_no_size_cap   problems.py '            if ent["bytes"] > self.max_bytes:' '            if False:' "load_time"
exit $fail
