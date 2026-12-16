import pytest
from verdict_judge.compare import compare

EXACT = None
TOL = (1e-6, 1e-6)


@pytest.mark.parametrize("exp,act", [
    (b"1 2 3\n", b"1 2 3"),                 # missing final newline
    (b"1 2 3\n", b"1 2 3\n\n\n"),           # extra blank lines
    (b"1 2 3\n", b"1 2 3   \n"),            # trailing spaces
    (b"1 2 3\n", b"1 2 3\r\n"),             # CRLF
    (b"1\n2\n3\n", b"1 2 3\n"),             # different line breaking
    (b"1\n2\n3\n", b"  1\t2\r\n3\r\n"),     # tabs, leading space
    (b"", b"\n  \r\n"),                     # both empty
    (b"hello world\n", b"hello\r\nworld"),
])
def test_equal_exact(exp, act):
    assert compare(exp, act, EXACT)


@pytest.mark.parametrize("exp,act", [
    (b"1 2 3", b"1 2"),                     # missing token
    (b"1 2", b"1 2 3"),                     # extra token
    (b"1 2 3", b"1 2 4"),
    (b"Yes", b"yes"),                       # case-sensitive
    (b"1", b"1.0"),                         # exact mode is textual
    (b"0", b"-0"),                          # documented: exact mode treats -0 as different text
    (b"0.0", b"-0.0"),
    (b"12", b"1 2"),                        # tokens, not characters
    (b"1 2", b"12"),
    (b"1\x0b2", b"1\xa02"),                 # NBSP is NOT whitespace; \x0b is
    (b"abc", b""),
    (b"", b"abc"),
])
def test_differ_exact(exp, act):
    assert not compare(exp, act, EXACT)


@pytest.mark.parametrize("exp,act", [
    (b"0.0", b"-0.0"),                      # signed zero equal in float mode
    (b"-0.0", b"0"),
    (b"1", b"1.0"),
    (b"3.14159265", b"3.1415926"),          # within 1e-6 rel
    (b"1000000", b"1000000.5"),             # relative tolerance on large values
    (b"0", b"0.0000005"),                   # absolute tolerance near zero
    (b"1e3", b"1000"),
    (b"1.5 abc 2", b"1.5000001 abc 2"),     # mixed numeric and text tokens
    (b".5", b"0.5"),
    (b"+1", b"1"),
])
def test_equal_float(exp, act):
    assert compare(exp, act, TOL)


@pytest.mark.parametrize("exp,act", [
    (b"1.0", b"1.001"),
    (b"0", b"0.001"),
    (b"abc", b"abd"),
    (b"nan", b"nan1"),
    (b"1.5 2", b"1.5"),
    (b"1", b"abc"),                         # numeric vs text
    (b"1e999", b"-1e999"),                  # +inf vs -inf must not match (and must not crash)
    (b"1_0", b"10"),                        # python float() accepts underscores; we must not
    (b"0x10", b"16"),
    (b"1e-400", b"1"),
])
def test_differ_float(exp, act):
    assert not compare(exp, act, TOL)


def test_inf_overflow_does_not_crash():
    assert compare(b"1e999", b"1e999", TOL)          # identical text
    assert not compare(b"1e999", b"1e998", TOL)   # both overflow to inf: only byte-equal text matches


def test_nan_token_only_matches_itself():
    assert compare(b"nan", b"nan", TOL)              # byte-equal text
    assert not compare(b"nan", b"1", TOL)


def test_huge_input_linear():
    big = b" ".join(str(i).encode() for i in range(200000))
    assert compare(big, big + b"\r\n", EXACT)
