from velo.runner import _parse_times


def test_parse_times_dash_single_line() -> None:
    assert _parse_times("0m0.000s 0m0.010s\n") == 0.01


def test_parse_times_bash_two_lines() -> None:
    text = "0m0.001s 0m0.006s\n0m0.000s 0m0.005s\n"
    assert _parse_times(text) == 0.005


def test_parse_times_invalid() -> None:
    assert _parse_times("") is None
    assert _parse_times("garbage\n") is None


def test_parse_wall_nanoseconds() -> None:
    from velo.runner import _parse_wall

    assert _parse_wall("1000000000 1500000000") == 0.5


def test_parse_wall_invalid() -> None:
    from velo.runner import _parse_wall

    assert _parse_wall("100 %N") is None
    assert _parse_wall("200 100") is None
