"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from pathlib import Path

from velo import (
    analyze,
    build,
    campaign,
    doctor,
    environment,
    importers,
    logbook,
    pipeline,
    preflight,
    project,
    report,
    runner,
    scaling,
)
from velo import (
    inputs as inputs_mod,
)
from velo import (
    suite as suite_mod,
)
from velo.config import Config, ConfigError
from velo.fixtures import FixtureSpec, parse_fixtures_rc
from velo.model import Comparison, Variant, Verdict
from velo.stats import (
    DEFAULT_ALPHA,
    DEFAULT_POWER,
    samples_per_side,
)
from velo.store import Store
from velo.workspace import WorkspaceError

VERSION = "0.1.0"
BICYCLE = """
       __o
     _ `\\<,
    (*)/ (*)
"""


def _config(args: argparse.Namespace) -> Config:
    manifest = Path(args.manifest).resolve() if args.manifest else None
    root = manifest.parent if manifest else None
    state = getattr(args, "state_dir", None)
    return Config.load(root, state)


def _open_store(config: Config) -> Store:
    config.workspace.ensure()
    return Store(config.workspace.db_path)


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--manifest",
        help="path to velo.toml (default: search upward)",
    )
    parser.add_argument(
        "--state-dir",
        help="workspace state directory (must be inside the project)",
    )


def _parse_env(values: list[str] | None) -> dict[str, str]:
    env: dict[str, str] = {}
    for value in values or []:
        key, sep, val = value.partition("=")
        if not sep or not key:
            raise SystemExit(f"--env must be KEY=VALUE, got {value!r}")
        env[key] = val
    return env


def _variants(args: argparse.Namespace) -> list[Variant]:
    items = [
        Variant(
            ref=args.ref_a,
            label="baseline",
            build_flags=args.flags_a,
            env=_parse_env(getattr(args, "env_a", None)),
            source_repo=getattr(args, "repo_a", None),
            recipe=getattr(args, "recipe_a", None),
        ),
        Variant(
            ref=args.ref_b,
            label="variant",
            build_flags=args.flags_b,
            env=_parse_env(getattr(args, "env_b", None)),
            source_repo=getattr(args, "repo_b", None),
            recipe=getattr(args, "recipe_b", None),
        ),
    ]
    extra_flags = getattr(args, "flags_c", None) or []
    extra_repos = getattr(args, "repo_c", None) or []
    extra_recipes = getattr(args, "recipe_c", None) or []
    for index, ref in enumerate(getattr(args, "ref_c", None) or [], start=3):
        at = index - 3
        items.append(
            Variant(
                ref=ref,
                label=f"variant-{index}",
                build_flags=extra_flags[at] if at < len(extra_flags) else "",
                source_repo=extra_repos[at] if at < len(extra_repos) else None,
                recipe=extra_recipes[at] if at < len(extra_recipes) else None,
            )
        )
    return items


def _print_comparisons(
    label: str, comparisons: Mapping[str, Comparison]
) -> None:
    print(f"\n## {label}")
    rows = []
    for stage, comparison in comparisons.items():
        row = _as_row(comparison)
        row["stage"] = stage
        rows.append(row)
    print(report.comparison_table(rows))


def _as_row(comparison: Comparison) -> dict[str, object]:
    return {
        "stage": getattr(comparison, "stage", ""),
        "n_a": comparison.n_a,
        "n_b": comparison.n_b,
        "mean_a": comparison.mean_a,
        "mean_b": comparison.mean_b,
        "speedup": comparison.speedup,
        "p_value": comparison.p_value,
        "cohens_d": comparison.cohens_d,
        "mde_rel": comparison.mde_rel,
        "verdict": comparison.verdict,
    }


def _cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.directory).resolve()
    target.mkdir(parents=True, exist_ok=True)
    manifest = target / "velo.toml"
    if manifest.exists() and not args.force:
        print(f"{manifest} already exists (use --force)", file=sys.stderr)
        return 1
    name = args.name or target.name
    templates = _templates(name, args.template)
    for relative, content in templates.items():
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    print(f"initialized {name} in {target}")
    return 0


def _templates(name: str, template: str) -> dict[str, str]:
    header = f'[project]\nname = "{name}"\nsource_repo = "."\n'
    suite = "bench = bench | phase=compute regime=small\n"
    if template == "c":
        body = (
            header + '\n[build]\nmode = "local"\n'
            'build_cmd = ["cc", "-O2", "-o", "@BUILD@/bench",'
            ' "@SRC@/bench.c"]\n'
            + '\n[metrics]\nwall = { kind = "wall" }\n'
            + '\n[policy]\nregimes = ["small", "large"]\n'
        )
        source = (
            '#include <stdio.h>\nint main(void) { puts("bench"); return 0; }\n'
        )
        return {
            "velo.toml": body,
            "suite.rc": suite,
            "bench.c": source,
            ".gitignore": ".velo/\n",
        }
    if template == "rust":
        body = (
            header + '\n[build]\nmode = "local"\n'
            'build_cmd = ["cargo", "build", "--release",'
            ' "--manifest-path", "@SRC@/Cargo.toml",'
            ' "--target-dir", "@BUILD@/target"]\n'
            + '\n[metrics]\nwall = { kind = "wall" }\n'
            + '\n[policy]\nregimes = ["small", "large"]\n'
        )
        cargo = (
            '[package]\nname = "bench"\nversion = "0.1.0"\n'
            'edition = "2021"\n\n[[bin]]\nname = "bench"\n'
            'path = "src/main.rs"\n'
        )
        main = 'fn main() { println!("bench"); }\n'
        return {
            "velo.toml": body,
            "suite.rc": "bench = target/release/bench | phase=compute\n",
            "Cargo.toml": cargo,
            "src/main.rs": main,
            ".gitignore": ".velo/\ntarget/\n",
        }
    body = (
        header + '\n[build]\nmode = "local"\n'
        '# build_cmd = ["make", "-C", "@SRC@"]\n'
        + '\n[metrics]\nwall = { kind = "wall" }\n'
        + '\n[policy]\nregimes = ["small", "large"]\n'
    )
    return {
        "velo.toml": body,
        "suite.rc": "# name = <binary> <args...> [| tags]\n",
        ".gitignore": ".velo/\n",
    }


def _cmd_doctor(args: argparse.Namespace) -> int:
    config = _config(args)
    result = doctor.run_checks(config)
    for note in result.notes:
        print(note)
    for problem in result.problems:
        print(f"PROBLEM: {problem}", file=sys.stderr)
    print("ok" if result.ok else "problems found")
    return 0 if result.ok else 1


def _cmd_db(args: argparse.Namespace) -> int:
    config = _config(args)
    if args.action == "path":
        print(config.workspace.db_path)
        return 0
    store = _open_store(config)
    if args.action == "init":
        print(f"initialized {config.workspace.db_path}")
    elif args.action == "dump":
        for run in store.dump():
            print(json.dumps(run, default=str))
    elif args.action == "repair":
        count = store.fail_orphan_runs()
        print(f"marked {count} orphan run(s) failed")
    store.close()
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    config = _config(args)
    variant = Variant(
        ref=args.ref,
        label=args.label,
        build_flags=args.flags,
        source_repo=args.repo,
        recipe=args.recipe,
    )
    tree = build.ensure_built(
        config.workspace, config, variant, force=args.force
    )
    print(f"{variant.label}: {tree.sha[:12]} -> {tree.tree} (key {tree.key})")
    return 0


def _load_rows(config: Config, suite_path: str) -> list:
    path = Path(suite_path)
    if not path.is_absolute():
        path = config.workspace.root / path
    return suite_mod.load_suite(
        path,
        metrics=config.metrics,
        regimes=config.policy.regimes,
    )


def _load_fixture_specs(config: Config, path: str | None) -> list[FixtureSpec]:
    """Load a fixtures file, resolving relative paths against the root."""
    if not path:
        return []
    target = Path(path)
    if not target.is_absolute():
        target = config.workspace.root / target
    if not target.is_file():
        raise SystemExit(f"fixtures file not found: {target}")
    return parse_fixtures_rc(target.read_text(encoding="utf-8"))


def _cmd_campaign(args: argparse.Namespace) -> int:
    config = _config(args)
    rows = _load_rows(config, args.suite)
    store = _open_store(config)
    try:
        result = campaign.run_campaign(
            store,
            config,
            variants=_variants(args),
            rows=rows,
            rounds=args.rounds,
            reps=args.reps,
            threads=args.threads,
            note=args.note,
            force=args.force,
            inputs=_parse_inputs(getattr(args, "input", None)),
            fixture_specs=_load_fixture_specs(
                config, getattr(args, "fixtures", None)
            ),
            fixture_variant=_fixture_variant(args),
            gpus=args.gpus,
            implementation=args.implementation,
        )
        print(f"runs: {result.runs}")
        for label, comparisons in result.comparisons.items():
            _print_comparisons(label, comparisons)
    finally:
        store.close()
    return 0


def _parse_inputs(values: list[str] | None) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for value in values or []:
        key, sep, path = value.partition("=")
        if not sep or not key or not path:
            raise SystemExit(f"--input must be id=path, got {value!r}")
        mapping[key] = path
    return mapping


def _fixture_variant(args: argparse.Namespace) -> Variant | None:
    """The optional variant built only to produce fixtures."""
    ref = getattr(args, "fixture_ref", None)
    if not ref:
        return None
    return Variant(
        ref=ref,
        label="fixtures",
        source_repo=getattr(args, "fixture_repo", None),
        recipe=getattr(args, "fixture_recipe", None),
    )


def _pipeline_inputs(
    config: Config, values: list[str] | None
) -> dict[str, str]:
    """Resolve which pipeline inputs this campaign runs.

    ``--input id=path`` both names the inputs to run and overrides their
    paths, so a manifest may declare a whole ladder while a command line
    narrows it to the one case under study. Without the flag every
    declared input runs.
    """
    chosen = _parse_inputs(values)
    return chosen or dict(config.pipeline.inputs)


def _cmd_pipeline(args: argparse.Namespace) -> int:
    config = _config(args)
    store = _open_store(config)
    try:
        result = pipeline.run_pipeline_campaign(
            store,
            config,
            variants=_variants(args),
            inputs=_pipeline_inputs(config, args.input),
            rounds=args.rounds,
            reps=args.reps,
            threads=args.threads,
            note=args.note,
            force=args.force,
            gpus=args.gpus,
            implementation=args.implementation,
            input_set_version=args.input_set_version,
        )
        print(f"runs: {result.runs}")
        for label, comparisons in result.comparisons.items():
            _print_comparisons(label, comparisons)
    finally:
        store.close()
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    config = _config(args)
    stage_meta = None
    if args.suite:
        rows = _load_rows(config, args.suite)
        stage_meta = analyze.stage_meta_from_rows(rows, config)
    store = _open_store(config)
    try:
        analyze.compare_runs(
            store,
            args.run_a,
            args.run_b,
            stage_meta=stage_meta,
            alpha=args.alpha,
            mde_micro=config.policy.mde_micro,
            mde_pipeline=config.policy.mde_pipeline,
        )
        print(
            report.comparison_table(
                store.fetch_comparisons(args.run_a, args.run_b)
            )
        )
    finally:
        store.close()
    return 0


def _cmd_decide(args: argparse.Namespace) -> int:
    config = _config(args)
    store = _open_store(config)
    try:
        path = logbook.record_verdict(
            store,
            config,
            run_a=args.run_a,
            run_b=args.run_b,
            stage=args.stage,
            title=args.title,
            note=args.note,
            phase=args.phase,
            reachability=args.reachability,
            projection_id=args.projection,
        )
        print(f"decision recorded in {path}")
    finally:
        store.close()
    return 0


def _cmd_gate(args: argparse.Namespace) -> int:
    config = _config(args)
    store = _open_store(config)
    try:
        rows = store.fetch_comparisons(args.run_a, args.run_b)
    finally:
        store.close()
    if not rows:
        print(
            "no comparisons stored; run 'velo compare' first", file=sys.stderr
        )
        return 2
    failed = False
    for row in rows:
        verdict = str(row["verdict"])
        if verdict == Verdict.B_SLOWER.value:
            print(f"REGRESSION {row['stage']}: {verdict}", file=sys.stderr)
            failed = True
        elif (
            verdict == Verdict.UNDERPOWERED.value
            and not args.allow_underpowered
        ):
            print(f"UNDERPOWERED {row['stage']}", file=sys.stderr)
            failed = True
    print("gate failed" if failed else "gate passed")
    return 1 if failed else 0


def _cmd_project(args: argparse.Namespace) -> int:
    config = _config(args)
    store = _open_store(config)
    try:
        projection = project.project_comparison(
            store,
            args.run_a,
            args.run_b,
            stage=args.stage,
            speedup=args.speedup,
            shares_input=args.shares_input,
        )
        print(project.describe(projection))
        if args.save:
            row = store.fetch_comparison(args.run_a, args.run_b, args.stage)
            assert row is not None
            projection_id = project.persist(store, projection, int(row["id"]))
            print(f"projection {projection_id} stored")
    finally:
        store.close()
    return 0


def _cmd_scaling(args: argparse.Namespace) -> int:
    config = _config(args)
    store = _open_store(config)
    try:
        model = scaling.transform(args.model, config)
        sums = _parse_stage_sums(args.stage_sum)
        ladder = scaling.load_ladder(
            store,
            args.run,
            sizes=_parse_sizes(args.size),
            model=model,
            sums=sums,
        )
        target = args.target_size
        if target is None:
            target = max(
                coordinate
                for points in ladder.values()
                for _, coordinate in points
            )
        report = scaling.fit_ladder(
            ladder,
            model,
            target_size=target,
            curvature=not args.no_curvature,
        )
        print(scaling.describe(report))
    finally:
        store.close()
    return 0


def _parse_sizes(values: list[str] | None) -> dict[str, float]:
    """Parse ``id=N`` size assignments."""
    sizes: dict[str, float] = {}
    for value in values or []:
        name, sep, text = value.partition("=")
        if not sep or not name or not text:
            raise SystemExit(f"--size must be id=N, got {value!r}")
        try:
            sizes[name] = float(text)
        except ValueError:
            raise SystemExit(f"--size must be id=N, got {value!r}") from None
    return sizes


def _parse_stage_sums(
    values: list[str] | None,
) -> dict[str, tuple[str, ...]]:
    """Parse ``name=stage1,stage2`` roll-ups."""
    sums: dict[str, tuple[str, ...]] = {}
    for value in values or []:
        name, sep, text = value.partition("=")
        members = tuple(part for part in text.split(",") if part)
        if not sep or not name or not members:
            raise SystemExit(
                f"--stage-sum must be name=stage1,stage2, got {value!r}"
            )
        sums[name] = members
    return sums


def _cmd_plan(args: argparse.Namespace) -> int:
    n = samples_per_side(args.mde, args.cv, alpha=args.alpha, power=args.power)
    print(f"samples per side: {n}")
    print(f"total executions: {2 * n} per stage (before rows/inputs)")
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    config = _config(args)
    store = _open_store(config)
    try:
        text = report.report_markdown(store, args.run_a, args.run_b)
    finally:
        store.close()
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"wrote {args.output}")
    else:
        print(text)
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    config = _config(args)
    store = _open_store(config)
    try:
        text = report.export_json(store, args.runs)
    finally:
        store.close()
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"wrote {args.output}")
    else:
        print(text)
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    config = _config(args)
    loader = importers.LOADERS[args.format]
    runs = loader(Path(args.path))
    if not runs:
        print("nothing imported", file=sys.stderr)
        return 1
    store = _open_store(config)
    try:
        host = environment.host_identity()
        hardware = store.hardware_id(
            hostname=str(host["hostname"]),
            cpu_model=str(host["cpu_model"]),
            cpu_cores=int(host["cpu_cores"]),
            ram_bytes=host["ram_bytes"],
            gpus_json=str(host["gpus_json"]),
        )
        ids = importers.import_runs(
            store, project=config.project.name, runs=runs, hardware_id=hardware
        )
    finally:
        store.close()
    print(f"imported {len(ids)} run(s): {ids}")
    return 0


def _cmd_clean(args: argparse.Namespace) -> int:
    import shutil

    config = _config(args)
    ws = config.workspace
    targets: list[Path] = []
    if args.all or args.builds:
        targets.append(ws.build_dir)
    if args.all or args.tmp:
        targets.append(ws.tmp_dir)
    if args.all or args.fixtures:
        targets.append(ws.fixtures_dir)
    if args.all or args.logs:
        targets.append(ws.logs_dir)
    if not targets:
        print("nothing selected; pass --all or a target", file=sys.stderr)
        return 1
    for target in targets:
        if target.exists():
            shutil.rmtree(target)
            print(f"removed {target}")
    return 0


def _cmd_inputs(args: argparse.Namespace) -> int:
    config = _config(args)
    entries = inputs_mod.load_input_set(Path(args.directory))
    store = _open_store(config)
    try:
        count = inputs_mod.register_inputs(
            store,
            project=config.project.name,
            version=args.version,
            entries=entries,
        )
    finally:
        store.close()
    print(f"registered {count} input(s) in {args.version}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="velo")
    parser.add_argument(
        "--version",
        action="version",
        version=f"velo {VERSION}{BICYCLE}",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="scaffold a project")
    init.add_argument("directory", nargs="?", default=".")
    init.add_argument("--name")
    init.add_argument(
        "--template", choices=["c", "rust", "generic"], default="generic"
    )
    init.add_argument("--force", action="store_true")
    init.set_defaults(func=_cmd_init)

    for name, func in (
        ("doctor", _cmd_doctor),
        ("db", _cmd_db),
        ("build", _cmd_build),
        ("campaign", _cmd_campaign),
        ("pipeline", _cmd_pipeline),
        ("compare", _cmd_compare),
        ("decide", _cmd_decide),
        ("gate", _cmd_gate),
        ("project", _cmd_project),
        ("scaling", _cmd_scaling),
        ("plan", _cmd_plan),
        ("report", _cmd_report),
        ("export", _cmd_export),
        ("import", _cmd_import),
        ("clean", _cmd_clean),
        ("inputs", _cmd_inputs),
    ):
        subparser = sub.add_parser(name)
        _add_common(subparser)
        subparser.set_defaults(func=func)

    sub.choices["db"].add_argument(
        "action", choices=["init", "path", "dump", "repair"]
    )

    build_parser = sub.choices["build"]
    build_parser.add_argument("--ref", required=True)
    build_parser.add_argument("--label", default="variant")
    build_parser.add_argument("--flags", default="", help="build flags")
    build_parser.add_argument(
        "--repo",
        default=None,
        help="git checkout to resolve the ref in (default: the manifest)",
    )
    build_parser.add_argument(
        "--recipe",
        default=None,
        help="build recipe to use (default: [build])",
    )
    build_parser.add_argument("--force", action="store_true")

    camp = sub.choices["campaign"]
    camp.add_argument("--suite", required=True)
    _add_variants(camp)
    _add_campaign_options(camp)
    camp.add_argument(
        "--input",
        action="append",
        help="id=path, values for @INPUT:<id>@ in micro rows",
    )
    camp.add_argument(
        "--fixture-ref",
        default=None,
        help="variant built only to produce fixtures (when the arms cannot)",
    )
    camp.add_argument("--fixture-recipe", default=None)
    camp.add_argument("--fixture-repo", default=None)

    pipe = sub.choices["pipeline"]
    _add_variants(pipe)
    _add_campaign_options(pipe)
    pipe.add_argument(
        "--input",
        action="append",
        help="id=path, restrict the campaign to these inputs",
    )
    pipe.add_argument("--input-set-version", default=None)

    compare = sub.choices["compare"]
    compare.add_argument("--run-a", type=int, required=True)
    compare.add_argument("--run-b", type=int, required=True)
    compare.add_argument("--suite")
    compare.add_argument("--alpha", type=float, default=DEFAULT_ALPHA)

    decide = sub.choices["decide"]
    decide.add_argument("--run-a", type=int, required=True)
    decide.add_argument("--run-b", type=int, required=True)
    decide.add_argument("--stage", required=True)
    decide.add_argument("--phase")
    decide.add_argument("--title", required=True)
    decide.add_argument("--note", required=True)
    decide.add_argument("--reachability", default="")
    decide.add_argument("--projection", type=int, default=None)

    gate = sub.choices["gate"]
    gate.add_argument("--run-a", type=int, required=True)
    gate.add_argument("--run-b", type=int, required=True)
    gate.add_argument("--allow-underpowered", action="store_true")

    proj = sub.choices["project"]
    proj.add_argument("--run-a", type=int, required=True)
    proj.add_argument("--run-b", type=int, required=True)
    proj.add_argument(
        "--stage",
        required=True,
        help="pipeline stage whose speedup is projected",
    )
    proj.add_argument(
        "--speedup",
        type=float,
        default=None,
        help="override the measured speedup (e.g. a kernel number)",
    )
    proj.add_argument(
        "--shares-input",
        default=None,
        help="input to measure the stage shares at (default: the largest)",
    )
    proj.add_argument(
        "--save",
        action="store_true",
        help="store the projection for the decision record",
    )

    sca = sub.choices["scaling"]
    sca.add_argument(
        "--run",
        type=int,
        action="append",
        required=True,
        help="pipeline run to read (repeatable: pooled into one ladder)",
    )
    sca.add_argument(
        "--size",
        action="append",
        default=[],
        help="input id -> size, e.g. c60=60 (repeatable)",
    )
    sca.add_argument(
        "--model",
        default="identity",
        help="'identity' or module:function mapping a size to a coordinate",
    )
    sca.add_argument(
        "--target-size",
        type=float,
        default=None,
        help="size to share out at (default: the largest rung)",
    )
    sca.add_argument(
        "--stage-sum",
        action="append",
        default=[],
        help="name=stage1,stage2 rolls stages up into one report phase",
    )
    sca.add_argument("--no-curvature", action="store_true")

    plan = sub.choices["plan"]
    plan.add_argument("--mde", type=float, required=True)
    plan.add_argument("--cv", type=float, required=True)
    plan.add_argument("--alpha", type=float, default=DEFAULT_ALPHA)
    plan.add_argument("--power", type=float, default=DEFAULT_POWER)

    rep = sub.choices["report"]
    rep.add_argument("--run-a", type=int, required=True)
    rep.add_argument("--run-b", type=int, required=True)
    rep.add_argument("--output")

    exp = sub.choices["export"]
    exp.add_argument("--runs", type=int, nargs="+", required=True)
    exp.add_argument("--output")

    imp = sub.choices["import"]
    imp.add_argument(
        "--format", choices=sorted(importers.LOADERS), required=True
    )
    imp.add_argument("--path", required=True)

    clean = sub.choices["clean"]
    clean.add_argument("--all", action="store_true")
    clean.add_argument("--builds", action="store_true")
    clean.add_argument("--tmp", action="store_true")
    clean.add_argument("--fixtures", action="store_true")
    clean.add_argument("--logs", action="store_true")

    inp = sub.choices["inputs"]
    inp.add_argument("--version", required=True)
    inp.add_argument("--directory", required=True)

    return parser


def _add_variants(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--ref-a", required=True, help="baseline git ref")
    parser.add_argument("--ref-b", required=True, help="variant git ref")
    parser.add_argument(
        "--ref-c",
        action="append",
        default=[],
        help="additional variant ref (repeatable)",
    )
    parser.add_argument("--flags-a", default="", help="build flags for A")
    parser.add_argument("--flags-b", default="", help="build flags for B")
    parser.add_argument(
        "--env-a",
        action="append",
        default=[],
        help="KEY=VALUE build environment for A (repeatable)",
    )
    parser.add_argument(
        "--env-b",
        action="append",
        default=[],
        help="KEY=VALUE build environment for B (repeatable)",
    )
    parser.add_argument(
        "--flags-c",
        action="append",
        default=[],
        help="build flags for each --ref-c (repeatable)",
    )
    parser.add_argument(
        "--repo-a",
        default=None,
        help="git checkout for A (default: [project].source_repo)",
    )
    parser.add_argument(
        "--repo-b",
        default=None,
        help="git checkout for B (default: [project].source_repo)",
    )
    parser.add_argument(
        "--repo-c",
        action="append",
        default=[],
        help="git checkout for each --ref-c (repeatable)",
    )
    parser.add_argument(
        "--recipe-a",
        default=None,
        help="build recipe for A (default: [build])",
    )
    parser.add_argument(
        "--recipe-b",
        default=None,
        help="build recipe for B (default: [build])",
    )
    parser.add_argument(
        "--recipe-c",
        action="append",
        default=[],
        help="build recipe for each --ref-c (repeatable)",
    )
    parser.add_argument("--implementation", default="")


def _add_campaign_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--note")
    parser.add_argument(
        "--force",
        "--allow-shared-host",
        dest="force",
        action="store_true",
        help="skip the quiet-host check",
    )
    parser.add_argument("--gpus", default=None)
    parser.add_argument(
        "--fixtures",
        default=None,
        help="fixtures file (fixtures.rc grammar) built once per campaign",
    )


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (
        ConfigError,
        WorkspaceError,
        runner.RunError,
        build.BuildError,
        pipeline.PipelineError,
        preflight.PreflightError,
        ValueError,
        KeyError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
