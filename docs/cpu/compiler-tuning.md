# Compiler and build tuning for Zen 4

- **Sources:**
  - <https://gcc.gnu.org/onlinedocs/gcc/x86-Options.html>
  - <https://gcc.gnu.org/onlinedocs/gcc/Optimize-Options.html>
- **Archived:** 2026-11-06.
- **Copyright:** Free Software Foundation; GCC documentation. Excerpts
  for offline reference under the documentation's own license.

## `-march` vs `-mtune`

From the GCC x86 manual:

> `-march=cpu-type` generates instructions for the machine type; in
> contrast, `-mtune=cpu-type` merely tunes the generated code for it.
> `-march` implies `-mtune` except where noted. `-march=native` selects
> the CPU of the compiling machine and may produce a binary that does
> not run elsewhere. `-mtune=native` optimizes scheduling for the local
> machine under the constraints of the selected instruction set.

For this server the relevant names are:

| Option | What it does |
| --- | --- |
| `-march=znver4` | Zen 4 ISA: AVX-512 (F, DQ, IFMA, CD, BW, VL, BF16, VBMI, VBMI2, VNNI, BITALG, VPOPCNTDQ), GFNI, plus the usual AVX2/BMI/etc. |
| `-mtune=znver4` | scheduling for Zen 4 without requiring new instructions |
| `-march=native` | `znver4`-equivalent on this host, including everything the CPU reports |
| `-march=x86-64-v3` | portable AVX2/BMI level (no AVX-512) |
| `-march=x86-64-v4` | portable AVX-512 level |

Portability is a real trade-off: a `native` binary measured on this
host may not run on another machine, and AVX-512 can lower the sustained
frequency on some parts. Prefer `-mtune=znver4` when the binary must run
elsewhere; use `-march=znver4`/`native` only for a deliberately
host-specific build, and record the choice with the run.

## Optimization level, LTO and PGO

- `-O2` is the conservative default; `-O3` enables more inlining,
  vectorization and loop transforms. It is not universally faster: code
  size, i-cache pressure and vector width can hurt. Measure.
- `-flto` moves optimization across translation units. It can help
  inlining, but increases build time and sometimes hurts (GCC's own
  comments in some projects note LTO regressions). Measure with the
  same suite.
- PGO is a two-stage build:
  ```sh
  # 1. instrument
  CFLAGS="-O3 -fprofile-generate" CXXFLAGS="-O3 -fprofile-generate" \
      cmake -S . -B build-pgo && cmake --build build-pgo
  # 2. run a representative training set
  ./build-pgo/program workload...
  # 3. rebuild with the profiles, keeping the same build directory
  CFLAGS="-O3 -fprofile-use -fprofile-correction" \
  CXXFLAGS="-O3 -fprofile-use -fprofile-correction" \
      cmake -S . -B build-pgo && cmake --build build-pgo
  ```
  Train on inputs that look like the benchmark, not on synthetic
  micro-cases. PGO is workload-specific; a profile trained on one input
  mix can be neutral or worse on another.
- Smaller, portable levers: `-fno-plt`, hidden visibility
  (`-fvisibility=hidden -fvisibility-inlines-hidden`), `-fno-semantic-
  interposition` (shared libraries), `-fno-rtti`/`-fno-exceptions` only
  when the code does not use them, and `-ffunction-sections
  -fdata-sections -Wl,--gc-sections` for dead-code removal. Each is
  cheap to test and often in the noise.
- Function attributes can change layout: `__attribute__((hot))` on the
  dominant loop, `cold` on error paths, `flatten` only after measuring
  the inlining cost.

## What to record with a result

- compiler and version (`gcc --version`, `clang --version`);
- complete flags, including the `-march`/`-mtune` choice;
- whether LTO/PGO was used and, for PGO, the training inputs;
- the build type (`Release`, `RelWithDebInfo`, `-DNDEBUG`);
- the exact command line and the benchmark's binding (see
  `docs/cpu/README.md`).

`velo` records the variant's flags and environment in the run row, and
`--flags-a/--flags-b` plus `--env-a/--env-b` let you compare two builds
of the same commit. Do not compare a flag change against a different
commit.

## Local observation

On this host, a trial on an integer-heavy solver-style workload found a
small but repeatable gain from `-O3` over `-O2`, no gain from
`-march=native`, and a loss from `-flto` and from Clang 18 versus GCC 13.
That is not a general rule: re-run the comparison for the code and input
mix in front of you, on this host, with the hardware binding recorded.
