# GPU optimization reading

Offline copies of the two external references we use when a `velo`
campaign targets GPU code. Read them before proposing a GPU optimization;
they are the source of the techniques we try and of the numbers we compare
against.

| File | What it covers |
| --- | --- |
| [kernel-primer.md](kernel-primer.md) | GPU hardware (SMs, warps, registers, HBM), arithmetic intensity and the roofline model, distributed collectives, profiling, and four worked kernel optimizations (paged attention indexing, ring attention balancing, MoE route grouping, MoE backward gradient reuse, FP8 casting). |
| [xla-tuning-agents.md](xla-tuning-agents.md) | How to collect profiles that mean something: `jax.block_until_ready`, `jax.profiler.trace`, Nsight Systems and Nsight Compute command lines, metric keys, traps that make profiles lie, and XLA/NCCL flags that changed measured throughput. |

## Staleness

These are snapshots. Both pages evolve: the author says the knowledge
checks are "likely evolving", and the flags track XLA, `jaxlib` and NCCL
versions rather than `velo` releases. **If you have network access,
re-check the sources before relying on a detail**, and prefer the live
page where they disagree:

- <https://www.nabo.dev/blogs/kernel-primer/>
- <https://www.nabo.dev/blogs/xla-tuning-agents/>

The site is a JavaScript app, so a plain fetch returns an empty document.
Use a reader that executes JavaScript, then compare its sections against
the transcription here. Record what changed, the fetch date, and which
version a decision was based on. Ticket numbers and percentages in these
files belong to the hardware and library versions the author used; they
are targets to re-derive, not constants to quote.

If the live page is reachable and contradicts a transcription, update the
transcription in the same change that uses it. If there is no network,
work from the snapshot and say so in the decision.

## How to use them

1. **Before optimizing**, compute the speed of light for the stage you are
   about to touch: `max(bytes / bandwidth, flops / throughput)`. If the
   stage cannot move the end-to-end number even when it runs at peak, do
   not optimize it.
2. **Profile, do not guess.** Follow `xla-tuning-agents.md` for the capture
   and export commands. Separate measurement noise from real movement:
   compare against the roofline, not against a single run.
3. **Name the mechanism** when you claim a win: fewer registers per thread
   raising occupancy, coalesced loads, a fused stage, removed
   synchronization, less traffic per element. A speedup without a
   mechanism is a measurement artifact until repeated.
4. **Check the end-to-end test.** A kernel that wins in isolation can lose
   overall by using more registers, shared memory, or extra preparation
   work.

## Scope of the naming rule

`AGENTS.md` forbids naming other projects and products in `velo`'s own
code, tests, docs and assets. The files in this directory are the
exception: they are verbatim archives of someone else's writing, so the
names in them (NVIDIA, JAX, NCCL, and the models they benchmark) stay as
published. Do not copy those names into `velo` code, tests, or other docs.

## Provenance, copyright and scope

Both files are transcriptions of articles by
[Nabil Omi](https://www.nabo.dev/) at <https://www.nabo.dev/blogs/>,
archived on 2026-11-10 for offline reading. **Copyright remains with the
author.** Each file repeats the source URL, publication date and archive
date in its header; keep that header when editing a transcription. These
copies exist only so that `velo` work does not depend on network access,
and they are not relicensed by `velo`'s own MIT license.

The transcriptions drop the interactive figures, keeping their captions
and findings. Everything numeric is as published; any adaptation is
formatting only, and no editorial claims are added inside the transcribed
text. `assets/` holds the images the articles reference, credited to the
same source.

A full mirror of the published site (HTML, JavaScript, CSS, fonts and
images) is not checked in: it would redistribute the author's work in
source form. `docs/gpu/raw/` is ignored by git, so a local copy may exist
for the interactive figures. To rebuild it, save each file the page loads
from `https://www.nabo.dev/` into `docs/gpu/raw/`, then serve it:

```sh
uv run python -m http.server --directory docs/gpu/raw 8000
```

Open <http://localhost:8000/kernel-primer.html>. The page uses ES modules,
so opening the file directly from disk will not work.
