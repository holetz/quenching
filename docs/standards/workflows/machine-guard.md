---
type: standard
title: Machine guard contract
description: Who is about to launch heavy work asks `cq config machine --wait` first; the answer is `ok`, `hold` or `unknown` from what the machine gives with no privilege, a wait that ends still held exits 75, nothing running is ever stopped, and CPU and memory pressure are shown and never hold until measured
resource: quenching/assets/bin/quenching/common/machine.py, quenching/assets/bin/quenching/config/__init__.py, quenching/references/specs-execute/execution.md, quenching/agents/spec-orchestrator.md, quenching/skills/quenching-specs/references/autopilot.md
tags: [workflows, machine, autonomy, configuration]
timestamp: 2026-12-26
audience: both
authority: current
source: spec 3164, a guard for the machine's limits
maintainer: quenching
---

# Machine guard contract

<!-- rules -->

A ceiling of workers fixed beforehand does not know whether the machine is choking, nor that two
projects share its disk. So **who is about to launch heavy work asks first**, and nothing else
changes: there is no service, no timer and no hook, and **the guard never stops, pauses, kills or
re-prioritizes work that is already running**.

## The verb

- `cq config machine [--json] [--gpu]` reads once: exit 1 on `hold`, 0 otherwise.
- `cq config machine --wait [seconds]` answers "may I launch". Not held: exit 0 and no output.
  Held: one `machine-hold:` line says what it waits for, and it returns 0 once the machine has been
  clear for 20 s. When the time ends still held (default 300 s) it says so and exits **75**.
- A hold that waiting cannot cure (room on the disk) answers at once, exit 75, naming what to free.
- With `CI` set (non-empty) `--wait` never holds.
- Waiting is for the shell. The MCP server answers one call at a time, so a tool call with `wait`
  is refused at once (`cf-machine-wait-in-tool-call`); the plain read answers there.
- A project's own test command takes one line: `cq config machine --wait && <test command>`. The
  `machine-hold:` line tells an exit of the guard from a red test. `/quenching-align proof` offers
  that line once for the test command `AGENTS.md` names, and a refusal is kept in
  `shared.align.declined` as `proof-machine-guard`.

`unknown` lets a launch through: it cannot justify holding. It is never reported as `ok`.

## Who asks, and what exit 75 means to them

| Who | On exit 75 |
| --- | --- |
| `execute`, before a test run | asks once more; on a second 75 the task stays not done and the run returns the `machine-hold:` line as its reason, never a red test |
| the spec-orchestrator, before a `spec-runner` | launches nothing and asks again when a worker returns; with none running, launches one and says why the machine reads `hold` |
| the autopilot, before a runner it launches itself | the same as the orchestrator |

## Signals

The overall state is `hold` if any signal is over its limit, else `unknown` if any cannot be read,
else `ok`. A reading that fails marks its own signal `unknown`; the others keep theirs and can
still hold. A signal whose limit is `null` is shown only.
`temperature` is the sensor closest to its limit and `otherTemperature` the hottest sensor with
none, so neither hides the other; with no limited sensor, `temperature` shows the hottest.

| Signal | Linux | WSL | macOS | Windows |
| --- | --- | --- | --- | --- |
| disk, memory, CPU pressure | `/proc/pressure` | `/proc/pressure` when present | unknown (CPU from load average) | unknown |
| free memory | `/proc/meminfo` | `/proc/meminfo` | `vm_stat` | `GlobalMemoryStatusEx` |
| room on the disk | the repository's file system | same | same | same |
| room on the RAM disk | `/dev/shm` | same | unknown | unknown |
| temperature | `/sys/class/hwmon` | unknown | unknown | unknown |
| GPU, only with `--gpu` | `/sys/class/drm`, else `nvidia-smi` | `nvidia-smi` | unknown | `nvidia-smi` |

A GPU counts only for who uses it, so `execute` and the conductors never pass `--gpu`.

On Linux a read opens files and starts no process (`nvidia-smi` only with `--gpu`). On an NVMe
drive temperature opens only the composite sensor, unless `maxTemperatureC` is set, because each
of those reads costs milliseconds.

## Default limits

| Signal | Holds when |
| --- | --- |
| disk pressure (`some`, `avg10`) | over 25% |
| memory pressure, CPU pressure | never: shown only |
| free memory | under the smaller of 4096 MB and 15% of the total |
| room on the disk | under 2048 MB |
| room on the RAM disk | under the smaller of 1536 MB and 15% of its size |
| temperature | NVMe at 74 °C or more; any other sensor never: shown only |
| GPU use or memory | at 90% or more |

CPU and memory pressure have no default because neither has a measured point where work starts to
suffer. No artificial load is made to find one. A person who has measured their machine sets
`memoryPressurePercent` or `cpuPressurePercent`, and only then it holds. The same goes for
`maxTemperatureC`: set, every sensor holds at it, the NVMe one included.

## Configuration

`shared.machineGuard.{enabled, waitSeconds, ioPressurePercent, memoryPressurePercent,
cpuPressurePercent, minMemoryMb, minDiskMb, minRamDiskMb, maxTemperatureC, maxGpuPercent}`. The
keys are `private`, because they describe a machine and not a project: the user layer, then the
primary checkout's local layer, then this checkout's; the versioned file is ignored. A bad value
falls back with a warning. `enabled: false` answers `unknown` with `guard off`.

## What was measured

One physical machine: Intel i7-1365U, 12 threads, 32 GB, NVMe, Linux 7.0, on 2026-12-26. 108
readings every 5 s during normal work (several agent sessions and a test run), with no load made
for the purpose. All read `ok`.

| Signal | Median | 90th percentile | Highest (lowest for room) |
| --- | --- | --- | --- |
| disk pressure | 0.0% | 0.6% | 3.6% |
| memory pressure | 0.0% | 0.0% | 0.0% |
| CPU pressure | 21.2% | 34.5% | 51.2% |
| free memory | 21654 MB | | 20868 MB |
| room on the disk | 52298 MB | | 52017 MB |
| room on the RAM disk | 13939 MB | | 13601 MB |
| temperature, sensor closest to its limit | 76 °C | 78 °C | 80 °C |

One read took 13 ms at the median and 30 ms at the most over 30 reads in one process.
Reading the sensors with no limit too, to show them, it took 34 ms at the median and 85 ms at the
most over 30 reads.

Another 24 readings, about 4 s apart, of the earlier default (any sensor 10 °C under its critical
value): 2 said `hold`, at 99 and 93 °C against 90, with CPU pressure at 0.1% and disk pressure under
1%. A CPU sensor peaks like that with nothing waiting on the machine, so only the NVMe limit is a
default.

**Not measured:** a second physical machine, the CI runners' readings, macOS, Windows, WSL, a
machine with a GPU, and the point where any limit starts to protect. A second machine is added
here when its owner runs `cq config machine --json` there.
