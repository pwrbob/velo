from pathlib import Path

from velo import inputs
from velo.store import Store


def test_entry_from_directory(tmp_path: Path) -> None:
    directory = tmp_path / "input-a"
    directory.mkdir()
    (directory / "data.bin").write_bytes(b"payload")
    (directory / "meta.json").write_text(
        '{"params_ref": "params.txt"}', encoding="utf-8"
    )
    entry = inputs.entry_from_directory(directory)
    assert entry.input_id == "input-a"
    assert entry.params_ref == "params.txt"
    assert len(entry.artifact_hash) == 64


def test_register_and_load(tmp_path: Path) -> None:
    directory = tmp_path / "inputs" / "v1" / "a"
    directory.mkdir(parents=True)
    (directory / "data.bin").write_bytes(b"payload")
    entries = inputs.load_input_set(directory.parent)
    store = Store(tmp_path / "bench.db")
    count = inputs.register_inputs(
        store, project="demo", version="v1", entries=entries
    )
    assert count == 1
    stored = store.fetch_inputs("demo", "v1")
    assert stored[0]["input_id"] == "a"
    store.close()
