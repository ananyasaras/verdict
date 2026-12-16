"""Run the judge worker in the locked-down local container (stand-in for the Lambda sandbox)."""
import json
import subprocess

import os
IMAGE = os.environ.get("VERDICT_IMAGE", "verdict-judge:dev")
CANARY = "CANARY-secret-do-not-leak"

BASE_FLAGS = [
    "--rm", "-i", "--init",  # --init: handler is NOT pid 1 (pid 1 ignores signals from inside), like on Lambda
     "--network", "none", "--read-only", "--user", "10001:10001",
    "--tmpfs", "/tmp:rw,exec,size=64m,mode=1777",
    "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
    # safety net for the dev machine ONLY: the rlimits are what we are testing, these just stop a bug freezing WSL
    "--pids-limit", "1024", "--memory", "1g", "--memory-swap", "1g",
    "-e", f"AWS_SECRET_ACCESS_KEY={CANARY}", "-e", f"AWS_SESSION_TOKEN={CANARY}",
]


class Worker:
    def __init__(self, env=None):
        flags = list(BASE_FLAGS)
        for k, v in (env or {}).items():
            flags += ["-e", f"{k}={v}"]
        self.p = subprocess.Popen(["docker", "run", *flags, IMAGE], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def judge(self, sub: dict, timeout=60):
        """Returns the verdict dict, or None if the worker died without answering."""
        try:
            self.p.stdin.write(json.dumps(sub) + "\n")
            self.p.stdin.flush()
        except BrokenPipeError:
            return None
        import threading
        box = []
        t = threading.Thread(target=lambda: box.append(self.p.stdout.readline()))
        t.start(); t.join(timeout)
        if t.is_alive():
            self.p.kill()
            raise TimeoutError("worker did not answer")
        return json.loads(box[0]) if box and box[0] else None

    def close(self):
        try:
            self.p.stdin.close()
        except Exception:
            pass
        try:
            return self.p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.p.kill(); return self.p.wait()
