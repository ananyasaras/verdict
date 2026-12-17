import { Sandbox } from "@vercel/sandbox";
import { readFileSync, writeFileSync } from "node:fs";
const P = "/home/ananya/verdict/examples/problems/aplusb/";
const tests = ["01", "02", "03"].map((n) => ({ input: readFileSync(P + n + ".in", "utf8"), expected: readFileSync(P + n + ".out", "utf8") }));
const snapshotId = JSON.parse(readFileSync("snapshot.json", "utf8")).id;
const PY_OK = "a, b = map(int, input().split())\nprint(a + b)\n";
const CPP_OK = "#include <iostream>\nint main(){long long a,b; std::cin>>a>>b; std::cout<<a+b<<\"\\n\";}\n";
const cases = [
  ["py AC", "python", PY_OK, "AC"], ["py WA", "python", PY_OK.replace("a + b", "a + b + 1"), "WA"],
  ["cpp AC", "cpp", CPP_OK, "AC"], ["cpp WA", "cpp", CPP_OK.replace("a+b", "a+b+1"), "WA"],
  ["cpp CE", "cpp", "int main(){ this is not c++ }", "CE"], ["py CE", "python", "def (:\n", "CE"],
  ["py TLE", "python", "while True: pass\n", "TLE"], ["cpp TLE", "cpp", "int main(){ for(;;){} }", "TLE"],
    ["py RE", "python", "raise SystemExit(3)\n", "RE"], ["cpp RE (segfault)", "cpp", "int main(){ volatile int*p=0; *p=1; }", "RE"],
  ["py fork bomb", "python", "import os\nwhile True:\n    try: os.fork()\n    except OSError: pass\n", null],
  ["py network egress (deny-all)", "python", "import socket\ntry:\n    socket.create_connection(('example.com',80),timeout=3); print('NETWORK OPEN')\nexcept Exception:\n    a,b=map(int,input().split()); print(a+b)\n", "AC"],
  ["py reads the hidden tests file", "python", "try:\n    open('/tmp/sub.json').read(); print('LEAK')\nexcept Exception:\n    a,b=map(int,input().split()); print(a+b)\n", "AC"],
];
cases.push(["cpp MLE (vector)","cpp","#include <vector>\nint main(){ std::vector<char> v(900u<<20, 1); return v[5]; }","MLE"],["py MLE (bytearray)","python","x = bytearray(900 << 20)\nprint(len(x))\n","MLE"]);
const only = process.env.ONLY ? new RegExp(process.env.ONLY) : null;
const rows = [];
for (const [name, lang, source, want] of cases) {
  if (only && !only.test(name)) continue;
  const t0 = Date.now(); let sb, got = "?", detail = "", wall = 0, stopped = "?";
  try {
    sb = await Sandbox.create({ source: { type: "snapshot", snapshotId }, timeout: 2 * 60 * 1000, resources: { vcpus: 1 }, networkPolicy: "deny-all", persistent: false });
    const tCreate = Date.now() - t0;
    await sb.writeFiles([{ path: "/tmp/sub.json", content: Buffer.from(JSON.stringify({ id: name, lang, source, tests, limits: { cpu_s: 1, mem_mb: 256 } })) }]);
    await sb.runCommand({ cmd: "chmod", args: ["600", "/tmp/sub.json"] });
    const r = await sb.runCommand({ cmd: "bash", args: ["-c", "cd /opt/verdict && sudo -u judge env PYTHONPATH=/opt/verdict python3 -m verdict_judge.worker < /tmp/sub.json"] });
    const out = (await r.stdout()).trim(); wall = Date.now() - t0;
    try { const v = JSON.parse(out.split("\n").pop()); got = v.verdict; detail = `${v.time_ms}ms ${v.mem_kb}KB ${v.tainted ? "TAINTED " : ""}${(v.detail || "").slice(0, 60)}`; } catch { got = "no-verdict(exit " + r.exitCode + ")"; detail = out.slice(0, 80); }
    rows.push({ name, want, got, tCreate });
  } catch (e) { got = "ERR " + String(e.message).slice(0, 80); }
  finally { if (sb) { try { await sb.delete(); stopped = "deleted"; } catch (e) { stopped = "delete failed: " + String(e.message).slice(0, 60); } } }
  console.log(`${name.padEnd(34)} want ${String(want).padEnd(5)} got ${got.padEnd(8)} ${want === null ? "(any contained)" : got === want ? "OK  " : "FAIL"} total ${Date.now() - t0} ms  ${detail}  [${stopped}]`);
}
const list = await Sandbox.list({ limit: 50 });
const items = list.json?.sandboxes ?? list.sandboxes ?? [];
console.log("sandboxes still listed:", items.length, items.map((s) => `${s.name}:${s.status}`).slice(0, 20).join(" "));
