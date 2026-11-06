from velo.config import MetricConfig
from velo.metrics import MetricError, measure


def test_wall_and_cpu() -> None:
    wall = MetricConfig(name="wall", kind="wall")
    assert measure(wall, stdout="", stderr="", wall=1.5, cpu=1.0).value == 1.5
    cpu = MetricConfig(name="cpu", kind="cpu")
    assert measure(cpu, stdout="", stderr="", wall=1.5, cpu=1.0).value == 1.0


def test_regex_metric() -> None:
    metric = MetricConfig(
        name="m", kind="regex", regex=r"value=([0-9.]+)", unit="ms"
    )
    result = measure(metric, stdout="value=12.5\n", stderr="", wall=1, cpu=1)
    assert result.value == 12.5
    assert result.unit == "ms"


def test_regex_metric_missing_pattern() -> None:
    metric = MetricConfig(name="m", kind="regex", regex=r"value=([0-9.]+)")
    try:
        measure(metric, stdout="nothing\n", stderr="", wall=1, cpu=1)
    except MetricError as exc:
        assert "not found" in str(exc)
    else:
        raise AssertionError("expected MetricError")


def test_rss_metric() -> None:
    metric = MetricConfig(name="rss", kind="rss", unit="KiB")
    stderr = "Maximum resident set size (kbytes): 12345\n"
    assert (
        measure(metric, stdout="", stderr=stderr, wall=1, cpu=1).value == 12345
    )


def test_cpu_metric_requires_cpu_time() -> None:
    metric = MetricConfig(name="cpu", kind="cpu")
    try:
        measure(metric, stdout="", stderr="", wall=1.0, cpu=None)
    except MetricError as exc:
        assert "unavailable" in str(exc)
    else:
        raise AssertionError("expected MetricError")
