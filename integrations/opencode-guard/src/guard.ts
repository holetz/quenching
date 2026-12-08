/**
 * A fiação do plugin: o que cada hook da API de plugin V2 decide com o motor de `judge.ts`. A
 * superfície que o plugin usa vem como tipo estrutural, para o teste rodar sem o OpenCode.
 */
import { join } from "node:path"
import {
  changesOf, currentBranch, gitDir, inside, judgeCoauthor, judgeEdit, judgeEditContent, judgeShell, repository, verdict,
  type Env, type Found,
} from "./judge.ts"
import { isAbsolute, resolve } from "node:path"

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

/** O que o hook `tool` `execute.before` entrega; a chamada do Code Mode chega com `codemode: true`. */
export interface ToolCall {
  readonly tool: string
  readonly sessionID: string
  readonly codemode?: boolean
  input: unknown
}

export interface ShellCreate {
  command: string
  cwd: string
  timeout: number
  env: Record<string, string | undefined>
}

/** O que o guard escreve na sessão: permissões e entradas de instrução. */
export interface Host {
  permissions(sessionID: string, rules: ReadonlyArray<{ action: string; resource: string; effect: "allow" | "deny" | "ask" }>): Promise<void>
  /** Grava a entrada; `null` a remove. */
  instruction(sessionID: string, key: string, value: string | null): Promise<void>
}

export const POINTER_KEY = "quenching.spec"
export const PENDING_KEY = "quenching.pending"
/** O marcador que `adopt-worktree` deixa no diretório git de uma worktree ligada. */
export const PRIMARY_MARKER = "quenching-primary"
const PRIMARY_REASON =
  "quenching: this session works in a linked worktree and this path is in the primary checkout, outside it. " +
  "Edit the same relative path inside the worktree; a deliberate write to the primary goes through `git -C`."
/** O id da ferramenta nativa, com ou sem o espaço de nomes (`opencode_`, `opencode.`). */
const WORKTREE_TOOL = /(?:^|[._])worktree_create$/
/** As ferramentas de edição, com ou sem o espaço de nomes: o `input` delas é o que o arquivo recebe. */
const EDIT_TOOL = /(?:^|[._])(?:edit|write|multiedit|patch|apply_patch)$/i
const WORKTREE_REFUSAL =
  "quenching: the native `worktree_create` makes a worktree outside the slot pool, with no lock, no `branch:` record and " +
  "no `worktreeSetup`. Take a slot with `/quenching-git branch` (`cq git worktree acquire`)."
const SURFACE = ["quenching/skills/", "quenching/references/", "quenching/assets/"]
const DEPLOYED = /\bcq\b[^\n;&|]*\bdeploy\b[^\n;&|]*--write\b/
const TESTED = /scripts\.toolchain\.test|verify_repo\.sh/
const PENDING_REASONS = {
  deploy: "a source of the deployed surface changed: run `python3 quenching/assets/bin/cq deploy --target . --write`",
  gate: "files changed since the last test run: run `python3 -m scripts.toolchain.test --affected`",
}

export interface GuardContext {
  readonly location: { readonly directory: string }
  readonly session: SessionSurface
  readonly permission: { readonly hook: HookRegistrar<{ evaluate: PermissionEvaluation }> }
  readonly shell: { readonly hook: HookRegistrar<{ "create.before": ShellCreate }> }
  readonly tool?: { readonly hook: HookRegistrar<{ "execute.before": ToolCall }> }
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
  evaluate(event: PermissionEvaluation): Promise<void> | void
  shell(event: ShellCreate): void
  /**
   * Recusa a ferramenta nativa `worktree_create` com `shared.git.worktreeGuard` (sem ela, só avisa) e
   * uma edição cujo conteúdo o `guard-edits` recusa.
   */
  tool(event: ToolCall): void
  /** Regrava o ponteiro da spec de uma sessão, como a compactação pede. */
  pointer(sessionID: string): Promise<void>
}

/** O núcleo dos hooks de permissão e de shell, sem registrar nada. */
export function guard(env: Env, base: string, limit: number = MAX_TIMEOUT_MS, host?: Host): Guard {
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

  // --- por sessão: o que se grava uma vez e o que muda com o trabalho ---------------------------

  const begun = new Set<string>()
  const owed = new Map<string, { deploy: boolean; gate: boolean }>()
  let primary: { value: string | null } | null = null

  /** O checkout primário que `adopt-worktree` registrou para esta worktree ligada, ou null. */
  const primaryOf = (): string | null => {
    if (primary === null) {
      const root = repository(env, base)
      const dir = root === null ? null : gitDir(env, root)
      const text = dir === null ? null : env.probe.read(join(dir, PRIMARY_MARKER))
      primary = { value: text?.trim() || null }
    }
    return primary.value
  }

  const pointerText = (): string | null => {
    const found = /^plan\/(\d+)(?:-.*)?$/.exec(currentBranch(env, base) ?? "")
    return found
      ? `quenching: this session is building spec ${found[1]} (branch plan/${found[1]}-…). ` +
        `Run \`cq specs status ${found[1]}\` to see its stage and next task before continuing.`
      : null
  }

  const writePointer = async (sessionID: string): Promise<void> => {
    if (!host) return
    const text = pointerText()
    if (text) await host.instruction(sessionID, POINTER_KEY, text)
  }

  const begin = async (sessionID: string): Promise<void> => {
    if (!host || begun.has(sessionID)) return
    begun.add(sessionID)
    const main = primaryOf()
    if (main) {
      await host.permissions(sessionID, [
        { action: "edit", resource: join(main, "**"), effect: "deny" },
        { action: "edit", resource: join(base, "**"), effect: "allow" },
      ])
    }
    await writePointer(sessionID)
  }

  const escapesToPrimary = (path: string): boolean => {
    const main = primaryOf()
    if (!main) return false
    const full = isAbsolute(path) ? resolve(path) : resolve(base, path)
    return inside(main, full) !== null && inside(base, full) === null
  }

  const track = async (sessionID: string, paths: string[], command: string | null): Promise<void> => {
    if (!host) return
    const state = owed.get(sessionID) ?? { deploy: false, gate: false }
    const before = `${state.deploy}${state.gate}`
    if (command) {
      if (DEPLOYED.test(command)) state.deploy = false
      if (TESTED.test(command)) state.gate = false
    }
    for (const path of paths) {
      const rel = inside(base, isAbsolute(path) ? path : resolve(base, path))
      if (rel === null) continue
      state.gate = true
      if (SURFACE.some((prefix) => rel.startsWith(prefix))) state.deploy = true
    }
    owed.set(sessionID, state)
    if (before === `${state.deploy}${state.gate}`) return
    const reasons = [state.deploy ? PENDING_REASONS.deploy : "", state.gate ? PENDING_REASONS.gate : ""].filter(Boolean)
    await host.instruction(sessionID, PENDING_KEY, reasons.length ? reasons.join("; ") : null)
  }

  return {
    pending,
    pointer: writePointer,
    evaluate(event) {
      const action = event.action.toLowerCase()
      let found: Found | null = null
      let command: string | null = null
      const edited: string[] = []
      if (SHELL_ACTIONS.has(action)) {
        command = commandOf(event)
        if (!command) return
        const cwd = directoryOf(event, base)
        found = merge(judgeShell(env, command, cwd), judgeCoauthor(env, command, cwd))
      } else if (EDIT_ACTIONS.has(action) && event.resources.length) {
        edited.push(...event.resources)
        found = judgeEdit(env, edited, directoryOf(event, base))
        if (edited.some(escapesToPrimary)) found.deny.push(PRIMARY_REASON)
      }
      if (!found) return
      const { decision, text } = verdict(found)
      if (decision === "deny") {
        event.effect = "deny"
        event.message = text
        return host ? begin(event.sessionID) : undefined
      }
      if (decision === "warn") note(event.sessionID, found.warn)
      if (!host) return
      return begin(event.sessionID).then(() => track(event.sessionID, edited, command))
    },
    tool(event) {
      if (WORKTREE_TOOL.test(event.tool)) {
        if (env.rules.at(base)?.git.worktreeGuard === true) throw new Error(WORKTREE_REFUSAL)
        note(event.sessionID, [`${WORKTREE_REFUSAL} (\`shared.git.worktreeGuard\` refuses it)`])
        return
      }
      if (!EDIT_TOOL.test(event.tool)) return
      const changes = changesOf(event.input)
      if (!changes.length) return
      const { decision, text } = verdict(judgeEditContent(env, changes, base))
      if (decision === "deny") throw new Error(text)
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

/** A superfície de sessão que o `register` usa além dos hooks de permissão e de shell. */
export interface SessionSurface {
  update(input: { sessionID: string; permissions: ReadonlyArray<{ action: string; resource: string; effect: "allow" | "deny" | "ask" }> }): Promise<unknown>
  instructions: { entry: { put(input: { sessionID: string; key: string; value: string }): Promise<unknown>; remove(input: { sessionID: string; key: string }): Promise<unknown> } }
  hook: HookRegistrar<{ compaction: { readonly sessionID: string } }>
}

const hostOf = (session: SessionSurface): Host => ({
  permissions: async (sessionID, permissions) => void (await session.update({ sessionID, permissions })),
  instruction: async (sessionID, key, value) =>
    void (await (value === null
      ? session.instructions.entry.remove({ sessionID, key })
      : session.instructions.entry.put({ sessionID, key, value }))),
})

/** Registra os hooks do guard no contexto do plugin. */
export async function register(ctx: GuardContext, env: Env, limit?: number): Promise<Guard> {
  const wired = guard(env, ctx.location.directory, limit, hostOf(ctx.session))
  await ctx.permission.hook("evaluate", (event) => wired.evaluate(event))
  await ctx.shell.hook("create.before", (event) => wired.shell(event))
  await ctx.tool?.hook("execute.before", (event) => wired.tool(event))
  await ctx.session.hook("compaction", (event) => wired.pointer(event.sessionID))
  return wired
}
