/** A entrada real do plugin: os hooks que o `register` instala, chamados na ordem em que o OpenCode os chama. */
import { register, type GuardContext, type PermissionEvaluation, type ToolCall } from "../src/guard.ts"
import type { Env } from "../src/judge.ts"

/** Um recurso por comando, sem `cd`, pipe nem agrupamento: o que o OpenCode põe no pedido de permissão. */
export const split = (command: string): string[] => {
  // a quoted text or the body of a quoted here-document is not split: to OpenCode, `bash -c 'a && b'` is one command
  const parts = command.match(/"\$\(cat <<-?[ \t]*'(\w+)'[\s\S]*?\n\1\n\)"|<<-?[ \t]*'(\w+)'[\s\S]*?\n\2(?![^\n])|'[^']*'|"(?:\\.|[^"\\])*"|\\[\s\S]|&&|\|\|?|[;()]|[^'"\\&|;()<]+|[\s\S]/g) ?? []
  const cut: string[] = [""]
  for (const part of parts) {
    if (/^(?:&&|\|\|?|[;()])$/.test(part)) cut.push("")
    else cut[cut.length - 1] += part
  }
  const pieces = cut.map((piece) => piece.trim()).filter((piece) => piece && !/^cd\s/.test(piece))
  return pieces.length ? pieces : [command]
}

export interface Answer {
  decision: "allow" | "deny"
  text: string
  /** Qual dos dois hooks recusou. */
  by?: "execute.before" | "evaluate"
}

export async function entry(env: Env, directory: string, session: Partial<GuardContext["session"]> = {}) {
  const hooks: Record<string, (event: unknown) => unknown> = {}
  const hook = async (name: unknown, callback: unknown) => void (hooks[String(name)] = callback as never)
  /** As entradas de instrução que o host recebeu, a não ser que `session` troque a superfície. */
  const entries = new Map<string, string>()
  const entry = {
    put: async ({ key, value }: { key: string; value: string }) => void entries.set(key, value),
    remove: async ({ key }: { key: string }) => void entries.delete(key),
  }
  const wired = await register({
    location: { directory }, permission: { hook }, shell: { hook }, tool: { hook },
    session: { get: async () => ({}), instructions: { entry }, hook, ...session },
  } as unknown as GuardContext, env)
  let calls = 0
  /** Só o pedido de permissão, como o de uma chamada que não passou por `execute.before`. */
  const permission = async (resources: string[], extra: Partial<PermissionEvaluation> = {}): Promise<Answer> => {
    const event: PermissionEvaluation = { sessionID: "ses_1", action: "shell", resources, effect: "allow", ...extra }
    await hooks.evaluate(event)
    return event.effect === "allow" ? { decision: "allow", text: "" } : { decision: "deny", text: event.message ?? "", by: "evaluate" }
  }
  /** Uma chamada de shell inteira: `execute.before` e, se ele deixa, o pedido de permissão com os recursos partidos. */
  const shell = async (command: string, options: { workdir?: string; resources?: string[]; codemode?: boolean; tool?: string } = {}): Promise<Answer> => {
    const messageID = `msg_${(calls += 1)}`
    const input = options.workdir === undefined ? { command } : { command, workdir: options.workdir }
    const call: ToolCall = { tool: options.tool ?? "shell", sessionID: "ses_1", messageID, codemode: options.codemode ?? false, input }
    try {
      await hooks["execute.before"](call)
    } catch (error) {
      return { decision: "deny", text: (error as Error).message, by: "execute.before" }
    }
    return permission(options.resources ?? split(command), { source: { type: "tool", messageID } })
  }
  return { wired, shell, permission, entries }
}
