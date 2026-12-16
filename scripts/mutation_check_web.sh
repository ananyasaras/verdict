#!/usr/bin/env bash
# Browser-level mutants: copy the repo pieces the dev stack needs, break ONE frontend defence, expect the browser acceptance test to fail.
set -uo pipefail
cd "$(dirname "$0")/.."
M=$(mktemp -d); trap 'rm -rf "$M"' EXIT
fail=0
run() { # name file old new [test file, default the acceptance test]
  [ -n "${ONLY:-}" ] && ! [[ "$1" =~ $ONLY ]] && return 0
  d="$M/$1"; mkdir -p "$d"; cp -r services web examples scripts judge "$d/"
  python3 - "$d/$2" "$3" "$4" <<'PY'
import sys
p, old, new = sys.argv[1:4]; s = open(p).read(); assert old in s, "mutation target not found: " + old
open(p, "w").write(s.replace(old, new, 1))
PY
  [ $? -eq 0 ] || { echo "ERROR (mutation NOT applied, result invalid): $1"; fail=1; return 0; }
  if timeout 300 .venv/bin/pytest ${5:-tests/test_browser.py} -q -x -o pythonpath="judge $d/services tests" >/dev/null 2>&1; then echo "SURVIVED (bad): $1"; fail=1; else echo "killed (good): $1"; fi
}
run xss_innerhtml        web/app.js 'document.createTextNode(String(kid))' '(() => { const t = document.createElement("template"); t.innerHTML = String(kid); return t.content; })()'
run form_limit_ignored   web/app.js 'btn.disabled = over || n === 0;' 'btn.disabled = n === 0;'
run unfreeze_no_ack      web/app.js 'class: "danger", disabled: true' 'class: "danger", disabled: false'
run board_ignores_banner web/app.js 'r.data.frozen ? h("div"' 'false ? h("div"'
run server_error_wiped   web/app.js 'srv.replaceChildren(h("div", { class: "msg error", "data-testid": "form-error" }' 'note.replaceChildren(h("div", { class: "msg error", "data-testid": "form-error" }' tests/test_browser_limit.py
run lost_response_unhandled web/app.js 'return { ok: false, status: 0, data: { error: "no_answer", message: NO_ANSWER } };' 'throw _;' tests/test_browser_limit.py
run new_id_on_every_retry   web/app.js 'if (!state.pending || state.pending.lang !== snap.lang || state.pending.source !== snap.source)' 'if (true)' tests/test_browser_limit.py
run editor_cleared_on_success web/app.js '    state.lastSubmission = null; state.pending = null;
    update(); paint();' '    state.lastSubmission = null; state.pending = null; src.value = "";
    update(); paint();' tests/test_browser_accounts.py
run edited_retry_reuses_old_id web/app.js 'if (!state.pending || state.pending.lang !== snap.lang || state.pending.source !== snap.source)' 'if (!state.pending)' tests/test_browser_limit.py
run snapshot_is_editable    web/app.js 'h("textarea", { readonly: true, "data-testid": "snapshot"' 'h("textarea", { "data-testid": "snapshot"' tests/test_browser_accounts.py
run changed_note_never_shown web/app.js 'const differs = a && (src.value !== a.source || lang.value !== a.lang);' 'const differs = false;' tests/test_browser_accounts.py
run my_row_not_marked       web/app.js 'class: r.user === mine ? "me" : ""' 'class: ""' tests/test_browser_design.py
run tap_does_not_open_tip   web/app.js 'b.classList.toggle("open", open); placeTip(b); },' 'placeTip(b); },' tests/test_browser_design.py
run refresh_drops_open_tip  web/app.js 'if (b) { b.classList.add("open"); placeTip(b); } }' 'if (false) { }' tests/test_browser_design.py
run cooldown_never_started  web/app.js 'if (state.contest.min_interval_s) startCooldown(state.contest.min_interval_s);' '' tests/test_browser_design.py
run mobile_tab_loses_draft  web/app.js 'ws.dataset.view = v;' 'ws.dataset.view = v; src.value = "";' tests/test_browser_design.py
exit $fail
