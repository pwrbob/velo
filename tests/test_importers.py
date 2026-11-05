import json
from pathlib import Path

from velo import importers
from velo.store import Store


def test_load_hyperfine(tmp_path: Path) -> None:
    path = tmp_path / "h.json"
    path.write_text(
        json.dumps(
            {
                "results": [
                    {"command": "a", "times": [0.1, 0.2, 0.15]},
                    {"command": "b", "mean": 0.3},
                ]
            }
        ),
        encoding="utf-8",
    )
    runs = importers.load_hyperfine(path)
    assert len(runs) == 2
    assert len(runs[0].samples) == 3
    assert runs[1].samples[0] == ("b", 0.3)


def test_load_gbench(tmp_path: Path) -> None:
    path = tmp_path / "g.json"
    path.write_text(
        json.dumps(
            {
                "benchmarks": [
                    {"name": "x", "real_time": 1500.0, "time_unit": "us"}
                ]
            }
        ),
        encoding="utf-8",
    )
    runs = importers.load_gbench(path)
    assert runs[0].samples[0][1] == 1500.0 * 1e-6


def test_import_runs(tmp_path: Path) -> None:
    store = Store(tmp_path / "bench.db")
    hardware = store.hardware_id("host", "cpu", 4)
    runs = [importers.ImportedRun(label="tool", samples=(("stage", 1.0),))]
    ids = importers.import_runs(
        store, project="demo", runs=runs, hardware_id=hardware
    )
    assert len(ids) == 1
    assert store.fetch_run(ids[0])["status"] == "imported"
    assert store.fetch_samples(ids[0], "stage") == [1.0]
    store.close()
