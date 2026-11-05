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
class PhaseExtractor(Protocol):
    def extract(
        self, *, workdir: Path, stdout: str, stderr: str
    ) -> dict[str, float]: ...
```

Entry point group: `velo.phases`. Values are reported as samples with
the phase name as stage and wall seconds as the metric.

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
