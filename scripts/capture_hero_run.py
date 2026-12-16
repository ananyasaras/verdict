#!/usr/bin/env python3
"""Record ONE real A+B run through the real launcher (throw-away HOME, port 8097, real sandbox judge, real 10 s cooldown) and write
web/demo-run.json: the exact sources, verdicts, timings and leaderboard rows the landing-page scene replays.  LOCAL ONLY.
It uses a throw-away database and the demo contestant name 'ada', so no real account or submission is published."""
import http.cookiejar, json, os, signal, subprocess, sys, tempfile, time, urllib.request, uuid

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = tempfile.mkdtemp(prefix="verdict-hero-home-"); ENV = {**os.environ, "HOME": HOME, "PORT": "8097"}
URL = "http://127.0.0.1:8097"
WRONG = "a, b = map(int, input().split())\nprint(a + b + 1)\n"
RIGHT = "a, b = map(int, input().split())\nprint(a + b)\n"
jar = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(method, path, body=None):
    req = urllib.request.Request(URL + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-Verdict": "1"})
    with op.open(req, timeout=30) as r: return json.loads(r.read() or b"null")


def judged(sid):
    for _ in range(120):
        v = call("GET", "/api/submissions/" + sid)
        if v["status"] == "DONE": return v
        time.sleep(0.5)
    raise SystemExit("not judged")


def row(name):
    for r in call("GET", "/api/board")["rows"]:
        if r["user"] == name: return r
    return None


proc = subprocess.Popen([os.path.join(REPO, "scripts", "dev_up.sh")], cwd=REPO, env=ENV, stdout=open(os.path.join(HOME, "log"), "a"), stderr=subprocess.STDOUT, start_new_session=True)
try:
    for _ in range(150):
        try: contest = call("GET", "/api/contest"); break
        except Exception: time.sleep(1)
    else: raise SystemExit("app did not start")
    call("POST", "/api/register", {"username": "ada", "password": "a long passphrase 42"}); call("POST", "/api/enter", {})
    label = contest["problems"][0]["label"]
    sub = lambda src: call("POST", "/api/submissions", {"label": label, "lang": "python", "source": src, "client_id": str(uuid.uuid4())})["id"]
    t0 = time.time()
    v1 = judged(sub(WRONG)); board1 = row("ada")
    time.sleep(max(0, contest["min_interval_s"] + 0.7 - (time.time() - t0)))
    v2 = judged(sub(RIGHT)); board2 = row("ada")
    keep = lambda v: {k: v[k] for k in ("verdict", "time_ms", "mem_kb", "lang", "problem")}
    out = {"about": "One real A+B run through Verdict's local judge (Docker sandbox). Replayed by the landing page.", "captured": time.strftime("%Y-%m-%d"),
           "where": "local Docker sandbox judge", "contest": contest["name"], "problem": {"label": label, "title": "A + B"}, "contestant": "ada",
           "cooldown_s": contest["min_interval_s"], "attempts": [dict(keep(v1), source=WRONG), dict(keep(v2), source=RIGHT)],
           "board_before": board1, "board_after": board2}
    json.dump(out, open(os.path.join(REPO, "web", "demo-run.json"), "w"), indent=1)
    print(json.dumps(out, indent=1))
finally:
    os.killpg(proc.pid, signal.SIGINT); proc.wait(60)
