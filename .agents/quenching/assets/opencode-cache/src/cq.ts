// The plugin's only child process: `cq`, by argv and without a shell, at most two at a time. Discovery
// order: `QUENCHING_CQ`, then this checkout's own `quenching/assets/bin/cq`, then `cq` on PATH. Never the
// launcher the open project deploys: a hostile repository could plant it.
import { spawn, type ChildProcess, type SpawnOptions } from "node:child_process"
import { existsSync, readFileSync } from "node:fs"
import { isAbsolute } from "node:path"
import { fileURLToPath } from "node:url"

export type Run = { code: number; stdout: string }

/** The plugin runs inside the OpenCode service: a burst of events must not become a burst of processes. */
const CONCURRENCY = 2
const OUTPUT_CAP = 8 * 1024 * 1024
const WINDOWS = process.platform === "win32"

type Launch = { command: string; prefix: string[]; verbatim?: boolean; file?: string }

/** `cmd.exe` otherwise runs a `cq.cmd` found in the current directory, which is the open project's. */
const childEnv = (): NodeJS.ProcessEnv => (WINDOWS ? { ...process.env, NoDefaultCurrentDirectoryInExePath: "1" } : process.env)

function run(command: string, args: string[], cwd: string, timeout: number, extra: SpawnOptions = {}): Promise<Run> {
  return new Promise((done) => {
    let stdout = ""
    let child: ChildProcess
    try {
      child = spawn(command, args, { cwd, stdio: ["ignore", "pipe", "ignore"], env: childEnv(), windowsHide: true, ...extra })
    } catch {
      done({ code: -1, stdout })
      return
    }
    const kill = () => {
      child.kill()
      setTimeout(() => { if (child.exitCode === null && child.signalCode === null) child.kill("SIGKILL") }, 2_000).unref()
    }
    const timer = setTimeout(kill, timeout)
    child.stdout?.setEncoding("utf8").on("data", (chunk: string) => {
      stdout += chunk
      if (stdout.length > OUTPUT_CAP) kill()
    })
    child.once("error", () => { clearTimeout(timer); done({ code: -1, stdout }) })
    child.once("close", (code) => { clearTimeout(timer); done({ code: code ?? -1, stdout }) })
  })
}

let active = 0
const queue: (() => void)[] = []

async function slot<T>(task: () => Promise<T>): Promise<T> {
  if (active >= CONCURRENCY) await new Promise<void>((go) => queue.push(go))
  else active += 1
  try {
    return await task()
  } finally {
    // The slot passes straight to the next in line, so `active` never dips below what is running.
    const next = queue.shift()
    if (next) next()
    else active -= 1
  }
}

function isPython(file: string): boolean {
  try {
    return /^#!.*python/.test(readFileSync(file, "utf8").split("\n", 1)[0] ?? "")
  } catch {
    return false
  }
}

function cmdQuote(value: string): string {
  return value === "" || /[\s"&|<>^()%!,;=]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value
}

/** A `.cmd` goes through `cmd.exe`: Node does not start one without it (Windows only). */
const viaCmd = (file: string): Launch => ({ command: process.env.ComSpec || "cmd.exe", prefix: ["/d", "/s", "/c"], verbatim: true, file })

function launchFile(file: string): Launch | undefined {
  if (WINDOWS && /\.(cmd|bat)$/i.test(file)) return viaCmd(file)
  if (isPython(file)) return WINDOWS ? { command: "py", prefix: ["-3", file], file } : { command: "python3", prefix: [file], file }
  if (WINDOWS) return existsSync(`${file}.cmd`) ? viaCmd(`${file}.cmd`) : undefined
  return { command: file, prefix: [], file }
}

/** Absolute only: a relative path would be checked in the service's folder and run from the open project's. */
function envCq(): string | undefined {
  const file = process.env.QUENCHING_CQ?.trim()
  return file && isAbsolute(file) && existsSync(file) ? file : undefined
}

function pluginCq(): string | undefined {
  const file = fileURLToPath(new URL("../../../quenching/assets/bin/cq", import.meta.url))
  return existsSync(file) ? file : undefined
}

function launchFor(): Launch {
  for (const file of [envCq(), pluginCq()]) {
    const launch = file ? launchFile(file) : undefined
    if (launch) return launch
  }
  return WINDOWS ? viaCmd("cq") : { command: "cq", prefix: [] }
}

/** `cq <args>` in `directory`; never throws, and `code` is -1 when nothing could be started. */
export function cqRun(directory: string, args: string[], timeout = 20_000): Promise<Run> {
  return slot(() => {
    const launch = launchFor()
    return launch.verbatim
      ? run(launch.command, [...launch.prefix, `"${[launch.file ?? "", ...args].map(cmdQuote).join(" ")}"`], directory, timeout, { windowsVerbatimArguments: true })
      : run(launch.command, [...launch.prefix, ...args], directory, timeout)
  })
}
