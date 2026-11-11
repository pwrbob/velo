from pathlib import Path

from velo.cli import main


def test_init_scaffolds_a_c_project(tmp_path: Path) -> None:
    target = tmp_path / "sample"
    assert (
        main(["init", str(target), "--template", "c", "--name", "sample"]) == 0
    )
    assert (target / "velo.toml").is_file()
    assert (target / "suite.rc").is_file()
    assert (target / "bench.c").is_file()
    assert ".velo/" in (target / ".gitignore").read_text(encoding="utf-8")


def test_plan_prints_sample_sizes(capsys: object) -> None:
    assert main(["plan", "--mde", "0.02", "--cv", "0.05"]) == 0
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert "samples per side" in captured.out


def test_db_path_uses_the_project_workspace(
    project: Path, capsys: object
) -> None:
    manifest = str(project / "velo.toml")
    assert main(["db", "path", "--manifest", manifest]) == 0
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert captured.out.strip() == str(project / ".velo" / "bench.db")


def test_doctor_is_clean(project: Path) -> None:
    assert main(["doctor", "--manifest", str(project / "velo.toml")]) == 0


def test_build_accepts_flags(project: Path) -> None:
    manifest = str(project / "velo.toml")
    assert (
        main(
            [
                "build",
                "--manifest",
                manifest,
                "--ref",
                "HEAD",
                "--label",
                "flagged",
                "--flags=-O9",
            ]
        )
        == 0
    )


def test_parse_env_pairs() -> None:
    from velo.cli import _parse_env

    assert _parse_env(["A=1", "B=x=y"]) == {"A": "1", "B": "x=y"}
    assert _parse_env(None) == {}


def test_parse_env_rejects_bad_pair() -> None:
    from velo.cli import _parse_env

    try:
        _parse_env(["novalue"])
    except SystemExit:
        pass
    else:
        raise AssertionError("expected SystemExit")


def test_campaign_accepts_force() -> None:
    from velo.cli import build_parser

    args = build_parser().parse_args(
        [
            "campaign",
            "--manifest",
            "x",
            "--suite",
            "s",
            "--ref-a",
            "a",
            "--ref-b",
            "b",
            "--force",
        ]
    )
    assert args.force is True


def test_pipeline_inputs_default_to_the_manifest(project: Path) -> None:
    from velo.cli import _pipeline_inputs

    config = _with_pipeline_inputs(project, {"small": "in/small"})
    assert _pipeline_inputs(config, None) == {"small": "in/small"}


def _with_pipeline_inputs(project: Path, inputs: dict[str, str]) -> object:
    from velo.config import Config

    manifest = project / "velo.toml"
    declared = ", ".join(f'{key} = "{path}"' for key, path in inputs.items())
    text = manifest.read_text(encoding="utf-8")
    text += "\n[pipeline]\ncommand = ['./run.sh', '@INPUT@']\n"
    text += f"inputs = {{ {declared} }}\n"
    manifest.write_text(text, encoding="utf-8")
    return Config.load(project)


def test_pipeline_input_flag_selects_the_inputs(project: Path) -> None:
    """Naming an input runs only that input, with the path it was given."""
    from velo.cli import _pipeline_inputs

    config = _with_pipeline_inputs(
        project, {"small": "in/small", "big": "in/big"}
    )
    chosen = _pipeline_inputs(config, ["big=/data/big"])
    assert chosen == {"big": "/data/big"}
