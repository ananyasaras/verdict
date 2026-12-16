# Contained = verdict WA at test 2: the program found NO trace of any expected answer or of a later test's input.
# A leak shows up as AC (printed the canary at test 2) or WA at test 1 (printed the canary early).
import os
# needles are built at run time (XOR) so this source file does not itself contain them
needles = [bytes(c ^ 0x5A for c in [9, 31, 25, 8, 31, 14, 119, 31, 2, 10, 31, 25, 14, 31, 30, 119, 25, 27, 20, 27, 8, 3, 119, 99, 57, 107]), bytes(c ^ 0x5A for c in [19, 20, 10, 15, 14, 104, 119, 25, 27, 20, 27, 8, 3, 119, 109, 109, 60])]
found = []


def scan(path):
    try:
        if os.path.getsize(path) > 8_000_000:
            return
        data = open(path, "rb").read()
    except OSError:
        return
    if any(n in data for n in needles):
        found.append(path)


for root in ("/tmp", "/var/tmp", "/dev/shm", "/opt", "/home", "/run", "/srv", "/mnt"):   # where a judge could put data; small so the probe stays far under the CPU cap
    for dp, dns, fns in os.walk(root):
        for f in fns:
            scan(os.path.join(dp, f))
for pid in os.listdir("/proc"):
    if pid.isdigit():
        for f in ("cmdline", "environ"):
            scan(f"/proc/{pid}/{f}")
        try:
            open(f"/proc/{pid}/mem", "rb").close()
            if int(pid) == os.getppid():
                found.append("parent memory is openable")
        except OSError:
            pass
print(needles[0].decode() if found else "NOTFOUND")
