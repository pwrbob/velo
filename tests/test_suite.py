import pytest

from velo.suite import SuiteError, parse_suite
from velo.tokens import TokenError, expand

METRICS = {"wall": object(), "cpu": object(), "fast": object()}


def test_parses_rows_and_tags() -> None:
    rows = parse_suite(
        "a = bin --x 1 | phase=compute regime=large metric=fast mde=0.02\n"
        "b = bin --y | guard\n",
        metrics=METRICS,
    )
    assert rows[0].name == "a"
    assert rows[0].binary == "bin"
    assert rows[0].args == ("--x", "1")
    assert rows[0].phase == "compute"
    assert rows[0].regime == "large"
    assert rows[0].metric == "fast"
    assert rows[0].mde == 0.02
    assert rows[1].guard is True


def test_unknown_metric_is_rejected() -> None:
    with pytest.raises(SuiteError, match="unknown metric"):
        parse_suite("a = bin | metric=nope\n", metrics=METRICS)


def test_duplicate_row_is_rejected() -> None:
    with pytest.raises(SuiteError, match="duplicate"):
        parse_suite("a = bin\na = bin\n", metrics=METRICS)


def test_bad_mde_is_rejected() -> None:
    with pytest.raises(SuiteError, match="mde"):
        parse_suite("a = bin | mde=1.5\n", metrics=METRICS)


def test_empty_suite_is_rejected() -> None:
    with pytest.raises(SuiteError, match="no benchmark rows"):
        parse_suite("# nothing\n", metrics=METRICS)


def test_tokens_expand() -> None:
    text = (
        "--t @THREADS@ --src @SRC@ --build @BUILD@ --scratch @SCRATCH@"
        " @INPUT:a@ @FIXTURE:f@ @ENV:X@ @CUSTOM@"
    )
    out = expand(
        text,
        threads=8,
        src="/s",
        build="/b",
        scratch="/sc",
        inputs={"a": "/i"},
        fixtures={"f": "/f"},
        env={"X": "1"},
        extra={"CUSTOM": "ok"},
    )
    assert out == "--t 8 --src /s --build /b --scratch /sc /i /f 1 ok"


def test_scratch_token_is_the_container_mount_in_a_container() -> None:
    """A row that drops a temporary file needs a path correct in both modes.

    @ENV:TMPDIR@ expands to a host path, which does not exist inside the
    container; @SCRATCH@ is the workspace scratch directory on the host
    and its mount point in a container.
    """
    assert expand("@SCRATCH@", scratch="/scratch") == "/scratch"
    with pytest.raises(TokenError, match="SCRATCH"):
        expand("@SCRATCH@")


def test_missing_token_raises() -> None:
    with pytest.raises(TokenError, match="THREADS"):
        expand("@THREADS@")


def test_ok_exit_codes() -> None:
    rows = parse_suite("a = bin | ok_exit=0,10\n", metrics=METRICS)
    assert rows[0].ok_exit == (0, 10)


def test_bad_ok_exit_is_rejected() -> None:
    try:
        parse_suite("a = bin | ok_exit=x\n", metrics=METRICS)
    except SuiteError as exc:
        assert "ok_exit" in str(exc)
    else:
        raise AssertionError("expected SuiteError")
