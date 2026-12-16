"""Escape suite: every attack in tests/escape/cases must be CONTAINED.

Each case runs in its own locked-down container (no network, read-only rootfs, non-root, cap-drop ALL).
Steps run one after another in the SAME worker, like warm Lambda reuse, so the 'probe' step proves a
previous attack left nothing behind that could change the next submission.
"""
import json
import pathlib

import pytest
from dockerlib import Worker

pytestmark = pytest.mark.docker
CASES = pathlib.Path(__file__).parent / "escape" / "cases"
NAMES = sorted(p.name for p in CASES.iterdir() if p.is_dir() and not p.name.startswith("_"))
LIMITS = {"cpu_s": 1, "mem_mb": 256, "compile_cpu_s": 3, "output_bytes": 1 << 20}


@pytest.mark.parametrize("name", NAMES)
def test_contained(name):
    d = CASES / name
    meta = json.loads((d / "meta.json").read_text())
    w = Worker(env={"VERDICT_EXIT_ON_TAINT": "0"} if meta["keep_alive"] else None)
    try:
        for i, st in enumerate(meta["steps"]):
            src = (d / st["file"]).read_text()
            r = w.judge({"id": f"{name}-{i}", "lang": st["lang"], "source": src, "limits": LIMITS,
                         "tests": st.get("tests", [{"input": "", "expected": "CONTAINED\n"}])}, timeout=90)
            if meta["worker_dies"]:
                assert r is None, f"worker answered after being killed: {r}"
                break
            assert r is not None, "worker died unexpectedly"
            assert r["verdict"] in st["expect"], f"step {i} {st['file']}: {r}"
            assert r["tainted"] is st["tainted"], f"step {i}: {r}"
            if "failed_test" in st:
                assert r["failed_test"] == st["failed_test"], f"step {i}: {r}"
            if "max_mem_kb" in st:   # proves the limit is enforced AT the cap, not merely noticed later
                assert r["mem_kb"] <= st["max_mem_kb"], f"memory not capped: {r}"
    finally:
        code = w.close()
    if meta["worker_dies"]:
        assert code != 0
    elif meta["worker_exits"]:
        assert code == 86, f"tainted worker must exit(86) so the environment is discarded, got {code}"
    else:
        assert code == 0, f"worker exit code {code}"
