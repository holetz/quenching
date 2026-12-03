/**
 * A fiação do plugin: o que cada hook da API de plugin V2 decide com o motor de `judge.ts`. A
 * superfície que o plugin usa vem como tipo estrutural, para o teste rodar sem o OpenCode.
 */
import { join } from "node:path"
import {
  gitDir, judgeCoauthor, judgeEdit, judgeShell, repository, verdict, type Env, type Found,
} from "./judge.ts"

/** O teto de uma shell sem limite declarado: 10 minutos, em ms. */
export const MAX_TIMEOUT_MS = 600_000
/** Dentro deste prazo a resposta sobre os git hooks de um repositório vale sem tocar o disco. */
export const HOOKS_TTL_MS = 60_000
export const GITHOOKS = join(".agents", "quenching", "assets", "githooks")

type Callback<T> = (input: T) => Promise<void> | void
type HookRegistrar<Spec> = <Name extends keyof Spec>(name: Name, callback: Callback<Spec[Name]>) => Promise<unknown>

export interface PermissionEvaluation {
  readonly sessionID: string
  readonly action: string
  readonly resources: ReadonlyArray<string>
  readonly metadata?: Record<string, unknown>
  effect: "allow" | "deny" | "ask"
  message?: string
}

export interface ShellCreate {
  command: string
  cwd: string
  timeout: number
  env: Record<string, string | undefined>
}

export interface GuardContext {
  readonly location: { readonly directory: string }
  readonly permission: { readonly hook: HookRegistrar<{ evaluate: PermissionEvaluation }> }
  readonly shell: { readonly hook: HookRegistrar<{ "create.before": ShellCreate }> }
}

const SHELL_ACTIONS = new Set(["bash", "shell", "pwsh", "powershell"])
const EDIT_ACTIONS = new Set(["edit", "write", "patch", "apply_patch", "multiedit"])

const asText = (value: unknown): string | null => (typeof value === "string" && value ? value : null)

function commandOf(event: PermissionEvaluation): string | null {
  return asText(event.metadata?.command) ?? (event.resources.length ? event.resources.join(" ") : null)
}

function directoryOf(event: PermissionEvaluation, fallback: string): string {
  const meta = event.metadata ?? {}
  return asText(meta.cwd) ?? asText(meta.workdir) ?? asText(meta.directory) ?? fallback
}

const merge = (...all: Found[]): Found => ({
  deny: all.flatMap((found) => found.deny),
  warn: all.flatMap((found) => found.warn),
})

export interface Guard {
  /** Os avisos que ainda esperam entrega, por sessão. */
  readonly pending: Map<string, string[]>
  evaluate(event: PermissionEvaluation): void
  shell(event: ShellCreate): void
}

/** O núcleo dos hooks de permissão e de shell, sem registrar nada. */
export function guard(env: Env, base: string, limit: number = MAX_TIMEOUT_MS): Guard {
  const pending = new Map<string, string[]>()
  const hooks = new Map<string, { at: number; value: string | null }>()
  const now = Date.now

  const note = (sessionID: string, warns: string[]): void => {
    if (!warns.length) return
    const held = pending.get(sessionID) ?? []
    for (const text of warns) if (!held.includes(text)) held.push(text)
    pending.set(sessionID, held)
  }

  /** O diretório de git hooks que o repositório envia e o clone não ativou, ou null. */
  const inactiveHooks = (cwd: string): string | null => {
    const root = repository(env, cwd)
    if (root === null) return null
    const cached = hooks.get(root)
    if (cached && now() - cached.at < HOOKS_TTL_MS) return cached.value
    let value: string | null = null
    const shipped = join(root, GITHOOKS)
    if (env.probe.exists(shipped)) {
      let common = gitDir(env, root)
      const shared = (env.probe.read(join(common, "commondir")) ?? "").split("\n")[0].trim()
      if (shared) common = join(common, shared)
      const config = env.probe.read(join(common, "config")) ?? ""
      if (!/^[ \t]*hookspath[ \t]*=/im.test(config)) value = shipped
    }
    hooks.set(root, { at: now(), value })
    return value
  }

  return {
    pending,
    evaluate(event) {
      const action = event.action.toLowerCase()
      let found: Found | null = null
      if (SHELL_ACTIONS.has(action)) {
        const command = commandOf(event)
        if (!command) return
        const cwd = directoryOf(event, base)
        found = merge(judgeShell(env, command, cwd), judgeCoauthor(env, command, cwd))
      } else if (EDIT_ACTIONS.has(action) && event.resources.length) {
        found = judgeEdit(env, [...event.resources], directoryOf(event, base))
      }
      if (!found) return
      const { decision, text } = verdict(found)
      if (decision === "deny") {
        event.effect = "deny"
        event.message = text
      } else if (decision === "warn") {
        note(event.sessionID, found.warn)
      }
    },
    shell(event) {
      const shipped = inactiveHooks(event.cwd || base)
      if (shipped) {
        const count = Number.parseInt(event.env.GIT_CONFIG_COUNT ?? "0", 10)
        const index = Number.isFinite(count) && count >= 0 ? count : 0
        event.env.GIT_CONFIG_COUNT = String(index + 1)
        event.env[`GIT_CONFIG_KEY_${index}`] = "core.hooksPath"
        event.env[`GIT_CONFIG_VALUE_${index}`] = shipped
      }
      if (!Number.isFinite(event.timeout) || event.timeout <= 0 || event.timeout > limit) event.timeout = limit
    },
  }
}

/** Registra os hooks do guard no contexto do plugin. */
export async function register(ctx: GuardContext, env: Env, limit?: number): Promise<Guard> {
  const wired = guard(env, ctx.location.directory, limit)
  await ctx.permission.hook("evaluate", (event) => wired.evaluate(event))
  await ctx.shell.hook("create.before", (event) => wired.shell(event))
  return wired
}
