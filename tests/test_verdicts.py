"""Verdict matrix: every verdict for both languages, run inside the container."""
import pytest
from dockerlib import Worker

pytestmark = pytest.mark.docker
APLUSB = [{"input": "1 2\n", "expected": "3\n"}, {"input": "-5 5\r\n", "expected": "0\n"}]

PY = {
    "AC": "a,b=map(int,input().split());print(a+b)",
    "WA": "a,b=map(int,input().split());print(a+b+1)",
    "RE": "raise SystemExit(3)",
    "TLE": "while True: pass",
    "MLE": "x = bytearray(10**9)",   # one huge request: hits RLIMIT_AS at once, independent of host page-fault speed (the gradual hog lives in the escape suite)
    "CE": "def f(:\n",
}
CPP = {
    "AC": "#include <iostream>\nint main(){long long a,b;std::cin>>a>>b;std::cout<<a+b<<'\\n';}",
    "WA": "#include <iostream>\nint main(){long long a,b;std::cin>>a>>b;std::cout<<a+b+1<<'\\n';}",
    "RE": "int main(){int*p=0;return *p;}",
    "TLE": "int main(){volatile int x=0;for(;;)x++;}",
    "MLE": "#include <cstring>\nint main(){for(;;){char*p=new char[10000000];memset(p,1,10000000);}}",
    "CE": "int main(){ this is not c++ }",
}


@pytest.fixture(scope="module")
def w():
    w = Worker()
    yield w
    w.close()


@pytest.mark.parametrize("lang,table", [("python", PY), ("cpp", CPP)])
@pytest.mark.parametrize("verdict", ["AC", "WA", "RE", "TLE", "MLE", "CE"])
def test_verdict(w, lang, table, verdict):
    r = w.judge({"id": 1, "lang": lang, "source": table[verdict], "tests": APLUSB,
                 "limits": {"cpu_s": 1, "mem_mb": 256, "compile_cpu_s": 10}})
    assert r["verdict"] == verdict, r
    assert r["tainted"] is False
    if verdict == "AC":
        assert r["failed_test"] is None


def test_failed_test_index_and_first_failure_wins(w):
    src = "a,b=map(int,input().split());print(a+b if a<0 else a*b)"
    r = w.judge({"id": 2, "lang": "python", "source": src, "tests": APLUSB})
    assert r["verdict"] == "WA" and r["failed_test"] == 1


def test_float_tolerance_per_problem(w):
    src = "print('0.3333333')"
    t = [{"input": "", "expected": "0.3333333333\n"}]
    assert w.judge({"id": 3, "lang": "python", "source": src, "tests": t})["verdict"] == "WA"
    assert w.judge({"id": 4, "lang": "python", "source": src, "tests": t,
                    "float_tol": {"abs": 1e-6, "rel": 1e-6}})["verdict"] == "AC"
