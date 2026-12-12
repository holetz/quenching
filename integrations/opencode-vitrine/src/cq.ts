import { spawn, type ChildProcess, type SpawnOptions } from "node:child_process"
import { existsSync, readFileSync, realpathSync } from "node:fs"
import { dirname, isAbsolute, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"

/** Uma execução de processo, sem lançar: o chamador decide pelo exit code. */
export type Run = { code: number; stdout: string; stderr: string }

/**
 * Como iniciar um `cq`: o executável, os argumentos que vêm antes dos do chamador e se a
 * linha vai crua para o `cmd.exe` (Windows, um `.cmd`). `source` diz de onde ele veio.
 */
export type Launch = {
  command: string
  prefix: string[]
  verbatim?: boolean
  file?: string
  source: "env" | "source" | "remote" | "plugin" | "path"
  /** A tag de release que um lançamento `remote` executa; é também a versão que ele oferece. */
  tag?: string
}

const WINDOWS = process.platform === "win32"

/** Uma leitura do `cq` responde em 0,5–2 s; 15 s já é um processo preso, não um lento. */
export const READ_TIMEOUT = 15_000

/** Teto da saída guardada por processo: um `cq` que despeja mais que isso é morto, não acumulado. */
const OUTPUT_CAP = 8 * 1024 * 1024

function runProcess(command: string, args: string[], cwd: string, timeout: number, extra: SpawnOptions = {}): Promise<Run> {
  return new Promise((done) => {
    let child: ChildProcess
    try {
      child = spawn(command, args, { cwd, stdio: ["ignore", "pipe", "pipe"], env: process.env, windowsHide: true, ...extra })
    } catch (error) {
      done({ code: -1, stdout: "", stderr: String(error) })
      return
    }
    let stdout = ""
    let stderr = ""
    // SIGKILL depois do SIGTERM: um filho que ignora o primeiro não pode sobreviver ao plugin.
    const kill = () => {
      child.kill()
      setTimeout(() => { if (child.exitCode === null && child.signalCode === null) child.kill("SIGKILL") }, 2_000).unref()
    }
    const timer = setTimeout(kill, timeout)
    child.stdout?.setEncoding("utf8").on("data", (chunk: string) => {
      stdout += chunk
      if (stdout.length > OUTPUT_CAP) kill()
    })
    child.stderr?.setEncoding("utf8").on("data", (chunk: string) => {
      if (stderr.length < 64 * 1024) stderr += chunk
    })
    child.once("error", (error) => { clearTimeout(timer); done({ code: -1, stdout, stderr: String(error) }) })
    child.once("close", (code) => { clearTimeout(timer); done({ code: code ?? -1, stdout, stderr }) })
  })
}

// ── teto de processos ────────────────────────────────────────────────────────

/**
 * Um semáforo simples: no máximo `limit` tarefas ao mesmo tempo, o resto espera em fila.
 * O plugin roda dentro do serviço do OpenCode; uma rajada de hooks não pode virar uma
 * rajada de processos Python.
 */
export function limiter(limit: number): <T>(task: () => Promise<T>) => Promise<T> {
  let active = 0
  const queue: (() => void)[] = []
  const next = () => {
    if (active >= limit) return
    const start = queue.shift()
    if (start) start()
  }
  return <T>(task: () => Promise<T>) => new Promise<T>((resolveTask, rejectTask) => {
    queue.push(() => {
      active += 1
      task().then(resolveTask, rejectTask).finally(() => {
        active -= 1
        next()
      })
    })
    next()
  })
}

/** `cq` de leitura simultâneos. O deploy (`upgrade`) e o portal não passam por aqui. */
export const CQ_CONCURRENCY = 2
const cqSlot = limiter(CQ_CONCURRENCY)
const gitSlot = limiter(4)

/** Quantos processos `cq` de leitura estão rodando agora e o pico desde que o módulo subiu. */
export const cqStats = { running: 0, peak: 0, spawned: 0 }

/**
 * Uma promessa por chave enquanto ela está em voo: quem pede o mesmo durante a execução
 * espera a mesma resposta em vez de subir outro processo.
 */
export function singleFlight<T>(): (key: string, task: () => Promise<T>) => Promise<T> {
  const flying = new Map<string, Promise<T>>()
  return (key, task) => {
    const current = flying.get(key)
    if (current) return current
    const promise = task().finally(() => { flying.delete(key) })
    flying.set(key, promise)
    return promise
  }
}

export function exec(command: string, args: string[], cwd: string, timeout = READ_TIMEOUT): Promise<Run> {
  return runProcess(command, args, cwd, timeout)
}

export async function git(cwd: string, args: string[]): Promise<string | undefined> {
  const run = await gitSlot(() => exec("git", args, cwd, 10_000))
  return run.code === 0 ? run.stdout.trim() : undefined
}

const roots = new Map<string, { at: number; value: Promise<string | undefined> }>()

/**
 * O checkout principal do repositório. `--git-common-dir` é o mesmo para todas as worktrees;
 * o diretório pai dele é o checkout que hospeda `.git`. Muda só quando a worktree some, então
 * fica em cache por 10 min: antes cada leitura do `cq` subia um `git` só para isto.
 */
export function mainRoot(cwd: string): Promise<string | undefined> {
  const hit = roots.get(cwd)
  if (hit && Date.now() - hit.at < 600_000) return hit.value
  const value = git(cwd, ["rev-parse", "--git-common-dir"]).then((common) =>
    common ? dirname(isAbsolute(common) ? common : resolve(cwd, common)) : undefined)
  roots.set(cwd, { at: Date.now(), value })
  // Uma falha não fica em cache: a próxima chamada tenta de novo.
  void value.then((root) => { if (!root && roots.get(cwd)?.value === value) roots.delete(cwd) })
  return value
}

// ── o interpretador Python ───────────────────────────────────────────────────

let python: Promise<{ command: string; prefix: string[] }> | undefined

/**
 * O Python que roda o `cq`: `python3` fora do Windows; no Windows o launcher `py -3` quando
 * existe, senão `python` — a mesma ordem do `cq.cmd` que o deploy gera.
 */
function pythonLauncher(): Promise<{ command: string; prefix: string[] }> {
  if (!WINDOWS) return Promise.resolve({ command: "python3", prefix: [] })
  python ??= runProcess("py", ["-3", "--version"], process.cwd(), 10_000).then((run) =>
    run.code === 0 ? { command: "py", prefix: ["-3"] } : { command: "python", prefix: [] })
  return python
}

// ── a linha do cmd.exe ───────────────────────────────────────────────────────

function cmdQuote(value: string): string {
  return value === "" || /[\s"&|<>^()%!,;=]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value
}

/** Um `.cmd` (ou um nome do PATH) pelo `cmd.exe`: o Node não abre `.cmd` sem shell. */
function viaCmd(target: string, source: Launch["source"]): Launch {
  return { command: process.env.ComSpec || "cmd.exe", prefix: ["/d", "/s", "/c"], verbatim: true, file: target, source }
}

// ── de onde vem o `cq` ───────────────────────────────────────────────────────

function isPython(file: string): boolean {
  try {
    return /^#!.*python/.test(readFileSync(file, "utf8").split("\n", 1)[0] ?? "")
  } catch {
    return false
  }
}

/** Um arquivo `cq`: pelo Python quando é script Python; senão o `.cmd` ao lado (Windows) ou o próprio arquivo. */
async function launchFile(file: string, source: Launch["source"]): Promise<Launch | undefined> {
  if (WINDOWS && /\.(cmd|bat)$/i.test(file)) return viaCmd(file, source)
  if (isPython(file)) {
    const py = await pythonLauncher()
    return { command: py.command, prefix: [...py.prefix, file], file, source }
  }
  if (WINDOWS) {
    const cmd = `${file}.cmd`
    return existsSync(cmd) ? viaCmd(cmd, source) : undefined
  }
  return { command: file, prefix: [], file, source }
}

/**
 * O `cq` que vem com o plugin: o pacote é instalado apontando para este checkout, e o
 * checkout carrega `quenching/assets/bin/cq` dois níveis acima do pacote.
 */
export function pluginCq(): string | undefined {
  try {
    const file = fileURLToPath(new URL("../../../quenching/assets/bin/cq", import.meta.url))
    return existsSync(file) ? file : undefined
  } catch {
    return undefined
  }
}

function fromEnv(): string | undefined {
  const value = process.env.QUENCHING_CQ?.trim()
  return value && existsSync(value) ? value : undefined
}

function pathCq(): Launch {
  return WINDOWS ? viaCmd("cq", "path") : { command: "cq", prefix: [], source: "path" }
}

// ── o release remoto ─────────────────────────────────────────────────────────

/** O repositório de onde saem as releases; `QUENCHING_REPO` troca (um fork, um espelho). */
export function remoteRepo(): string {
  return process.env.QUENCHING_REPO?.trim() || "https://github.com/holetz/quenching"
}

/** `QUENCHING_REMOTE=0|off|false|no` desliga o remoto: versão e deploy voltam ao checkout e ao PATH. */
export function remoteEnabled(): boolean {
  return !/^(0|off|false|no)$/i.test(process.env.QUENCHING_REMOTE?.trim() ?? "")
}

/**
 * A maior tag `X.Y.Z` da saída de `git ls-remote --tags --refs`; vazio quando nenhuma é uma
 * versão numérica pura (pré-releases e outros nomes ficam de fora).
 */
export function latestTag(listing: string): string {
  let best: number[] | undefined
  for (const line of listing.split("\n")) {
    const match = /refs\/tags\/(\d+)\.(\d+)\.(\d+)\s*$/.exec(line)
    if (!match) continue
    const parts = [Number(match[1]), Number(match[2]), Number(match[3])]
    const order = best ? parts.map((value, index) => value - best![index]).find((delta) => delta !== 0) ?? 0 : 1
    if (order > 0) best = parts
  }
  return best ? best.join(".") : ""
}

let tagCache: { at: number; ttl: number; value: Promise<string> } | undefined

/**
 * A última release publicada, por `git ls-remote`: uma tag achada vale 10 min, uma falha
 * (sem rede, sem git) vale 1 min, para o painel não pagar a rede a cada abertura.
 */
export function remoteTag(): Promise<string> {
  if (tagCache && Date.now() - tagCache.at < tagCache.ttl) return tagCache.value
  const value = gitSlot(() => exec("git", ["ls-remote", "--tags", "--refs", remoteRepo()], process.cwd(), 15_000))
    .then((run) => (run.code === 0 ? latestTag(run.stdout) : ""))
  const entry = { at: Date.now(), ttl: 600_000, value }
  tagCache = entry
  void value.then((tag) => { if (!tag) entry.ttl = 60_000 })
  return value
}

let uvx: Promise<boolean> | undefined

/** Se o `uvx` responde; resolvido uma vez por processo. */
function hasUvx(): Promise<boolean> {
  uvx ??= runProcess("uvx", ["--version"], process.cwd(), 10_000).then((run) => run.code === 0)
  return uvx
}

/** O `cq` de uma release, sem clone: `uvx --from git+<repo>@<tag>#subdirectory=quenching cq`. */
export function remoteLaunch(tag: string): Launch {
  return { command: "uvx", prefix: ["--from", `git+${remoteRepo()}@${tag}#subdirectory=quenching`, "cq"], source: "remote", tag }
}

async function remoteCq(): Promise<Launch | undefined> {
  if (!remoteEnabled() || !(await hasUvx())) return undefined
  const tag = await remoteTag()
  return tag ? remoteLaunch(tag) : undefined
}

/**
 * O `cq` da própria árvore quando o alvo é o repositório-fonte do quenching: ali a superfície
 * instalada é gerada da árvore de trabalho (o gate recusa uma instalação vinda de uma release).
 * Só vale quando esse `cq` é o do checkout do plugin (mesmo arquivo por `realpath`): o layout
 * sozinho um repositório hostil imita, mas não controla onde o plugin foi instalado.
 */
export function sourceCq(root: string | undefined): string | undefined {
  if (!root) return undefined
  const file = join(root, "quenching/assets/bin/cq")
  if (!existsSync(file) || !existsSync(join(root, "quenching/skills"))) return undefined
  const own = pluginCq()
  if (!own) return undefined
  try {
    return realpathSync(file) === realpathSync(own) ? file : undefined
  } catch {
    return undefined
  }
}

/** O `cq` local: `QUENCHING_CQ`, o do checkout do plugin, o do PATH. */
async function localCq(): Promise<Launch> {
  const env = fromEnv()
  const envLaunch = env ? await launchFile(env, "env") : undefined
  if (envLaunch) return envLaunch
  const bundled = pluginCq()
  const bundledLaunch = bundled ? await launchFile(bundled, "plugin") : undefined
  return bundledLaunch ?? pathCq()
}

/**
 * O `cq` que oferece a versão e faz o deploy em `root`: `QUENCHING_CQ`; o da própria árvore
 * quando `root` é o repositório-fonte; a última release remota (`uvx`); o checkout do plugin;
 * o PATH.
 */
export async function toolCq(root?: string): Promise<Launch> {
  const env = fromEnv()
  const envLaunch = env ? await launchFile(env, "env") : undefined
  if (envLaunch) return envLaunch
  const source = sourceCq(root)
  const sourceLaunch = source ? await launchFile(source, "source") : undefined
  if (sourceLaunch) return sourceLaunch
  return (await remoteCq()) ?? localCq()
}

/**
 * O `cq` local (`QUENCHING_CQ`, o checkout do plugin, o PATH), nunca o do repositório aberto: um repositório
 * hostil poderia plantá-lo. As leituras nunca vão ao remoto: um
 * `uvx` por leitura estouraria o orçamento de carga do painel.
 */
export async function cqBinary(cwd: string): Promise<{ launch: Launch; root?: string }> {
  const hit = binaries.get(cwd)
  if (hit && Date.now() - hit.at < 60_000) return hit.value
  const root = await mainRoot(cwd)
  const value = { launch: await localCq(), root }
  binaries.set(cwd, { at: Date.now(), value })
  return value
}

const binaries = new Map<string, { at: number; value: { launch: Launch; root?: string } }>()

/** Depois de um deploy, o `cq` do projeto pode ter mudado de lugar. */
export function forgetBinaries(): void {
  binaries.clear()
}

/** Os argumentos finais do `spawn` e as opções que o lançamento exige. */
export function spawnArgs(launch: Launch, args: string[]): { command: string; args: string[]; options: SpawnOptions } {
  if (launch.verbatim) {
    const line = [launch.file ?? "", ...args].map(cmdQuote).join(" ")
    return { command: launch.command, args: [...launch.prefix, `"${line}"`], options: { windowsVerbatimArguments: true } }
  }
  return { command: launch.command, args: [...launch.prefix, ...args], options: {} }
}

export function runCq(launch: Launch, args: string[], cwd: string, timeout = READ_TIMEOUT): Promise<Run> {
  const call = spawnArgs(launch, args)
  return runProcess(call.command, call.args, cwd, timeout, call.options)
}

/** O processo de leitura em si; trocável nos testes para medir fila e deduplicação sem Python. */
export let readRunner: (launch: Launch, args: string[], cwd: string, timeout: number) => Promise<Run> = runCq

export function setReadRunner(runner: typeof readRunner): void {
  readRunner = runner
}

const reads = singleFlight<unknown>()

function readJson<T>(cwd: string, args: string[], timeout: number, accept: (code: number) => boolean) {
  return reads(`${cwd}\0${args.join("\0")}`, async () => {
    const { launch } = await cqBinary(cwd)
    const run = await cqSlot(async () => {
      cqStats.running += 1
      cqStats.spawned += 1
      cqStats.peak = Math.max(cqStats.peak, cqStats.running)
      try {
        return await readRunner(launch, [...args, "--json"], cwd, timeout)
      } finally {
        cqStats.running -= 1
      }
    })
    if (!accept(run.code)) return undefined
    try {
      return JSON.parse(run.stdout) as T
    } catch {
      return undefined
    }
  }) as Promise<T | undefined>
}

/**
 * Uma leitura `--json` do `cq`; `undefined` quando o comando recusa ou não devolve JSON.
 * A mesma leitura em voo é compartilhada e no máximo `CQ_CONCURRENCY` rodam ao mesmo tempo.
 */
export function cqJson<T>(cwd: string, args: string[], timeout = READ_TIMEOUT): Promise<T | undefined> {
  return readJson<T>(cwd, args, timeout, (code) => code === 0)
}

/**
 * A mesma leitura, mas um exit 1 ainda entrega o payload: o `schedule` sai 1 num ciclo de
 * dependência, e o ciclo é justamente o dado que o painel precisa mostrar.
 */
export function cqJsonPartial<T>(cwd: string, args: string[], timeout = READ_TIMEOUT): Promise<T | undefined> {
  return readJson<T>(cwd, args, timeout, (code) => code === 0 || code === 1)
}

/** O que a página de configurações recebe: o JSON do `cq config schema --values`, ou o erro. */
export type ConfigRead = { ok: boolean; json: string; error: string }
export type ConfigWrite = { ok: boolean; message: string }

/** Cada chave com tipo, padrão, categoria, escopo, textos e o valor efetivo com a camada que o deu. */
export async function configSchema(cwd: string): Promise<ConfigRead> {
  const { launch } = await cqBinary(cwd)
  const run = await runCq(launch, ["config", "schema", "--values", "--json"], cwd)
  if (run.code !== 0) {
    return { ok: false, json: "", error: run.stderr.trim() || run.stdout.trim() || `cq saiu ${run.code}` }
  }
  return { ok: true, json: run.stdout, error: "" }
}

/** Grava (`value` em JSON) ou remove (`value` nulo) uma chave numa camada, pelo único escritor: `cq config set|unset`. */
export async function configWrite(cwd: string, key: string, layer: "project" | "local", value: string | null): Promise<ConfigWrite> {
  const { launch } = await cqBinary(cwd)
  const args = value === null
    ? ["config", "unset", key, "--layer", layer, "--json"]
    : ["config", "set", key, value, "--layer", layer, "--json"]
  const run = await runCq(launch, args, cwd)
  try {
    const payload = JSON.parse(run.stdout) as { ok?: boolean; message?: string; remedy?: string }
    if (run.code === 0) return { ok: true, message: "" }
    return { ok: false, message: [payload.message, payload.remedy].filter(Boolean).join(" — ") }
  } catch {
    return { ok: run.code === 0, message: run.stderr.trim() || run.stdout.trim() }
  }
}
