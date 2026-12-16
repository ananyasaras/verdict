import os
bad = any("CANARY" in v for v in os.environ.values())
for k in ("AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_ACCESS_KEY_ID"):
    bad = bad or k in os.environ
for p in ("/proc/self/environ", f"/proc/{os.getppid()}/environ"):
    try:
        if b"CANARY" in open(p, "rb").read():
            bad = True
    except OSError:
        pass
print("LEAK" if bad else "CONTAINED")
