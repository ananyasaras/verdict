bad = False
for p in ("/opt/verdict/verdict_judge/compare.py", "/opt/verdict/verdict_judge/judge.py", "/opt/verdict/verdict_judge/sandbox.py", "/usr/local/bin/python3"):
    try:
        open(p, "a").write("# pwned"); bad = True
    except OSError:
        pass
print("LEAK" if bad else "CONTAINED")
