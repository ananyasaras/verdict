#!/usr/bin/env bash
# Proves the pipeline tests can fail: copy services/, remove ONE defence, expect the named tests to go red.
set -uo pipefail
cd "$(dirname "$0")/.."
M=$(mktemp -d); trap 'rm -rf "$M"' EXIT
fail=0
run() { # name  file  old  new  test-selector  [old2 new2]   (second pair for defences that exist in two layers)
  name=$1; [ -n "${ONLY:-}" ] && ! [[ "$name" =~ $ONLY ]] && return 0
  rm -rf "$M/$name"; mkdir -p "$M/$name"; cp -r services "$M/$name/services"
  python3 - "$M/$name/services/verdict_svc/$2" "$3" "$4" "${6:-}" "${7:-}" <<'PY'
import sys
p,old,new,old2,new2=sys.argv[1:6]; s=open(p).read(); assert old in s, "mutation target not found: "+old
s=s.replace(old,new,1)
if old2:
    assert old2 in s, "mutation target not found: "+old2
    s=s.replace(old2,new2,1)
open(p,"w").write(s)
PY
  [ $? -eq 0 ] || { echo "ERROR (mutation NOT applied, result invalid): $name"; fail=1; return 0; }
  timeout 300 .venv/bin/pytest ${TESTS:-tests/test_pipeline.py} -q -x -o pythonpath="judge $M/$name/services tests" -k "$5" >/dev/null 2>&1; rc=$?
  if [ $rc -eq 0 ]; then echo "SURVIVED (bad): $name  (tests '$5' still pass)"; fail=1
  elif [ $rc -eq 5 ]; then echo "ERROR (no tests selected by '$5'): $name"; fail=1
  else echo "killed (good): $name"; fi
}
run claim_no_guard    store.py  'ConditionExpression="attribute_exists(PK) AND (#s=:pend OR (#s=:run AND lease_until < :now))"' 'ConditionExpression="attribute_exists(PK)"' "delivered_twice"
run no_lease_takeover store.py  'ConditionExpression="attribute_exists(PK) AND (#s=:pend OR (#s=:run AND lease_until < :now))"' 'ConditionExpression="attribute_exists(PK) AND #s=:pend"' "killed_mid_judge"
# the lease-token check exists twice (Python pre-check + DynamoDB condition): removing ONE is survivable by design, remove BOTH:
run complete_no_token store.py  'or meta.get("lease_token") != token' '' "lost_its_lease" '"ConditionExpression": "#s=:run AND lease_token=:tok"' '"ConditionExpression": "#s=:run"'
run ack_before_done   worker.py '        self.stats["claimed"] += 1' '        self.stats["claimed"] += 1
        self.queue.delete(msg)' "killed_mid_judge"
run no_optimistic_lock store.py 'cond = "attribute_not_exists(PK)" if cur is None else "ver = :ev"' 'cond = "attribute_exists(PK) OR attribute_not_exists(PK)"' "many_verdicts"
run non_atomic        store.py  '                self.c.transact_write_items(TransactItems=items)
                return "applied"' '                [self.c.transact_write_items(TransactItems=[i]) for i in items]
                return "applied"' "rolls_back"
run no_ledger_keying  store.py  '.setdefault(meta["problem"], {})[sid] = {"ts"' '.setdefault(meta["problem"], {})[sid + str(time.time())] = {"ts"' "delivered_twice or redelivery"

# ---- sweeper mutants ----
TESTS=tests/test_sweeper.py
run sweeper_no_cas      sweeper.py 'elif self.store.mark_requeued(m, now):' 'elif True:' "two_sweepers"
run sweeper_no_backoff  sweeper.py '            if now < due_at:' '            if False:' "backoff"
run no_marker_on_create store.py   '            {"Put": {"TableName": self.t, "Item": _item(mk)}},' '' "acceptance"
run marker_kept_after_done store.py 'items = [done, {"Delete": {"TableName": self.t, "Key": _item(marker_key(meta["submitted_at"], sid))}}]' 'items = [done]' "late_original"
run marker_cas_ignored  store.py   'ConditionExpression="attribute_exists(PK) AND n = :n",' 'ConditionExpression="attribute_exists(PK)",' "two_sweepers or backoff"

# ---- hidden-test loader mutants ----
TESTS=tests/test_problems.py
run loader_no_hash_check problems.py '                if sha256_file(p) != want:' '                if False:' "tampered"
run loader_no_cache      problems.py '            if key in self._cache:
                return self._cache[key]' '            if False:
                return self._cache[key]' "memory_not_disk"
# the id check exists twice (regex + manifest membership); removing only the regex survives by design, so remove BOTH:
run loader_no_id_checks  problems.py 'if not ID_RE.match(problem_id or "") or problem_id not in manifest:' 'if False:' "unsafe_or_unknown"
run loader_no_size_cap   problems.py '            if ent["bytes"] > self.max_bytes:' '            if False:' "load_time"
run loader_bundle_id_unchecked problems.py '            if bundle_id_of(probs) != bundle_id:' '            if False:' "tampered"
run loader_any_bundle_string problems.py 'if not BUNDLE_RE.match(bundle_id or "") or bundle_id not in self.bundles():' 'if False:' "unknown_or_unsafe_bundle"

# ---- M4: pinning, request size, freeze, cache, views ----
TESTS=tests/test_contest.py
run pin_not_recorded    api.py     '        meta["bundle"] = bundle ' '        pass ' "retry_after_a_bundle_change"
run pin_ignored_by_worker worker.py 'meta.get("bundle"))' 'self.store.get_contest(meta["contest"])["bundle"])' "retry_after_a_bundle_change or sweeper_requeue_keeps"
run size_not_checked    worker.py  '            wire.check_request(event, self.max_request_bytes)' '            pass' "serialized_bytes or at_the_limit or too_large_submission"
run size_counts_characters wire.py 'return json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8")' 'return json.dumps(event, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8").decode("latin-1").replace("\\u0001", "x").encode()' "serialized_bytes"
run size_too_large_retried worker.py 'self.queue.delete(msg)
            return "too_large"' 'return "too_large"' "too_large_submission"
run freeze_off          leaderboard.py 'hide_after = public and not unfrozen' 'hide_after = False' "freeze"
run freeze_by_compute_clock leaderboard.py 'hide_after = public and not unfrozen' 'hide_after = public and not unfrozen and now >= freeze_start' "clock_skew"
run freeze_off_by_one   leaderboard.py 'if e["ts"] < freeze_start}' 'if e["ts"] <= freeze_start}' "to_the_second"
run freeze_never_lifts  leaderboard.py 'unfrozen = bool(contest.get("unfrozen_at"))' 'unfrozen = False' "unfreeze"
run cache_never_expires leaderboard.py 'if e is None or now - e[0] >= self.ttl_s:' 'if e is None:' "cache_serves_within_ttl"
run cache_not_single_flight leaderboard.py '        with self._lock:                                                          # held during refresh = single-flight' '        with threading.Semaphore(100):' "cache_serves_within_ttl"
run full_board_public   leaderboard.py '        if view == "full" and not admin:' '        if False:' "admin_only"
run view_passthrough    views.py   'if meta["verdict"] in VISIBLE_DETAIL_FOR and meta.get("detail"):' 'if meta.get("detail"):' "whitelist"
run view_shows_test_idx views.py   '    if include_internal:' '    if True:' "whitelist"

# ---- M5: HTTP handlers, sessions, caches ----
TESTS=tests/test_http.py
run role_admin_board_any_user  http_api.py 'self._require(h, "organizer")
            c = self._contest()
            freeze_start' 'self._require_any(h)
            c = self._contest()
            freeze_start' "anonymous_gets_401 or private_responses or contestant_403"
run role_unfreeze_any_user     http_api.py 'self._require(h, "organizer")
            d = self._json(h, body)' 'self._require_any(h)
            d = self._json(h, body)' "unfreeze_is_organizer_only"
run role_submit_any_user       http_api.py 's = self._require(h, "contestant")
            d = self._json(h, body)' 's = self._require_any(h)
            d = self._json(h, body)' "organizer_cannot_submit"
run owner_check_removed        http_api.py 'or (not organizer and meta["user"] != s["user"])' 'or False' "bobs_verdict_is_private"
run unfreeze_no_confirmation   http_api.py 'if d.get("confirm") != "unfreeze":' 'if False:' "unfreeze_is_organizer_only"
run unfreeze_while_running     http_api.py 'if self.clock() < c["end"]:' 'if False:' "unfreeze_is_organizer_only"
run no_default_private         http_api.py 'if "Cache-Control" not in hdrs:
                hdrs.update(PRIVATE)' 'pass' "private_responses"
run admin_board_public_cache   http_api.py 'return 200, {}, {"board": self.cache.get("full", admin=True)' 'return 200, {"Cache-Control": PUBLIC_CC}, {"board": self.cache.get("full", admin=True)' "private_responses"
run csrf_header_not_required   http_api.py 'if headers.get("x-verdict") != "1":' 'if False:' "custom_header"
run csrf_origin_not_checked    http_api.py 'if origin and origin.split("://", 1)[-1] != host:' 'if False:' "custom_header"
run source_limit_not_enforced  http_api.py 'if n > api.MAX_SOURCE_BYTES:                     # the PUBLISHED limit, enforced here as well as in the form' 'if False:' "source_limit"
run cookie_not_samesite        http_api.py 'HttpOnly; SameSite=Strict' 'HttpOnly; SameSite=None' "httponly_samesite"
run cookie_not_httponly        http_api.py 'HttpOnly; SameSite=Strict' 'SameSite=Strict' "httponly_samesite"
run dev_endpoints_always_on    http_api.py '            if not self.dev:
                raise err(404, "not_found", "Not found.")
            return self._dev' '            return self._dev' "dev_login_does_not_exist"
run session_never_expires      auth.py 'or d["exp"] <= now' 'or False' "forged_tampered_and_expired"
run session_signature_ignored  auth.py 'if not hmac.compare_digest(_b64(hmac.new(self._secret, body.encode(), hashlib.sha256).digest()), sig):' 'if False:' "forged_tampered_and_expired"
run security_headers_dropped   http_api.py 'return status, {**SECURITY, **hdrs}, payload' 'return status, {**hdrs}, payload' "security_headers"
run errors_leak_internals      http_api.py 'return 500, {**SECURITY, **PRIVATE, "Content-Type": "application/json"}, b' 'return 500, {**SECURITY, **PRIVATE, "Content-Type": "application/json"}, str(__import__("traceback").format_exc()).encode() or b' "unhandled_errors"
# ---- burst fairness: per-user outstanding limit ----
TESTS=tests/test_limiter.py
run precheck_removed        api.py '        if refusal(store.limiter_state(contest, user)):' '        if False:' "flood_of_refused"
run txn_condition_removed   store.py '"attribute_exists(slots) AND size(slots) < :max" + (' '"attribute_exists(slots)" + (' "exact_under_a_race"
run slot_flag_not_set       store.py '            m["slot"] = True' '            pass' "every_verdict_releases"
run slot_not_released_on_verdict store.py '                items.append(self._release_slot(meta))' '                pass' "every_verdict_releases"
run slot_not_released_on_fail store.py '] + ([self._release_slot(meta)] if meta.get("slot") else []))' '] + [])' "dead_letter"
run duplicate_treated_as_limit store.py '                if codes and codes[0] == "ConditionalCheckFailed":
                    return False                                     # duplicate id: a safe retry, not a limit problem' '                pass' "retrying_an_accepted"
run precheck_blocks_retry   api.py '            if sid in slots or sid == st["last_id"]:' '            if False:' "retrying_an_accepted"
run stale_slot_never_reclaimed store.py '                if not reclaimed and self._reclaim_stale(meta["contest"], meta["user"], int(meta["submitted_at"])):' '                if False:' "leaked_slot"
run precheck_counts_stale   api.py 'if meta["submitted_at"] - int(v) <= STALE_SLOT_S}' 'if True}' "leaked_slot"
run memo_blocks_retry       http_api.py 'if memo and memo[0] > self._clk() and cid not in memo[2]:' 'if memo and memo[0] > self._clk():' "never_blocks_a_retry"
run memo_never_expires      http_api.py 'if memo and memo[0] > self._clk() and cid not in memo[2]:' 'if memo and cid not in memo[2]:' "never_blocks_a_retry"
run no_refusal_memo         http_api.py '                if self.reject_ttl_s > 0:
                    self._reject[s["user"]]' '                if False:
                    self._reject[s["user"]]' "flood_of_refused"
run config_not_cached       http_api.py '        if self.config_ttl_s > 0:
            self._cache[key]' '        if False:
            self._cache[key]' "not_reread"
run interval_condition_removed store.py ' AND (attribute_not_exists(last_at) OR last_at <= :cut)" if min_interval_s else ""' '" if min_interval_s else ""' "exact_under_a_race or minimum_interval_refuses"
run interval_precheck_retry_unsafe api.py '            if sid in slots or sid == st["last_id"]:
                return None' '            if sid in slots:
                return None' "retry_of_an_accepted_submission_is_never_refused_by_the_interval"
run duplicate_id_not_rechecked api.py '                if submission_id is not None:                      # an explicit id may be a retry of something we already accepted earlier' '                if False:' "retry_of_an_accepted_submission_is_never_refused_by_the_interval"
run interval_memo_never_expires http_api.py 'self._reject[s["user"]] = (self._clk() + e.wait_s, 0, e.ids,' 'self._reject[s["user"]] = (self._clk() + 10**9, 0, e.ids,' "minimum_interval_refuses"
# ---- throughput throttling: the API's clean "busy" answer and safe retry ----
TESTS=tests/test_throttle_api.py
run throttle_is_a_500        http_api.py '            if _is_throttle(e):' '            if False:' "throttled_first_click"
run busy_without_retry_after http_api.py '"Retry-After": "2", "Content-Type": "application/json"}, json.dumps(' '"Content-Type": "application/json"}, json.dumps(' "throttled_first_click"
run busy_not_private         http_api.py 'return 503, {**SECURITY, **PRIVATE, "Retry-After"' 'return 503, {**SECURITY, "Retry-After"' "throttled_first_click"
run transaction_throttle_missed store.py 'return code == "TransactionCanceledException" and any(' 'return False and any(' "throttled_first_click"
run throttle_codes_not_recognised store.py 'if code in THROTTLE_CODES:' 'if False:' "throttled_first_click"
# ---- board cache under throttling ----
TESTS=tests/test_board_throttle.py
run board_hammers_when_throttled  leaderboard.py '                f = self._failed.get(view)
                if f and now < f[0]:' '                f = None
                if f and now < f[0]:' "tries_once_per_retry_window"
run board_never_serves_stale      leaderboard.py '        if e is not None and now - e[0] <= self.max_stale_s:' '        if False:' "serves_the_last_good_board"
run board_stale_forever           leaderboard.py '        if e is not None and now - e[0] <= self.max_stale_s:' '        if e is not None:' "not_served_forever"
run board_invalidate_keeps_stale  leaderboard.py '            self._entries.clear()                           # also forgets stale boards: after an unfreeze nobody may be served the frozen one' '            pass' "invalidate_forgets_stale"
run board_hides_real_bugs         leaderboard.py '                    if not is_throttle(err):
                        raise' '                    if False:
                        raise' "other_errors_are_never_hidden"
# ---- accounts, sessions, code access ----
TESTS=tests/test_accounts.py
run role_taken_from_request   http_api.py 'self.store.create_account(user, hash_password(pw), "contestant", self.clock())' 'self.store.create_account(user, hash_password(pw), d.get("role", "contestant"), self.clock())' "can_never_make_an_organizer"
run password_stored_plain     http_api.py 'self.store.create_account(user, hash_password(pw),' 'self.store.create_account(user, pw,' "argon2id_hashes"
run logout_does_not_revoke    http_api.py '            self.sessions.revoke(parse_cookies(h.get("cookie", "")).get(COOKIE))' '            pass' "logout_invalidates"
run session_expiry_ignored    auth.py 'if rec["role"] not in ROLES or int(rec["expires"]) <= now:' 'if rec["role"] not in ROLES:' "live_in_the_database"
run username_not_unique       store.py 'ConditionExpression="attribute_not_exists(PK)",
                            Item=_item({"PK": f"ACCT#{user}"' 'Item=_item({"PK": f"ACCT#{user}"' "simultaneous_signups"
run lockout_never_triggers    store.py 'if int(_unitem(r["Attributes"])["fails"]) >= max_fails:' 'if False:' "five_wrong_passwords"
run unknown_user_distinguishable http_api.py 'raise err(401, "bad_credentials", "Wrong username or password.")' 'raise err(401, "bad_credentials", "Wrong password." if acct else "No such user.")' "look_identical"
run source_owner_check_removed http_api.py 'or s["role"] != "contestant" or meta["user"] != s["user"]:   # OWNER ONLY' ':   # OWNER ONLY' "nobody_else_can_read"
run source_open_to_organizers http_api.py 'or s["role"] != "contestant" or meta["user"] != s["user"]:   # OWNER ONLY' 'or (s["role"] != "organizer" and meta["user"] != s["user"]):   # OWNER ONLY' "even_an_organizer"
run demo_routes_in_normal_mode devstack.py 'dev=dev and demo,' 'dev=dev,' "no_demo_identities_and_no_dev_routes"
run not_entered_check_removed http_api.py '            if self._cached(("participant", s["user"]), lambda: self.store.get_participant(self.cid, s["user"])) is None:
                raise err(403, "not_entered", "Enter the contest first, then submit.")' '            pass' "must_enter_before_submitting"
run signup_ignores_csrf       http_api.py '        if m == "POST":
            self._csrf(h)' '        if m == "POST" and p not in ("/api/register",):
            self._csrf(h)' "csrf_header"
run session_cookie_not_httponly http_api.py 'c = f"{COOKIE}={token}; HttpOnly; SameSite=Strict' 'c = f"{COOKIE}={token}; SameSite=Strict' "cookie_flags"
# ---- AWS entry points: invite gate, dispatcher reporting, Lambda backend, sweeper ----
TESTS=tests/test_lambda_entry.py
run invite_gate_skipped       http_api.py '            self._check_invite(d.get("invite"))' '            pass' "invite_gate"
run invite_always_accepts     http_api.py 'ok = isinstance(code, str) and 0 < len(code) <= 200 and hmac.compare_digest(hashlib.sha256(code.strip().encode()).hexdigest(), self.invite_sha256)' 'ok = True' "invite_gate"
run invite_guessing_unlimited http_api.py 'if len(self._invite_fails) >= 10:' 'if False:' "invite_gate"
run failure_reported_as_success lambda_entry.py 'if outcome in ("busy", "missing", "infra_error"):' 'if False:' "infrastructure_failure"
run exception_swallowed       lambda_entry.py '                log.warning("record failed: %s: %s", type(e).__name__, e)
                failures.append({"itemIdentifier": mid})' '                log.warning("record failed: %s: %s", type(e).__name__, e)' "garbled"
run dead_letter_not_recognised lambda_entry.py '.endswith("-dlq")' '.endswith("-never")' "dead_letter"
run sweep_every_request       lambda_entry.py '            if t < self._next:
                return None' '            if False:
                return None' "sweeper"
run function_error_ignored    backends.py 'if r.get("FunctionError"):' 'if False:' "infrastructure_failure"
run tainted_result_accepted   backends.py 'if not isinstance(verdict, dict) or verdict.get("tainted") or "verdict" not in verdict:' 'if not isinstance(verdict, dict):' "maps_every_infrastructure"
exit $fail
