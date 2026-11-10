# GPU profiling and optimization for agents

Read [A primer on GPUs and kernel optimization](kernel-primer.md) first.
This page collects the profiling instructions and runtime options used in
that article.

- **Author:** Nabil Omi
- **Source:** <https://www.nabo.dev/blogs/xla-tuning-agents/>
- **Archived:** 2026-11-10, transcribed from the published page. The
  original is a JavaScript app; `raw/` holds the unmodified site assets.
  Copyright remains with the author.

## Profiling for agents

### Measuring the right thing

JAX uses XLA to compile array operations for the device. Once it submits
that work, the CPU can continue while the GPU runs it. Timing a Python
call can therefore stop before the computation finishes.
`jax.block_until_ready` waits for the result, giving us a completion time.
We also need to compile and warm the function first, since the first call
may spend much of its time compiling. JAX's
[asynchronous dispatch documentation](https://docs.jax.dev/en/latest/async_dispatch.html)
explains this behavior.

JAX can also collect a trace. Wrap the warmed calls in `jax.profiler.trace`
and wait for the final result inside that region. The resulting timeline
opens in Perfetto or XProf. `jax.profiler.TraceAnnotation` lets us name
sections such as prefill and decode, making it easier to find them later.
The [JAX profiling guide](https://docs.jax.dev/en/latest/profiling.html)
shows the setup.

Additionally, it helps to take many measurements when estimating runtime:
the GPU is not static, and a single measurement can be inaccurate.

### Nsight Systems

Typically, I use a combination of two NVIDIA profilers. **Nsight Systems**,
invoked as `nsys`, shows what the CPU and GPU were doing over time.
**Nsight Compute**, invoked as `ncu`, measures what happened inside a
selected kernel, including memory traffic and instruction activity. I
usually start with Systems to find the expensive operation, then use
Compute to investigate it.

A starting point for Nsight Systems is:

```
nsys profile --trace=cuda,nvtx,osrt --sample=none \
    --cuda-graph-trace=node --output=decode-profile \
    python your_program.py
```

The comma-separated names in `--trace=cuda,nvtx,osrt` select which kinds
of activity to record. The command breaks down as follows:

| Part | Meaning |
| --- | --- |
| `nsys profile` | Launch the program and collect a profiling report. |
| `cuda` in `--trace` | Record calls to NVIDIA's GPU runtime on the CPU, along with GPU activity such as kernel execution and memory copies. |
| `nvtx` in `--trace` | Record named markers and ranges emitted through NVIDIA's annotation API by the program or its libraries, such as a labeled decode phase. |
| `osrt` in `--trace` | Record operating-system runtime library calls, such as lock waits and file I/O, to help explain what the CPU is doing while the GPU waits. |
| `--sample=none` | Disable periodic sampling of where CPU threads are executing, reducing profiling overhead. The selected activity traces are still collected. |
| `--cuda-graph-trace=node` | A CUDA graph records operations and their dependencies for replay. This shows each operation inside it, with more overhead than tracing the whole graph as one event. |
| `--output=decode-profile` | Name the report `decode-profile.nsys-rep`. |
| `python your_program.py` | The program to run under the profiler; replace this with your entry point. |

The report can be inspected from the terminal, which is useful on a
cluster or a machine without a desktop:

```
nsys stats --report cuda_gpu_kern_sum,cuda_api_sum,nvtx_sum,osrt_sum \
    decode-profile.nsys-rep
```

`--report` selects the summaries to print:

| Report | What it shows |
| --- | --- |
| `cuda_gpu_kern_sum` | GPU kernel durations grouped by kernel name. |
| `cuda_api_sum` | Durations of CUDA calls on the CPU, including launch and synchronization calls. |
| `nvtx_sum` | Durations of named application ranges, if the program emitted them. |
| `osrt_sum` | Durations of host runtime calls, useful for locating blocking and waits. |

`Total Time` helps us find expensive repeated work. Check the call count
too: a short kernel called thousands of times can cost more than a long
one called once. `Time (%)` divides by the summed durations in that
report, so overlapping kernels can make it quite different from a fraction
of wall-clock time. The report also loses the order of operations. We need
a timeline to see what ran together and what waited. NVIDIA describes the
[summary reports here](https://docs.nvidia.com/nsight-systems/AnalysisGuide/index.html#statistical-reports-shipped-with-nsight-systems).

For the actual sequence of GPU events, export a CSV:

```
nsys stats --report cuda_gpu_trace --format csv --output decode-events \
    decode-profile.nsys-rep
```

This writes `decode-events_cuda_gpu_trace.csv`, including each event's
`Start`, `Duration`, `Device`, and `Strm` (stream, an ordered queue of GPU
operations). Times default to nanoseconds; divide by 1000 to get
microseconds. Those timestamps let us examine gaps and overlap across
GPUs, instead of trying to infer them from totals. The
[CLI guide](https://docs.nvidia.com/nsight-systems/UserGuide/index.html#cli-stats-command-switch-options)
documents these export options.

If you have the Nsight Systems GUI on your workstation, you can also copy
the `.nsys-rep` there and open it; the capture machine does not need a
desktop. The CUDA API rows show calls to NVIDIA's GPU runtime on the CPU,
while the GPU stream rows show device execution.

For a focused capture, add `--capture-range=cudaProfilerApi` and bracket
the warmed region with `cudaProfilerStart()` and `cudaProfilerStop()`,
synchronizing before the latter. These options are documented in the
[Nsight Systems user guide](https://docs.nvidia.com/nsight-systems/UserGuide/index.html).

Look at a complete decode step across all the GPUs. If a GPU has a large
gap, check what the CPU and other ranks were doing at that time. Lots of
short kernels are a reason to investigate launch overhead and arrays
passed between kernels. A long Python or CUDA call may be waiting for work
already submitted to the GPU; the timeline helps us find that work.

Be careful when adding durations. Kernels on different streams or GPUs may
run at the same time, so their sum can exceed the elapsed time. Follow the
dependencies to see which operations delay completion.

### Nsight Compute

For an expensive kernel, start with Nsight Compute's `SpeedOfLight`,
`MemoryWorkloadAnalysis`, and `Occupancy` sections. They show how much
compute and memory bandwidth the kernel used, how many bytes it moved, and
how many warps could be resident. Recall that more resident warps can help
an SM do useful work while others wait. We still need to measure latency
to see whether that helps this kernel. NVIDIA explains these sections in
its [profiling guide](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html).

To investigate attention, we can run the attention part of one transformer
layer on its own, including its projections and KV-cache operations. The
script below creates example inputs, compiles that work, and runs it a few
times to warm it up. It then asks Nsight Compute to collect counters for
the next execution:

```
CUDA_VISIBLE_DEVICES=0 ncu --profile-from-start off --nvtx \
    --clock-control none --cache-control all \
    --section SpeedOfLight --section MemoryWorkloadAnalysis \
    --section Occupancy --section SourceCounters \
    --export attention-profile \
    python scripts/benchmarks/profile_jampacker_hbm.py \
    --preset 8B --kind attention --batch-size 128 \
    --context-length 4096 --arms split_k \
    --output /tmp/attention-profile
```

The arguments after the script name describe the work to run: `--preset
8B` selects Qwen3-8B's dimensions, `--kind attention` selects the
attention part of the layer, and the batch and context options give us 128
sequences with 4096-token contexts. `--arms split_k` selects an
implementation which divides the context between thread blocks and
combines their partial attention results.

The `ncu` options control measurement. `--profile-from-start off` delays
collection until the script requests it, keeping compilation and warmup
out of the report. The script labels executions with the Python `nvtx`
package; `--nvtx` includes those labels in the report. The resulting
counters describe one GPU's work; the full model's trace shows how that
work fits around communication.

Open the `.ncu-rep` in Nsight Compute. It calls device-memory traffic
**DRAM**; HBM is one kind of DRAM. For an attention read, I check the bytes
and bandwidth first. If the kernel is already near sustained HBM
bandwidth, we need to read fewer bytes or reuse more of them to save much
time. If it is well below that bandwidth, we need to find what is
preventing the reads from progressing. That could be too few independent
loads, conversion work, or dependencies in the kernel. The instruction and
cache counters help narrow it down.

If bandwidth is low, we can look at why the SMs are waiting.
`SourceCounters`, collected with `--section SourceCounters`, samples the
instructions where warps stall. A **long-scoreboard stall** is a wait for
a result from the L1/texture memory path, which also serves global-memory
loads. **Math-pipeline throttle** means the execution unit needed by the
next instruction is busy. Here are the exact keys for those sampled
reasons:

| Metric key | What it helps us find |
| --- | --- |
| `smsp__pcsamp_warps_issue_stalled_long_scoreboard` | Instructions waiting for memory results. Together with low HBM throughput, this suggests looking at load dependencies, cache reuse and pipelining. |
| `smsp__pcsamp_warps_issue_stalled_math_pipe_throttle` | Instructions waiting for an execution pipeline. Check which arithmetic or conversion instructions are competing for that pipeline. |

These are sample counts. On the Source page, we can locate the
instructions associated with them and inspect their dependencies. A warp
can wait while another warp runs, so I also check whether those waits
leave the scheduler without ready work. NVIDIA describes the keys and
their interpretation in its
[metrics reference](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html#metrics-reference).

Nsight Compute often runs the kernel several times to collect all the
requested counters. The command above flushes caches before each replay
and leaves the clocks unchanged. That gives us cold-memory measurements,
including for inputs which might normally be in cache. Use the same replay
settings when comparing reports. NVIDIA documents them in the
[CLI guide](https://docs.nvidia.com/nsight-compute/NsightComputeCli/index.html).

### Misleading profiles

The profiler can slow the program down considerably. In one small-batch
MoE run on two H200s, decode took 5.568 ms per step without tracing. The
trace showed 9.856 ms of device activity per step on the busier GPU. It
helped us count kernels and compare when ranks reached a collective, but
those traced durations were a poor estimate of the time an optimization
would save. I rerun the program without profiling to measure the actual
improvement.

XLA can record groups of operations in **command buffers**, then replay
them with CUDA graphs. This saves the CPU from launching each operation
again on every decode step. In the versions used here, profiling could
disable that behavior and launch operations individually. Our harness sets
`--xla_enable_command_buffers_during_profiling=true` before initializing
the backend. We will return to this flag below.

If we repeatedly time the same layer, its weights or KV may stay in L2.
During real decode, the GPU reads different layers in succession, so that
reuse can make our benchmark too optimistic. In a batch-one MoE check, a
warm gate/up kernel read about 0.288 MB from DRAM. After evicting L2, it
read about 12.617 MB, which matched the active expert weights.

Before each isolated sample, our harness reads a scratch buffer larger than
the GPU's L2. Those reads displace the data left by the previous sample. We
wait for them to finish, then start timing the stage. This happens after
preparing the inputs and on every participating GPU.

The scratch operation should read the buffer. Writing it leaves dirty
cache lines which may be written back during the kernel we time next. We
saw this with a normalization kernel: scratch-writing eviction caused
1.46 MB of DRAM writes in its counters, while read-only eviction produced
zero. Those writes belonged to our benchmark setup.

We evict L2 before the stage, allowing its kernels to reuse data within
that stage. Nsight Compute's cold replay flushes before each kernel,
removing that reuse. Adding those replay durations would therefore give us
a different workload from the running model. I use the full model to
measure generation, and warm-cache runs when I specifically want to
investigate cache reuse.

For JamInfer, I ultimately want to know whether generation is faster on
representative prompts, batches, and contexts. A local time save might be
small compared with the rest of decode, or the new implementation might
add preparation work elsewhere. Thus, I usually run a token throughput
test before saving a change.

Let's talk about another axis of tuning: configuring the compiler and other
underlying software.

## Flags and options for agents

Some useful performance options are poorly documented or buried in compiler
and communication-library source. The help text may name a feature without
explaining which operations qualify or which other settings it needs. I
found several of these by having agents scroll through the XLA code.

The flags below improved our measured runs on H200s with JAX and `jaxlib`
0.10.0. Most affect collective execution: how XLA launches communication
and which NCCL kernels it uses.

### Command-buffer capture

`--xla_gpu_enable_command_buffer=+COLLECTIVES` lets XLA include supported
collectives in its command buffers. The CPU can replay them through a CUDA
graph instead of launching each communication operation again during every
decode step. The `+` adds collective capture to the default categories.
XLA defines the option
[here](https://github.com/openxla/xla/blob/b6f37ab7767f428fd6f993de5e211643d47d4deb/xla/debug_options_flags.cc).

For Qwen3-30B-A3B on four H200s, with TP4 and 128 sequences, this reduced
median decode-step time from 11.45 ms to 10.61 ms, about 7.3%. Those were
three warmed measurements with a fixed 4096-token prefix and 64 decode
steps, excluding prefill and profiling.

The training launchers use the fuller capture argument:

```
--xla_gpu_enable_command_buffer=+COLLECTIVES,+CUSTOM_CALL,+WHILE,+CONDITIONAL,+DYNAMIC_SLICE_FUSION
```

Each category permits capture of a different kind of operation:

- `COLLECTIVES`: GPU communication operations, including all-reduce.
- `CUSTOM_CALL`: calls to external kernels or library implementations which
  support CUDA graph capture.
- `WHILE`: eligible XLA `while` loops and their bodies.
- `CONDITIONAL`: eligible conditional regions, with the branch chosen at
  runtime.
- `DYNAMIC_SLICE_FUSION`: fused operations where runtime indices select
  array slices, including work around library calls.

In the
[XLA build used here](https://github.com/openxla/xla/blob/b6f37ab7767f428fd6f993de5e211643d47d4deb/xla/debug_options_flags.cc#L229),
`COLLECTIVES`, `WHILE`, and `CONDITIONAL` extend the default capture
categories. `CUSTOM_CALL` and `DYNAMIC_SLICE_FUSION` are already enabled by
default, though the launchers name them explicitly. The measured
improvement above was for adding collective capture alone.

We also use `--xla_enable_command_buffers_during_profiling=true` in the
profiling harness. Otherwise, this build replaces command-buffer replay
with individual launches during profiling. The flag lets us observe the
replay used in our ordinary runs, as described in its
[definition](https://github.com/openxla/xla/blob/b6f37ab7767f428fd6f993de5e211643d47d4deb/xla/debug_options_flags.cc#L2441).

### Symmetric NCCL buffers

NCCL, NVIDIA's GPU communication library, needs access to the arrays
participating in a collective. **Registering a buffer** tells NCCL which
region of GPU memory it can use and lets it prepare that access. With
**symmetric memory**, corresponding buffers have matching virtual addresses
(the addresses seen by the program) across ranks. This arrangement allows
NCCL to use specialized collective kernels with less synchronization
overhead, as described in its
[symmetric-memory explanation](https://developer.nvidia.com/blog/enabling-fast-inference-and-resilient-training-with-nccl-2-27/).

`--xla_gpu_experimental_enable_nccl_symmetric_buffers=true` enables this
registration in XLA. With GPU preallocation disabled, we also needed
`XLA_PYTHON_CLIENT_COLLECTIVE_MEM_SIZE_MB=512`, giving XLA a 512 MiB pool
from which to allocate collective buffers.

With collective capture already enabled, this configuration raised decode
throughput by 6.6% for Qwen3-8B and 5.0% for Qwen3-30B-A3B against their
saved ordinary-NCCL baselines. These were TP4, batch-128, fixed-prefix
decode probes with five warmed repeats.

### Synchronous all-reduce

`--xla_gpu_disable_async_collectives=ALLREDUCE` makes XLA run all-reduce
synchronously. An asynchronous all-reduce lets us do independent work
before waiting for its result. In our decode path, the next operation often
needs that result immediately, leaving little work to overlap. Running it
synchronously saved the extra scheduling overhead in this case. XLA
defines the
[control here](https://github.com/openxla/xla/blob/b6f37ab7767f428fd6f993de5e211643d47d4deb/xla/debug_options_flags.cc#L1593).

This improved the three-seed median rollout throughput by 4.7% for
Qwen3-30B-A3B at TP4/DP2 and aggregate batch 32.

### NCCL graph mixing

A program can replay an all-reduce as part of a CUDA graph, then submit
another NCCL call while that graph is still running. NCCL normally includes
coordination to support overlapping work from separate graphs or from a
graph and calls launched outside it. `NCCL_GRAPH_MIXING_SUPPORT=0`
disables that support. Our rollout workers did not overlap calls that way,
so disabling it saved overhead.

An NCCL **communicator** represents a group of ranks communicating
together. With graph mixing disabled, graphs using the same communicator
must run in order. Before submitting a call outside a graph, the CPU must
also wait for the earlier graph's NCCL work on that communicator to finish
on the GPU. Putting both on the same stream is insufficient: NCCL counts a
call as outstanding from CPU submission until GPU completion. The
[documentation](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/env.html#nccl-graph-mixing-support)
gives the supported cases.

In matched single-seed Qwen3-235B-A22B rollouts at TP4/DP2, disabling graph
mixing improved throughput by 8.8%, 6.0%, and 3.5% at aggregate batches 1,
8, and 32. At batch 8, elapsed generation fell from 97.26 seconds to 91.80
seconds.
