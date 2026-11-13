# Manifest reference

`velo.toml` lives at the project root. It is discovered by walking up
from the current directory; the directory containing it becomes the
workspace root. Unknown keys are rejected so typos cannot silently
change behavior.

## `[project]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `name` | string | required | Project name, recorded on runs. |
| `source_repo` | path | `.` | Git checkout that refs resolve in (relative to the project root). |
| `license` | string | none | Informational. |

## `[state]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `dir` | path | `.velo` | Workspace directory, relative to the project root. Must resolve inside the root. |

## `[build]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `mode` | `local`, `container`, or a plugin name | `local` | Where the build runs. |
| `image` | string | none | Container image (required for container mode). |
| `configure_cmd` | list | none | Optional configure step. Tokens: `@SRC@`, `@BUILD@`. |
| `build_cmd` | list | none | Build step. Tokens: `@SRC@`, `@BUILD@`, `@THREADS@`, `@FLAGS@`. |
| `repo` | path | none | Checkout this recipe builds (in `[build.recipes.<name>]`); a variant from it needs no recipe flag. |
| `targets` | list | `[]` | Targets the build needs; expands to `@TARGETS@` (space-joined). |
| `flags` | string | `""` | Default build flags, part of the variant identity. |
| `env` | table | `{}` | Environment variables for build commands. |

`@SRC@` is the exported source tree; `@BUILD@` is the build tree. Both
paths are absolute on the host in local mode, and under `/scratch/` in
container mode. A token that is exactly `@TARGETS@` expands to **one
argument per entry** of `[build].targets`, so a project whose build
system can name targets builds only what its suite runs instead of
everything:

```toml
[build]
targets = ["bench_a", "bench_b"]
build_cmd = ["cmake", "--build", "@BUILD@", "--target", "@TARGETS@", "-j", "@THREADS@"]
```

Leave `@TARGETS@` out of `build_cmd` (or `targets` empty) to build the
default target set.

### `[build.recipes.<name>]`

A project whose variants do not all share one toolchain can declare
alternatives; every recipe field is optional and inherits `[build]`, so
it only states what differs. A variant selects one with
`--recipe-a/--recipe-b/--recipe-c` (or `Variant.recipe`), and only the
recipe in use is hashed into the build key, so editing an unused recipe
does not invalidate a finished build.

A recipe may also name the checkout it belongs to (`repo`, relative to
the project root). A variant built from that checkout then needs no
recipe argument at all — `--repo-b ../rust-tree` is enough — so a
campaign cannot silently configure a checkout with the wrong toolchain.
The lookup is: the recipe the variant names, then the recipe owning its
checkout, then `[build]`.

```toml
[build]
mode = "container"
configure_cmd = ["cmake", "-S", "@SRC@", "-B", "@BUILD@"]
build_cmd = ["cmake", "--build", "@BUILD@", "--target", "@TARGETS@"]

[build.recipes.rust]
configure_cmd = []
build_cmd = ["sh", "@SRC@/ci/build-rust.sh", "@SRC@", "@BUILD@", "@TARGETS@"]

# then: velo campaign ... --repo-b ../rust-tree --recipe-b rust
```

`--recipe-b nope` (an undefined name) is rejected by `doctor` and by
any command that builds, and a recipe with neither `configure_cmd` nor
`build_cmd` is rejected at load time.

## `[run]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `image` | string | `build.image` | Image used for runs. |
| `container_workdir` | string | `/scratch/work` | Working directory inside the container. |
| `src_template` | string | `/scratch/build/{key}.src` | Container path of the source tree. |
| `build_template` | string | `/scratch/build/{key}` | Container path of the build tree. |
| `tokens` | table | `{}` | Extra `@KEY@` values for suite rows. |
| `env` | table | `{}` | Environment variables for run commands. |
| `docker_args` | list | `[]` | Extra arguments inserted before the image reference, e.g. `["--runtime=nvidia", "--shm-size=2g"]`. |
| `extra_volumes` | list | `[]` | Extra bind mounts as `HOST:CONTAINER`; a relative host path resolves against the project root. |
| `warmup` | int | `0` | Executions to discard per row per variant, when they are short (see `warmup_below`). |
| `warmup_below` | float | `1.0` | Duration in seconds below which a warm-up execution may be discarded. |

Templates may use `{key}` and `{sha}`.

`warmup` exists because a program's first execution is often not the
program: it builds a cache, faults its input into page cache, or pays a
JIT bill that never returns. One cold sample at the start of each arm is
enough to inflate the variance by two orders of magnitude and hide a
real effect.

It is bounded by `warmup_below`, because warm-up is only worth its cost
while the one-off effect is a large fraction of the sample: `velo` runs
the row, and discards that execution only if it finished within
`warmup_below` seconds, repeating up to `warmup` times. A run that takes
longer than the bound is kept as the sample — repeating a twenty-minute
factorization to save a cache build would waste the campaign's wall time
for an effect that is noise at that scale. Both micro and pipeline
campaigns follow the same rule.

`docker_args` is how a project reaches runtime features the built-in argv
does not model: a vendor container runtime, IPC/shm sizing, a network
mode, or device flags for hardware the `--gpus` shorthand does not cover.
`extra_volumes` is for data that lives outside the workspace (a dataset,
a prebuilt image layer); anything the project itself generates belongs
under the workspace instead.

## `[metrics]`

Each key names a metric usable in a suite row's `metric=` tag.

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `kind` | `wall`, `cpu`, `rss`, `regex`, a `module:function` path, or a plugin name | `wall` | Parser to use. |
| `regex` | string | none | Required for `kind="regex"`. |
| `group` | int | `1` | Capture group of the number. |
| `unit` | string | `s` | Unit recorded with the sample. |
| `direction` | `lower` or `higher` | `lower` | Which direction is better. |

Built-ins `wall` and `cpu` are always available. A metric whose `kind`
is a `module:function` dotted path is resolved against the project root
and called with the keywords it declares (`stdout`, `stderr`, `wall`,
`cpu`, `returncode`); it returns a number (in the metric's `unit`) or a
`Measurement`. That keeps a tool-specific parser, such as "CPU seconds
per unit of work reported in the output", inside the project instead of
requiring an installed plugin.

## `[phases]`

| Key | Type | Meaning |
| --- | --- | --- |
| `order` | list | Phase order for reports. |
| `extractor` | dotted path | `module:function` called as `fn(workdir, stdout, stderr) -> dict[str, float]`. |

## `[pipeline]`

| Key | Type | Meaning |
| --- | --- | --- |
| `command` | list | Whole-program command. Tokens: `@SRC@`, `@BUILD@`, `@INPUT@`, `@INPUT:id@`, `@THREADS@`. |
| `workdir` | string | Working directory (defaults to the build tree). |
| `inputs` | table | id -> path, the input set the pipeline runs over when `--input` is not given. |

`@INPUT@` expands to the input of the run in progress, which is what a
ladder of sizes needs: one command, one entry per input in `[pipeline].inputs`.
`velo pipeline --input id=path` names the inputs a campaign runs and
overrides their paths, so a manifest can declare the whole ladder while a
command line narrows a campaign to the one case under study; without the
flag every declared input runs.

```toml
[pipeline]
command = ["./bench/run-one.sh", "@INPUT@"]
inputs = { c60 = "inputs/c60", c80 = "inputs/c80" }
```

## `[policy]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `regimes` | list | `["small","large"]` | Allowed regime tags. |
| `stage_of_record` | table | `{}` | phase -> required stage, or a list of acceptable stages. |
| `require_large_regime` | bool | `true` | Accept only large-regime wins. |
| `mde_micro` | float | `0.01` | MDE target for `input_id IS NULL` comparisons. |
| `mde_pipeline` | float | `0.05` | MDE target for comparisons across inputs. |
| `logbook` | table | see below | decision -> file. |

A phase that can legitimately be measured on more than one row lists
them: `stage_of_record = { sieving = ["sieve_host", "sieve_cpu"] }`. A
candidate recorded on any listed stage is accepted; a stage outside the
list is a policy violation.

The default logbook mapping is `accept = IMPROVEMENTS.md`,
`reject = NEGATIVE.md`, `unresolved = UNRESOLVED.md`. Every entry states
its `decision:` explicitly, in addition to the statistical verdict.

## `[preflight]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `require_quiet` | bool | `true` | Refuse to start when the host is busy. |
| `forbidden_containers` | list | `[]` | Python regexes matched against running container names. |
| `max_cpu_percent` | float | `10.0` | Refuse to start when aggregate CPU use exceeds this. |
| `cpu_sample_seconds` | float | `0.5` | Window used to measure CPU use. |

`--force` (alias `--allow-shared-host`) skips the quiet-host check; the
override is recorded in the run's environment snapshot.

## Example

```toml
[project]
name = "cbench"
source_repo = "."

[build]
mode = "local"
build_cmd = ["cc", "-O2", "-o", "@BUILD@/bench", "@SRC@/bench.c"]

[run]
tokens = { THREADS = "{threads}" }

[metrics]
wall = { kind = "wall" }
cpu = { kind = "cpu" }
p99 = { regex = "p99_ms=([0-9.]+)", group = 1, unit = "ms" }

[phases]
order = ["parse", "compute", "write"]

[policy]
regimes = ["small", "large"]
stage_of_record = { compute = "compute_large" }
require_large_regime = true

[preflight]
require_quiet = false
```
