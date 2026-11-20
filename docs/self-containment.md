# Self-containment

`velo` writes only under the project's workspace.

## Rules

1. The workspace root is the directory containing `velo.toml`. It is
   found by walking up from the current directory. All state resolves
   under it.
2. The workspace is `<root>/.velo` unless `--state-dir` names another
   directory. The state directory must resolve inside the project root.
3. The project root and the state directory must not be `/tmp`,
   `/var/tmp`, `/run`, or `/dev/shm`.
4. Every child process receives:
   - `TMPDIR`, `TEMP`, `TMP` → `<state>/tmp`
   - `HOME` → `<state>/tmp/home`
   - `XDG_CACHE_HOME`, `XDG_DATA_HOME`, `XDG_CONFIG_HOME` →
     `<state>/cache/...`
   - `UV_CACHE_DIR`, `CARGO_HOME`, `CCACHE_DIR`, `SCCACHE_DIR`,
     `GOCACHE`, `PIP_CACHE_DIR`, `DOCKER_CONFIG` → `<state>/cache/...`
5. Container runs bind `<state>/tmp` at `/scratch`; inside the container
   `TMPDIR=/scratch/tmp` and `HOME=/scratch/home`. The image never
   decides where scratch goes.
6. Tests use `--basetemp=<state>/tmp/pytest`, so `tmp_path` is local too.

## Exceptions

Container images live in the container daemon's store. That store is
daemon-managed and outside the project. A rootless daemon with a
project-local `data-root` is the strict option.

## Checking

```sh
velo doctor
```

fails if any resolved path is outside the workspace or points at an
ambient temp directory, and reports the free space available.

## Generated state and cleanup

`.velo/` is generated and must be ignored by version control. Build trees
are extracted with `git archive`, which includes tracked files; tracking
`.velo/` copies the state directory into every build tree and grows
recursively. Add `.velo/` to `.gitignore` and remove it from history if it
was tracked.

`velo clean --builds` removes `.velo/build`; `--all` also removes
`.velo/tmp`, `.velo/fixtures`, and `.velo/logs`. `bench.db` is retained.
`velo doctor` reports disk usage. Never copy `.velo/` into a build context
or another workspace.
