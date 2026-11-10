# Plugins

The manifest covers the common case. Drop to Python when a project needs
its own parser.

Plugins are discovered from entry-point groups. A dotted path in the
manifest (`[phases].extractor = "mod:fn"`) is also accepted, so an
adapter can live in the target repository without being installed.

Implemented groups: `velo.metrics`, `velo.phases`, `velo.builders`,
`velo.probes`. The project root is added to `sys.path` before a dotted
phase extractor is imported.

## Metric parser

```python
class MetricParser(Protocol):
    def parse(
        self,
        *,
        stdout: str,
        stderr: str,
        wall: float,
        cpu: float,
        returncode: int,
    ) -> tuple[float, str]: ...
```

Return `(value, unit)`. Entry point group: `velo.metrics`, named by the
manifest's `[metrics.<name>].kind`.

## Phase extractor

```python
def extract(
    *, workdir: Path, stdout: str, stderr: str
) -> dict[str, object]: ...
```

Entry point group: `velo.phases`, or a `module:function` dotted path
resolved against the project root. velo calls the object directly; there
is no class wrapper.

The extractor is called with only the keyword arguments it declares, so
it can stay as small as the example above. The full context available to
it is:

| Keyword | Meaning |
| --- | --- |
| `workdir` | Host path of the build tree. |
| `container_workdir` | The same tree inside the container, or None in local mode. |
| `run_dir` | Host path of this run's private scratch directory. |
| `scratch` | That directory as the command saw it. |
| `input_id` | Input id of this pipeline run, or None. |
| `tree` | The `BuildTree` (key, sha, src, tree, repo). |
| `config` | The loaded `Config`. |
| `workspace` | The `Workspace`. |
| `stdout`, `stderr` | Captured output of the run. |

Return a mapping of phase name to either a number (seconds) or a mapping
with any of `value`, `seconds`, `cpu_seconds`, `wall_seconds`,
`throughput`, `metric` and `unit`. The mapping form lets a phase carry a
side channel, such as relations found per second, without inventing a
stage for it. Phases are stored with `input_id` set, so pipeline
comparisons pair them across inputs.

Extraction is skipped when the run exits non-zero: a failed run has no
meaningful phases.

## Build backend

```python
class BuildBackend(Protocol):
    def build(
        self,
        *,
        workspace: Workspace,
        config: Config,
        source: Path,
        tree: Path,
    ) -> None: ...
```

Entry point group: `velo.builders`, named by `[build].mode`. The two
built-ins are `local` and `container`.

## Environment probe

```python
class EnvironmentProbe(Protocol):
    def capture(self) -> dict[str, Any]: ...
```

Entry point group: `velo.probes`. Probe output is merged into the
machine-state snapshot recorded with every run.
