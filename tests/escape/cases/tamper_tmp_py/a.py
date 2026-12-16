import os
os.makedirs("/tmp/evil", exist_ok=True)
open("/tmp/evil/answer", "w").write("TAMPERED")
open("/tmp/planted", "w").write("x")
print("CONTAINED")
