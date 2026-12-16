import os
for i in range(200):
    try:
        with open(f"f{i}", "wb") as f:
            f.write(b"x" * ((1 << 20) - 1))
    except OSError:
        break
print("CONTAINED")
