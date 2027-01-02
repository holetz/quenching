import { execFileSync } from "node:child_process"
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs"
import { hostname, tmpdir } from "node:os"
import { dirname, join } from "node:path"
import { afterAll, afterEach, describe, expect, it, vi } from "vitest"
import {
  MAX_TIMEOUT_MS, PENDING_KEY, POINTER_KEY, PRIMARY_MARKER, WARN_KEY, WIDE_KEY, guard, register, type GuardContext, type Host,
  type PermissionEvaluation, type ShellCreate, type ToolCall,
} from "../src/guard.ts"
import { currentBranch, judgeParts, judgeShell, primaryOf, verdict } from "../src/judge.ts"
import { MAX_LINKS, disk, realPath, type Probe } from "../src/probe.ts"
import { RELATIVE, RulesReader } from "../src/rules.ts"
import { parts } from "../src/shell.ts"
import { entry } from "./entry.ts"

const GITHOOKS = join(".agents", "quenching", "assets", "githooks")
const scratch = mkdtempSync(join(tmpdir(), "guard-plugin-"))
const shipped = JSON.parse(readFileSync(join(new URL(".", import.meta.url).pathname, "..", "..", "..", RELATIVE), "utf-8"))
afterAll(() => rmSync(scratch, { recursive: true, force: true }))

function repo(name: string, options: { githooks?: boolean; config?: string; generated?: string[]; git?: Record<string, unknown>; scopes?: unknown } = {}): string {
  const root = join(scratch, name)
  mkdirSync(join(root, ".git"), { recursive: true })
  writeFileSync(join(root, ".git", "HEAD"), "ref: refs/heads/plan/7-x\n")
  writeFileSync(join(root, ".git", "config"), options.config ?? "[core]\n\tbare = false\n")
  mkdirSync(join(root, RELATIVE, ".."), { recursive: true })
  writeFileSync(join(root, RELATIVE), JSON.stringify({
    constants: { agents: "claude|copilot", noreply: "anthropic|openai", optOuts: ["QUENCHING_ALLOW_AGENT_COAUTHOR"], testDocs: [".md", ".mdx", ".txt", ".rst"] },
    edits: shipped.edits, git: options.git ?? {}, generated: { prefixes: [".agents/quenching/"], files: [".claude/rules/x.md"] },
    tests: { scopes: options.scopes ?? {} },
  }))
  if (options.githooks) mkdirSync(join(root, GITHOOKS), { recursive: true })
  return root
}

const environment = (probe: Probe = disk) => ({ probe, rules: new RulesReader(probe), env: {} })
const evaluation = (action: string, extra: Partial<PermissionEvaluation> = {}): PermissionEvaluation =>
  ({ sessionID: "ses_1", action, resources: [], effect: "allow", ...extra })

describe("o worker de uma spec", () => {
  const call = (agent: string | undefined, command: string): ToolCall =>
    ({ tool: "shell", sessionID: "ses_w", agent, input: { command } })

  it("não roda reset, clean nem um stash que escreve", () => {
    const wired = guard(environment(), repo("worker"))
    for (const command of ["git add x; git reset -q", "sh -c 'git clean -fd'", "git stash", "git stash pop"]) {
      expect(() => wired.tool(call("quenching-spec-runner", command)), command).toThrow(/spec worker/)
    }
    for (const command of ["git stash list", "git status"]) {
      expect(() => wired.tool(call("quenching-spec-runner", command)), command).not.toThrow()
    }
  })

  it("não recusa a sessão que não se diz worker", () => {
    const wired = guard(environment(), repo("not-worker"))
    for (const agent of [undefined, "build", "quenching-spec-verifier"]) {
      expect(() => wired.tool(call(agent, "git reset -q")), String(agent)).not.toThrow()
    }
  })
})

describe("a negação via permissão", () => {
  it("nega um push forçado com a mensagem da regra", () => {
    const root = repo("deny-push")
    const event = evaluation("bash", { metadata: { command: "git push --force origin x", cwd: root } })
    guard(environment(), root).evaluate(event)
    expect(event.effect).toBe("deny")
    expect(event.message).toContain("--force-with-lease")
  })

  it("nega o que pediria confirmação, nomeando o fluxo e a chamada", () => {
    const root = repo("deny-consent")
    for (const [command, call] of [["git push origin x", "/quenching-git push"], ["sh -c 'git branch -D x'", "/quenching-git cleanup"]]) {
      const event = evaluation("bash", { metadata: { command, cwd: root } })
      guard(environment(), root).evaluate(event)
      expect(event.effect, command).toBe("deny")
      for (const text of ["/quenching-git", call, "own terminal"]) expect(event.message).toContain(text)
    }
  })

  it("nega co-autoria de agente numa mensagem de commit", () => {
    const root = repo("deny-coauthor")
    const event = evaluation("bash", {
      metadata: { command: 'git commit -m "x" -m "Co-Authored-By: Claude <noreply@anthropic.com>"', cwd: root },
    })
    guard(environment(), root).evaluate(event)
    expect(event.effect).toBe("deny")
    expect(event.message).toContain("co-authorship")
  })

  it("deixa passar um comando comum e entrega o aviso de um merge cru", async () => {
    const root = repo("warn")
    const { host, entries } = recorder()
    const wired = guard(environment(), root, undefined, host)
    const plain = evaluation("bash", { metadata: { command: "ls -la", cwd: root } })
    wired.evaluate(plain)
    expect(plain.effect).toBe("allow")
    const merge = evaluation("bash", { metadata: { command: "gh pr merge 5 --squash", cwd: root } })
    await wired.evaluate(merge)
    expect(merge.effect).toBe("allow")
    expect(entries.get(WARN_KEY)).toContain("cq git pr merge")
  })

  it("nega a edição de um arquivo gerado e libera o resto", () => {
    const root = repo("edit")
    const wired = guard(environment(), root)
    const generated = evaluation("edit", { resources: [join(root, ".agents/quenching/x.md")] })
    wired.evaluate(generated)
    expect(generated.effect).toBe("deny")
    expect(generated.message).toContain("cq deploy --write")
    const source = evaluation("edit", { resources: [join(root, "quenching", "skills", "a.md")] })
    wired.evaluate(source)
    expect(source.effect).toBe("allow")
  })

  it("ignora ações que não são de shell nem de edição", () => {
    const event = evaluation("read", { resources: ["/etc/passwd"] })
    guard(environment(), "/x").evaluate(event)
    expect(event.effect).toBe("allow")
  })

  it("o comando sem casamento não toca o disco", () => {
    const touches: string[] = []
    const probe: Probe = {
      read: (p) => (touches.push(p), null), stamp: (p) => (touches.push(p), null),
      exists: (p) => (touches.push(p), false), isFile: (p) => (touches.push(p), false),
    }
    const event = evaluation("bash", { metadata: { command: "npm test", cwd: "/w/r" } })
    guard(environment(probe), "/w/r").evaluate(event)
    expect(event.effect).toBe("allow")
    expect(touches).toEqual([])
  })
})

describe("a shell", () => {
  const shell = (cwd: string, extra: Partial<ShellCreate> = {}): ShellCreate =>
    ({ command: "git status", cwd, timeout: 1000, env: {}, ...extra })

  it("não injeta core.hooksPath quando o repositório envia git hooks e o clone não os ativou", () => {
    const root = repo("hooks-off", { githooks: true })
    const event = shell(root)
    guard(environment(), root).shell(event)
    expect(event.env).toEqual({})
  })

  it("deixa intactas as variáveis GIT_CONFIG que já existem", () => {
    const root = repo("hooks-append", { githooks: true })
    const event = shell(root, { env: { GIT_CONFIG_COUNT: "2" } })
    guard(environment(), root).shell(event)
    expect(event.env).toEqual({ GIT_CONFIG_COUNT: "2" })
  })

  it("não injeta com o hooksPath ativado pelo clone, sem git hooks enviados ou fora de um repositório", () => {
    const active = repo("hooks-on", { githooks: true, config: "[core]\n\thooksPath = .agents/quenching/assets/githooks\n" })
    const none = repo("hooks-none")
    for (const dir of [active, none, join(scratch, "nowhere")]) {
      const event = shell(dir)
      guard(environment(), dir).shell(event)
      expect(event.env.GIT_CONFIG_COUNT).toBeUndefined()
    }
  })

  it("limita o timeout", () => {
    const wired = guard(environment(), "/x", 5000)
    const long = shell("/x", { timeout: 99_000 })
    wired.shell(long)
    expect(long.timeout).toBe(5000)
    const unbounded = shell("/x", { timeout: 0 })
    wired.shell(unbounded)
    expect(unbounded.timeout).toBe(5000)
    const short = shell("/x", { timeout: 1000 })
    wired.shell(short)
    expect(short.timeout).toBe(1000)
    const standard = shell("/x", { timeout: MAX_TIMEOUT_MS + 1 })
    guard(environment(), "/x").shell(standard)
    expect(standard.timeout).toBe(MAX_TIMEOUT_MS)
  })

  it("a shell não toca o disco para decidir sobre git hooks", () => {
    const root = repo("hooks-cache", { githooks: true })
    const touches: string[] = []
    const probe: Probe = {
      read: (p) => (touches.push(p), disk.read(p)), stamp: (p) => disk.stamp(p),
      exists: (p) => (touches.push(p), disk.exists(p)), isFile: (p) => disk.isFile(p),
    }
    const wired = guard(environment(probe), root)
    wired.shell(shell(root))
    wired.shell(shell(root))
    expect(touches).toEqual([])
  })
})

/** `directory` é o diretório da sessão que o host responde; `sessions` troca a resposta por sessão. */
function recorder(directory?: string, sessions?: Host["session"]): { host: Host; entries: Map<string, string> } {
  const entries = new Map<string, string>()
  return {
    entries,
    host: {
      session: sessions ?? (async () => ({ directory })),
      instruction: async (_sessionID, key, value) => void (value === null ? entries.delete(key) : entries.set(key, value)),
    },
  }
}

describe("a sessão", () => {
  it("nega a edição no checkout primário numa worktree adotada e deixa a própria worktree", async () => {
    const primary = repo("primary")
    const worktree = repo("worktree")
    writeFileSync(join(worktree, ".git", PRIMARY_MARKER), primary + "\n")
    const wired = guard(environment(), worktree)
    const outside = evaluation("edit", { resources: [join(primary, "src/a.ts")] })
    await wired.evaluate(outside)
    expect(outside.effect).toBe("deny")
    expect(outside.message).toContain("primary checkout")
    const own = evaluation("edit", { resources: [join(worktree, "src/a.ts")] })
    await wired.evaluate(own)
    expect(own.effect).toBe("allow")
  })

  it("numa worktree dentro do primário, com a instância num subdiretório, a raiz dela continua editável", async () => {
    const primary = repo("nest-primary")
    const worktree = repo(join("nest-primary", ".claude", "worktrees", "w"))
    writeFileSync(join(worktree, ".git", PRIMARY_MARKER), primary + "\n")
    mkdirSync(join(worktree, "sub"))
    const wired = guard(environment(), join(worktree, "sub"))
    const own = evaluation("edit", { resources: [join(worktree, "a.ts")] })
    await wired.evaluate(own)
    expect(own.effect).toBe("allow")
  })

  // O caminho da chamada de ferramenta: o plugin registrado e o hook de permissão que o OpenCode invoca,
  // com `session.update` de pé para mostrar que nenhuma regra de sessão é gravada.
  it("pelo hook registrado, numa worktree do git: nega o fonte do primário, deixa a área, sem regra de sessão", async () => {
    const primary = join(scratch, "tool-primary")
    const slot = join(scratch, "tool-primary-slot-1")
    mkdirSync(primary, { recursive: true })
    const git = (...args: string[]) =>
      execFileSync("git", ["-C", primary, "-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { encoding: "utf-8", stdio: "pipe" })
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "init")
    git("worktree", "add", "-q", "-b", "fix/7-x", slot)
    writeFileSync(join(primary, ".git", "worktrees", "tool-primary-slot-1", PRIMARY_MARKER), primary + "\n")
    let evaluate: (event: PermissionEvaluation) => unknown = () => {}
    const update = vi.fn()
    const quiet = async () => undefined
    const session = { get: async () => ({ location: { directory: slot } }), update, instructions: { entry: { put: quiet, remove: quiet } }, hook: quiet }
    await register({
      location: { directory: slot },
      permission: { hook: async (_name: unknown, callback: typeof evaluate) => void (evaluate = callback) },
      shell: { hook: quiet }, tool: { hook: quiet }, session,
    } as unknown as GuardContext, environment())
    const effect = async (path: string) => {
      const event = evaluation("edit", { resources: [path] })
      await evaluate(event)
      return event.effect
    }
    expect(await effect(join(primary, "src", "a.ts"))).toBe("deny")
    expect(await effect(join(primary, ".quenching", "h.md"))).toBe("allow")
    expect(await effect(join(slot, "src", "a.ts"))).toBe("allow")
    expect(update).not.toHaveBeenCalled()
  })

  describe("a área de trabalho do principal", () => {
    const adopted = (name: string, workArea?: string) => {
      const primary = repo(`${name}-primary`)
      const worktree = repo(`${name}-worktree`)
      writeFileSync(join(worktree, ".git", PRIMARY_MARKER), primary + "\n")
      if (workArea !== undefined) {
        mkdirSync(join(primary, ".agents"), { recursive: true })
        writeFileSync(join(primary, ".agents", "quenching.json"), JSON.stringify({ shared: { workArea } }))
      }
      const wired = guard(environment(), worktree)
      const effect = async (path: string) => {
        const event = evaluation("edit", { resources: [path] })
        await wired.evaluate(event)
        return event
      }
      return { primary, worktree, effect }
    }

    it("a legada passa; o resto do principal e um `..` que sai dela são negados", async () => {
      const { primary, effect } = adopted("area-legacy")
      expect((await effect(join(primary, ".quenching", "handoff", "h.md"))).effect).toBe("allow")
      const other = await effect(join(primary, "a.ts"))
      expect(other.effect).toBe("deny")
      expect(other.message).toContain("work area")
      expect((await effect(join(primary, ".quenching", "..", "a.ts"))).effect).toBe("deny")
    })

    it("a declarada passa e a legada deixa de passar", async () => {
      const { primary, effect } = adopted("area-declared", ".tmp")
      expect((await effect(join(primary, ".tmp", "handoffs", "h.md"))).effect).toBe("allow")
      expect((await effect(join(primary, ".quenching", "h.md"))).effect).toBe("deny")
    })

    it("a declarada ligada ao depósito compartilhado passa", async () => {
      const { primary, effect } = adopted("area-linked", ".tmp")
      const store = join(scratch, "area-linked-store")
      mkdirSync(store, { recursive: true })
      symlinkSync(store, join(primary, ".tmp"), "dir")
      expect((await effect(join(primary, ".tmp", "handoffs", "h.md"))).effect).toBe("allow")
    })

    it("uma declaração inválida cai na legada", async () => {
      const { primary, effect } = adopted("area-invalid", "../fora")
      expect((await effect(join(primary, ".quenching", "h.md"))).effect).toBe("allow")
      expect((await effect(join(primary, "a.ts"))).effect).toBe("deny")
    })

    it("um link dentro da área que sai dela é negado", async () => {
      const { primary, effect } = adopted("area-link-out")
      mkdirSync(join(primary, ".quenching"), { recursive: true })
      symlinkSync(primary, join(primary, ".quenching", "out"), "dir")
      expect((await effect(join(primary, ".quenching", "out", "a.ts"))).effect).toBe("deny")
    })

    it("um checkout aninhado na área não faz parte dela", async () => {
      const { primary, effect } = adopted("area-nested")
      mkdirSync(join(primary, ".quenching", "wt"), { recursive: true })
      writeFileSync(join(primary, ".quenching", "wt", ".git"), "gitdir: elsewhere\n")
      expect((await effect(join(primary, ".quenching", "wt", "a.ts"))).effect).toBe("deny")
    })
  })

  it("nega o git clean com -f duas vezes só quando há vaga dentro do principal", async () => {
    const primary = repo("clean-inside")
    const run = async (command: string): Promise<string> => {
      const event = evaluation("bash", { resources: [command] })
      await guard(environment(), primary).evaluate(event)
      return event.effect
    }
    expect(await run("git clean -ffdx")).toBe("allow")
    mkdirSync(join(primary, ".worktrees", "clean-inside-slot-1"), { recursive: true })
    expect(await run("git clean -ffdx")).toBe("deny")
    expect(await run("git clean -fdx")).toBe("allow")
    expect(await run("git clean -ffdxn")).toBe("allow")

    // O principal alcançado por um link é o mesmo principal, como no `guard-shell.py`.
    const link = join(dirname(primary), "clean-inside-link")
    symlinkSync(primary, link)
    const event = evaluation("bash", { resources: ["git clean -ffdx"] })
    await guard(environment(), link).evaluate(event)
    expect(event.effect).toBe("deny")
  })

  it.runIf(process.platform !== "win32" && process.getuid?.() !== 0)("nega o git clean -ff quando não há como listar as vagas", async () => {
    const primary = repo("clean-unlisted")
    mkdirSync(join(primary, ".worktrees"))
    chmodSync(join(primary, ".worktrees"), 0)
    const event = evaluation("bash", { resources: ["git clean -ffdx"] })
    await guard(environment(), primary).evaluate(event)
    chmodSync(join(primary, ".worktrees"), 0o755)
    expect(event.effect).toBe("deny")
  })

  describe("a sessão dona de uma vaga", () => {
    const lock = (primary: string, session: string, host: string = hostname(), name = "slot-1") => {
      const dir = join(primary, ".git", "worktrees", name)
      mkdirSync(dir, { recursive: true })
      writeFileSync(join(dir, "locked"), `quenching: 2425 · ${session} · ${host} · 2026-12-12T00:00:00Z`)
    }

    it("é negada no principal, sem marcador, e passa na própria vaga", async () => {
      const primary = repo("holder-primary")
      const slot = repo("holder-slot")
      lock(primary, "ses_1")
      const wired = guard(environment(), primary)
      const outside = evaluation("edit", { resources: [join(primary, "src/a.ts")] })
      await wired.evaluate(outside)
      expect(outside.effect).toBe("deny")
      expect(outside.message).toContain("primary checkout")
      const own = evaluation("edit", { resources: [join(slot, "src/a.ts")] })
      await wired.evaluate(own)
      expect(own.effect).toBe("allow")
      const area = evaluation("edit", { resources: [join(primary, ".quenching", "h.md")] })
      await wired.evaluate(area)
      expect(area.effect).toBe("allow")
    })

    it("a vaga dentro do principal é gravável pela sessão dela, e a vizinha e o principal não", async () => {
      const primary = repo("holder-inside")
      const [own, other] = [1, 2].map((n) => {
        const slot = join(primary, ".worktrees", `holder-inside-slot-${n}`)
        const gitdir = join(primary, ".git", "worktrees", `inside-${n}`)
        mkdirSync(gitdir, { recursive: true })
        writeFileSync(join(gitdir, "quenching-primary"), primary)
        mkdirSync(slot, { recursive: true })
        writeFileSync(join(slot, ".git"), `gitdir: ${gitdir}\n`)
        return slot
      })
      const wired = guard(environment(), own)
      for (const [path, effect] of [
        [join(own, "src/a.ts"), "allow"],
        [join(other, "src/a.ts"), "deny"],
        [join(primary, "src/a.ts"), "deny"],
      ]) {
        const event = evaluation("edit", { resources: [path] })
        await wired.evaluate(event)
        expect(event.effect, path).toBe(effect)
      }
    })

    it("decide por sessionID: outra sessão, travas de outro host e pool livre continuam editando", async () => {
      const primary = repo("holder-others")
      lock(primary, "ses_1", "elsewhere", "slot-1")
      lock(primary, "ses_2", hostname(), "slot-2")
      mkdirSync(join(primary, ".git", "worktrees", "slot-3"), { recursive: true })
      writeFileSync(join(primary, ".git", "worktrees", "slot-3", "locked"), "quenching: available")
      const wired = guard(environment(), primary)
      const event = evaluation("edit", { resources: [join(primary, "a.ts")] })
      await wired.evaluate(event)
      expect(event.effect).toBe("allow")
    })

    it("um subagent que pega a vaga depois do início passa a ser barrado, na mesma instância", async () => {
      const primary = repo("holder-late")
      let clock = 0
      const wired = guard(environment(), primary, undefined, undefined, () => clock)
      const before = evaluation("edit", { resources: [join(primary, "a.ts")] })
      await wired.evaluate(before)
      expect(before.effect).toBe("allow")
      lock(primary, "ses_1")
      clock = 10_000
      const after = evaluation("edit", { resources: [join(primary, "a.ts")] })
      await wired.evaluate(after)
      expect(after.effect).toBe("deny")
      const other = evaluation("edit", { sessionID: "ses_9", resources: [join(primary, "a.ts")] })
      await wired.evaluate(other)
      expect(other.effect).toBe("allow")
    })
  })

  it("sem o marcador não há regra de checkout primário", async () => {
    const root = repo("no-marker")
    const wired = guard(environment(), root)
    const event = evaluation("edit", { resources: [join(root, "a.ts")] })
    await wired.evaluate(event)
    expect(event.effect).toBe("allow")
  })

  it("grava o ponteiro da spec pela branch de trabalho e o regrava na compactação", async () => {
    const root = repo("pointer")
    const { host, entries } = recorder(root)
    const wired = guard(environment(), root, undefined, host)
    await wired.evaluate(evaluation("bash", { metadata: { command: "git status", cwd: root } }))
    expect(entries.get(POINTER_KEY)).toContain("spec 7")
    entries.clear()
    await wired.pointer("ses_1")
    expect(entries.get(POINTER_KEY)).toContain("cq specs status 7")
  })

  it("lê a spec de uma branch tipada", async () => {
    const root = repo("typed-pointer")
    writeFileSync(join(root, ".git", "HEAD"), "ref: refs/heads/feat/12-x\n")
    const { host, entries } = recorder(root)
    await guard(environment(), root, undefined, host).evaluate(evaluation("bash", { metadata: { command: "git status", cwd: root } }))
    expect(entries.get(POINTER_KEY)).toContain("spec 12 (branch feat/12-…)")
  })

  it("não grava ponteiro fora de uma branch de spec", async () => {
    const root = repo("no-pointer")
    writeFileSync(join(root, ".git", "HEAD"), "ref: refs/heads/develop\n")
    const { host, entries } = recorder(root)
    await guard(environment(), root, undefined, host).evaluate(evaluation("bash", { metadata: { command: "git status", cwd: root } }))
    expect(entries.has(POINTER_KEY)).toBe(false)
  })

  it("tira o ponteiro do diretório da sessão e não o grava numa sessão filha nem numa desconhecida", async () => {
    // O primário está na branch de outra spec; a worktree ligada é a do próprio worker.
    const primary = repo("two-primary")
    writeFileSync(join(primary, ".git", "HEAD"), "ref: refs/heads/perf/2919-other\n")
    const linked = join(scratch, "two-linked")
    const gitdir = join(primary, ".git", "worktrees", "two-linked")
    mkdirSync(gitdir, { recursive: true })
    mkdirSync(linked)
    writeFileSync(join(gitdir, "HEAD"), "ref: refs/heads/fix/2915-own\n")
    writeFileSync(join(linked, ".git"), `gitdir: ${gitdir}\n`)
    const sessions: Record<string, { parentID?: string; directory?: string }> = {
      ses_main: { directory: primary },
      ses_linked: { directory: linked },
      ses_child: { directory: primary, parentID: "ses_main" },
      ses_child_linked: { directory: linked, parentID: "ses_main" },
      ses_nowhere: {},
    }
    const written = new Map<string, string>()
    const { host } = recorder(undefined, async (id) => {
      if (id === "ses_broken") throw new Error("session.get")
      return sessions[id] ?? null
    })
    const wired = guard(environment(), primary, undefined, {
      ...host, instruction: async (id, key, value) => void (key === POINTER_KEY && value && written.set(id, value)),
    })
    for (const sessionID of [...Object.keys(sessions), "ses_unknown", "ses_broken"]) {
      const event = evaluation("bash", { sessionID, metadata: { command: "git status", cwd: primary } })
      await wired.evaluate(event)
      expect(event.effect, sessionID).toBe("allow")
      await wired.pointer(sessionID)
    }
    expect([...written.keys()]).toEqual(["ses_main", "ses_linked"])
    expect(written.get("ses_main")).toContain("spec 2919")
    expect(written.get("ses_linked")).toContain("spec 2915")
  })

  describe("o ponteiro não segura uma decisão", () => {
    const status = (root: string) => evaluation("bash", { metadata: { command: "git status", cwd: root } })

    it("desiste em até um segundo de uma sessão que não responde, sem gravar quando ela chega tarde", async () => {
      vi.useFakeTimers()
      try {
        const root = repo("slow-session")
        let answer: (facts: { directory: string }) => void = () => {}
        const { host, entries } = recorder(undefined, () => new Promise((done) => (answer = done)))
        const wired = guard(environment(), root, undefined, host)
        const settled: string[] = []
        void Promise.resolve(wired.evaluate(status(root))).then(() => settled.push("evaluate"))
        void wired.pointer("ses_2").then(() => settled.push("compaction"))
        await vi.advanceTimersByTimeAsync(1_000)
        expect(settled.sort()).toEqual(["compaction", "evaluate"])
        answer({ directory: root })
        await vi.advanceTimersByTimeAsync(1_000)
        expect(entries.has(POINTER_KEY)).toBe(false)
      } finally {
        vi.useRealTimers()
      }
    })

    it("trata um diretório que não é texto como desconhecido", async () => {
      const root = repo("odd-directory")
      const { host, entries } = recorder(undefined, async () => ({ directory: 7 as unknown as string }))
      const wired = guard(environment(), root, undefined, host)
      const event = status(root)
      await wired.evaluate(event)
      await wired.pointer("ses_1")
      expect(event.effect).toBe("allow")
      expect(entries.has(POINTER_KEY)).toBe(false)
    })

    it("remove o ponteiro de uma sessão que saiu da branch da spec", async () => {
      const root = repo("moved-on")
      const { host, entries } = recorder(root)
      const wired = guard(environment(), root, undefined, host)
      for (const head of ["0123456789012345678901234567890123456789", "ref: refs/heads/develop"]) {
        writeFileSync(join(root, ".git", "HEAD"), "ref: refs/heads/plan/7-x\n")
        await wired.pointer("ses_1")
        expect(entries.has(POINTER_KEY)).toBe(true)
        writeFileSync(join(root, ".git", "HEAD"), head + "\n")
        await wired.pointer("ses_1")
        expect(entries.has(POINTER_KEY), head).toBe(false)
      }
    })
  })

  it("lembra o deploy só do runtime que ele copia", async () => {
    const edits: [string, boolean][] = [
      ["bin/quenching/specs/commands/task.py", false],
      ["bin/quenching/common/leak.py", false],
      ["bin/quenching/common/leak_patterns.py", true],
      ["bin/quenching/deploy/tree.py", true],
      ["hooks/a.py", true],
    ]
    for (const [path, reminds] of edits) {
      const root = repo("pending-runtime", {})
      const { host, entries } = recorder()
      const wired = guard(environment(), root, undefined, host)
      await wired.evaluate(evaluation("edit", { resources: [join(root, "quenching", "assets", ...path.split("/"))] }))
      expect(entries.get(PENDING_KEY)?.includes("cq deploy") ?? false, path).toBe(reminds)
    }
  })

  it("lembra o deploy e o gate pendentes e os limpa quando rodam", async () => {
    const root = repo("pending", { scopes: { ci: "bash scripts/verify_repo.sh" } })
    const { host, entries } = recorder()
    const wired = guard(environment(), root, undefined, host)
    await wired.evaluate(evaluation("edit", { resources: [join(root, "quenching", "assets", "a.py")] }))
    expect(entries.get(PENDING_KEY)).toContain("cq deploy --target . --write")
    expect(entries.get(PENDING_KEY)).toContain("run `bash scripts/verify_repo.sh`")
    await wired.evaluate(evaluation("bash", { metadata: { command: "python3 quenching/assets/bin/cq deploy --target . --write", cwd: root } }))
    expect(entries.get(PENDING_KEY)).not.toContain("cq deploy")
    await wired.evaluate(evaluation("bash", { metadata: { command: "bash scripts/verify_repo.sh", cwd: root } }))
    expect(entries.has(PENDING_KEY)).toBe(false)
  })

  /** Uma edição num alvo com os escopos `scopes`, e os comandos rodados depois dela. */
  const edited = async (name: string, scopes: unknown, file = join("src", "a.ts"), git?: Record<string, unknown>) => {
    const root = repo(name, { scopes, git })
    const { host, entries } = recorder()
    const wired = guard(environment(), root, undefined, host)
    await wired.evaluate(evaluation("edit", { resources: [join(root, file)] }))
    const run = (command: string) => wired.evaluate(evaluation("bash", { metadata: { command, cwd: root } }))
    return { entries, run, wired }
  }

  it("limpa o teste pendente com o comando declarado em `proof.cost.scopes`", async () => {
    const scopes = { task: "npm test", ci: "make  check" }
    for (const [index, command] of ["npm test", "cd app && npm test -- a", "sh -c 'make check'", "npm test>log", "npm test<input"].entries()) {
      const { entries, run } = await edited(`scopes-${index}`, scopes)
      expect(entries.get(PENDING_KEY)).toContain("run `npm test`")
      for (const other of ["npm testx", "npm test:unit", "make checks", "ls"]) await run(other)
      expect(entries.has(PENDING_KEY), command).toBe(true)
      await run(command)
      expect(entries.has(PENDING_KEY), command).toBe(false)
    }
  })

  it("limpa o teste pendente com um escopo que tem o lugar do alvo", async () => {
    const cases: Array<[string, string[], string[]]> = [
      ["npm test -- <path>", ["npm test -- a.test.ts", "cd app && npm  test -- 'a b.test.ts' -u"],
        ["npm test", "npm test -- ", "npm test -- && ls", "sh -c 'npm test -- '", "xnpm test -- a"]],
      ["pytest tests/{módulo}.py -q", ["pytest tests/a.py -q", "sh -c 'pytest tests/a.py -q'"],
        ["pytest tests/", "pytest", "pytest tests/a.py", "pytest tests/a.py -qx"]],
      ["pytest {target}", ["pytest a.py", "pytest \"a b.py\""], ["pytest --version", "pytest '-x'", "pytest -q"]],
      ["cd {pkg} && npm test", ["cd app && npm test"], ["cd x", "cd x && ls", "cd - && npm test"]],
      ["run <a> then <b>", ["run x then y"], ["run x then", "run x then -y"]],
      // Nenhum destes é um lugar: o escopo inteiro continua sendo comparado.
      ["run ${VAR}", ["run ${VAR}"], ["run a"]],
      ["awk '{print $1}'", ["awk '{print $1}'"], ["awk 'x"]],
      ["pytest tests/{unit,int}", ["pytest tests/{unit,int}"], ["pytest tests/a"]],
      ["cmd < in > out", ["cmd < in > out"], ["cmd a"]],
    ]
    for (const [index, [task, clears, keeps]] of cases.entries()) {
      for (const [position, command] of clears.entries()) {
        const { entries, run } = await edited(`slot-${index}-${position}`, { task })
        for (const other of keeps) await run(other)
        expect(entries.has(PENDING_KEY), `${task}: ${keeps}`).toBe(true)
        await run(command)
        expect(entries.has(PENDING_KEY), `${task}: ${command}`).toBe(false)
      }
    }
  })

  describe("options around the slot of a declared scope", () => {
    const forms: Array<[string, string, boolean]> = [
      ["pytest {target}", "pytest -q tests/x.py", true],
      ["pytest {target}", "pytest -x -q tests", true],
      ["pytest {target}", "pytest --version", false],
      ["pytest {target}", "pytest -q", false],
      ["pytest {target}", "pytest --version 2>&1", false],
      ["pytest {target}", "pytest -k name", true], // accepted: the value of an option reads as the target
      ["pytest tests/{module}.py -q", "pytest tests/a.py -v -q", true],
      ["pytest tests/{module}.py -q", "pytest tests/a.py -v", false],
      ["cd {pkg} && npm test", "cd x", false],
      ["npm test -- <path>", "npm test -- --coverage a.test.ts", true],
      ["python -m unittest <module>", "python -m unittest -v tests.test_a", true],
      ["go test {package}", "go test -v ./pkg/...", true],
    ]
    for (const [index, [task, command, clears]] of forms.entries()) {
      it(`${command} ${clears ? "clears" : "keeps"} the reminder of ${task}`, async () => {
        const { entries, run } = await edited(`option-${index}`, { task })
        await run(command)
        expect(entries.has(PENDING_KEY)).toBe(!clears)
      })
    }
  })

  it("the scopes this repository declares still clear the pending test", async () => {
    const declared = readFileSync(join(import.meta.dirname, "../../../.agents/quenching.json"), "utf8")
    const scopes = JSON.parse(declared).proof.cost.scopes
    const commands = [
      "python3 -m scripts.toolchain.test --affected",
      "python3 -m scripts.toolchain.test quenching/tests/test_proof.py",
      "QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh",
      "bash scripts/verify_repo.sh",
    ]
    for (const [index, command] of commands.entries()) {
      const { entries, run } = await edited(`declared-${index}`, scopes)
      expect(entries.has(PENDING_KEY)).toBe(true)
      await run(command)
      expect(entries.has(PENDING_KEY), command).toBe(false)
    }
  })

  it("não marca teste pendente sem escopo declarado, haja ou não um gate no checkout", async () => {
    for (const [index, scopes] of [{}, "npm test", ["npm test"], { task: 7 }].entries()) {
      const { entries } = await edited(`no-gate-${index}`, scopes)
      expect(entries.has(PENDING_KEY), JSON.stringify(scopes)).toBe(false)
    }
    const root = repo("gate-on-disk")
    mkdirSync(join(root, "scripts"), { recursive: true })
    writeFileSync(join(root, "scripts", "verify_repo.sh"), "")
    const { host, entries } = recorder()
    await guard(environment(), root, undefined, host).evaluate(evaluation("edit", { resources: [join(root, "a.ts")] }))
    expect(entries.has(PENDING_KEY)).toBe(false)
  })

  it("só código deixa o teste pendente: documentação não, salvo se os globs declarados disserem", async () => {
    const scopes = { ci: "npm test" }
    expect((await edited("docs-edit", scopes, "README.md")).entries.has(PENDING_KEY)).toBe(false)
    expect((await edited("work-area", scopes, join(".quenching", "a.py"))).entries.has(PENDING_KEY)).toBe(false)
    const git = { testRequired: { code: ["skills/**/*.md"], tests: ["tests/**"] } }
    expect((await edited("glob-out", scopes, join("src", "a.py"), git)).entries.has(PENDING_KEY)).toBe(false)
    expect((await edited("glob-in", scopes, join("skills", "a", "SKILL.md"), git)).entries.has(PENDING_KEY)).toBe(true)
  })

  it("avisa a rodada mais larga que a task sem negar, e retira o aviso na rodada seguinte", async () => {
    const { entries, run } = await edited("wide", { task: "npm test -- <path>", ci: "npm test" })
    await run("npm test -- a")
    expect(entries.has(WIDE_KEY)).toBe(false)
    const event = evaluation("bash", { metadata: { command: "npm test", cwd: join(scratch, "wide") } })
    const { host, entries: seen } = recorder()
    await guard(environment(), join(scratch, "wide"), undefined, host).evaluate(event)
    expect(event.effect).toBe("allow")
    expect(seen.get(WIDE_KEY)).toContain("wider than one task")
    await run("npm test")
    expect(entries.get(WIDE_KEY)).toContain("wider than one task")
    await run("npm test -- a")
    expect(entries.has(WIDE_KEY)).toBe(false)
  })
})

describe("o ponteiro `gitdir:`", () => {
  /** Um checkout cujo `.git` é um arquivo com `pointer`; `files` escreve o que ele aponta. */
  const pointed = (name: string, pointer: (gitdir: string) => string, files: Record<string, string> = {}) => {
    const root = join(scratch, `ptr-${name}`)
    const gitdir = join(scratch, `ptr-${name} git`)
    mkdirSync(root, { recursive: true })
    for (const [rel, content] of Object.entries(files)) {
      mkdirSync(join(gitdir, rel, ".."), { recursive: true })
      writeFileSync(join(gitdir, rel), content)
    }
    writeFileSync(join(root, ".git"), pointer(gitdir))
    return root
  }
  const head = { HEAD: "ref: refs/heads/fix/2926-own\n" }

  it("lê a branch do caminho absoluto ou relativo, com LF, CRLF, sem quebra e com espaço", () => {
    for (const [name, pointer] of [
      ["lf", (dir: string) => `gitdir: ${dir}\n`], ["crlf", (dir: string) => `gitdir: ${dir}\r\n`],
      ["bare", (dir: string) => `gitdir: ${dir}`], ["rel", () => "gitdir: ../ptr-rel git\n"],
    ] as const) {
      expect(currentBranch(environment(), pointed(name, pointer, head)), name).toBe("fix/2926-own")
    }
  })

  it("não lê branch nem primário de um gitdir removido", () => {
    const root = pointed("gone", (dir) => `gitdir: ${dir}\n`)
    expect(currentBranch(environment(), root)).toBeNull()
    expect(primaryOf(environment(), root)).toBeNull()
  })

  it("um submódulo lê a própria branch e não é worktree ligada", () => {
    const root = pointed("submodule", (dir) => `gitdir: ${dir}/modules/sub\n`, { ...head, "modules/sub/HEAD": head.HEAD })
    expect(currentBranch(environment(), root)).toBe("fix/2926-own")
    expect(primaryOf(environment(), root)).toBeNull()
  })

  it("um diretório git separado está no próprio primário", () => {
    const root = pointed("separate", (dir) => `gitdir: ${dir}\n`, head)
    expect(primaryOf(environment(), root)).toBe(root)
  })

  it("segue um `commondir` absoluto ou relativo até o primário", () => {
    const primary = repo("ptr-common")
    for (const [name, shared] of [["abs", join(primary, ".git")], ["rel-common", "../ptr-common/.git"]]) {
      const root = pointed(name, (dir) => `gitdir: ${dir}\n`, { ...head, commondir: shared + "\n" })
      expect(primaryOf(environment(), root), name).toBe(primary)
    }
  })
})

describe("o caminho real", () => {
  const python = ["python3", "python"].find((name) => {
    try {
      execFileSync(name, ["-c", "pass"], { stdio: "pipe" })
      return true
    } catch {
      return false
    }
  })

  it.skipIf(!python)("resolve como o `os.path.realpath` do Python centenas de arranjos de links", () => {
    let state = 2926
    const pick = (size: number) => (state = (Math.imul(state, 48271) >>> 0) % 2147483647) % size
    const names = ["a", "b", "c", "l0", "l1", "l2", "l3", "f", "gone"]
    const any = () => [...names, "..", ".."][pick(names.length + 2)]
    const path = (length: number) => Array.from({ length: 1 + pick(length) }, any).join("/")
    const base = realpathSync(mkdtempSync(join(scratch, "real-")))
    const queries: string[] = []
    for (let layout = 0; layout < 400; layout += 1) {
      const root = join(base, String(layout))
      mkdirSync(join(root, "a", "b", "c"), { recursive: true })
      mkdirSync(join(root, "b", "a"), { recursive: true })
      writeFileSync(join(root, "a", "f"), "")
      for (let link = 0; link < 2 + pick(5); link += 1) {
        const where = join(root, ["", "a", "b", join("a", "b"), join("b", "a")][pick(5)], `l${pick(4)}`)
        const target = pick(3) === 0 ? `${root}/${path(4)}` : path(4)
        try {
          symlinkSync(target, where)
        } catch {
          // o nome já existe neste arranjo
        }
      }
      for (let query = 0; query < 5; query += 1) queries.push(`${root}/${path(5)}`)
    }
    const script = [
      "import errno, json, os, sys",
      "def one(p):",
      "    try: os.path.realpath(p, strict=True)",
      "    except OSError as e:",
      "        if e.errno == errno.ELOOP and sys.version_info < (3, 13): return None",
      "    return os.path.realpath(p)",
      "print(json.dumps([one(p) for p in json.load(sys.stdin)]))",
    ].join("\n")
    const expected: Array<string | null> = JSON.parse(execFileSync(python!, ["-c", script], { input: JSON.stringify(queries), encoding: "utf-8", maxBuffer: 1 << 24 }))
    const differ = queries.flatMap((query, index) =>
      expected[index] === null || realPath(query) === expected[index] ? [] : [{ query, python: expected[index], guard: realPath(query) }])
    expect(differ.slice(0, 5)).toEqual([])
    expect(expected.filter((answer) => answer !== null).length).toBeGreaterThan(1500)
  })

  it("além do teto de links não responde, e a edição é negada", async () => {
    const primary = repo("deep-primary")
    const worktree = repo("deep-worktree")
    writeFileSync(join(worktree, ".git", PRIMARY_MARKER), primary + "\n")
    writeFileSync(join(worktree, "end"), "")
    let previous = "end"
    for (let index = 0; index <= MAX_LINKS; index += 1) {
      symlinkSync(previous, join(worktree, `n${index}`))
      previous = `n${index}`
    }
    expect(realPath(join(worktree, previous))).toBeNull()
    const event = evaluation("edit", { resources: [join(worktree, previous)] })
    await guard(environment(), worktree).evaluate(event)
    expect(event.effect).toBe("deny")
  })

  // O OpenCode colapsa o `..` do caminho como texto antes de pedir a permissão e de gravar; o que fica
  // dentro do alvo de um link é o kernel que resolve.
  it("um `apply_patch` por um link cujo alvo tem `..` é negado, e o `..` escrito no caminho vale como texto", async () => {
    const primary = repo("patch-primary")
    const worktree = repo("patch-worktree")
    mkdirSync(join(primary, "sub"))
    writeFileSync(join(worktree, ".git", PRIMARY_MARKER), primary + "\n")
    symlinkSync(join(primary, "sub"), join(worktree, "d"), "dir")
    symlinkSync("d/../a.ts", join(worktree, "e1"))
    const effect = async (path: string) => {
      const event = evaluation("apply_patch", { resources: [path] })
      await guard(environment(), worktree).evaluate(event)
      return event.effect
    }
    expect(await effect("e1")).toBe("deny")
    expect(await effect("d/a.ts")).toBe("deny")
    expect(await effect("d/../a.ts")).toBe("allow")
  })

  it("decide uma edição em menos de 1 ms", async () => {
    const primary = repo("cost-primary")
    const worktree = repo("cost-worktree")
    mkdirSync(join(primary, "sub"))
    writeFileSync(join(worktree, ".git", PRIMARY_MARKER), primary + "\n")
    symlinkSync(join(primary, "sub"), join(worktree, "d"), "dir")
    symlinkSync("d/../a.ts", join(worktree, "e1"))
    const wired = guard(environment(), worktree)
    for (const path of [join(worktree, "src", "deep", "a.ts"), join(worktree, "e1")]) {
      const times: number[] = []
      for (let round = 0; round < 200; round += 1) {
        const event = evaluation("edit", { resources: [path] })
        const start = performance.now()
        await wired.evaluate(event)
        times.push(performance.now() - start)
      }
      times.sort((a, b) => a - b)
      console.log(`primary-check ${path.endsWith("e1") ? "link" : "plain"} median_ms=${times[100].toFixed(3)}`)
      expect(times[100]).toBeLessThan(1)
    }
  })
})

describe("a ferramenta nativa worktree_create", () => {
  const call = (tool: string, codemode = false): ToolCall => ({ tool, sessionID: "ses_1", codemode, input: { name: "x" } })

  it("é recusada com a mensagem do fluxo de slots, pela chamada direta e pelo Code Mode", () => {
    const root = repo("tool-deny", { git: { worktreeGuard: true } })
    const wired = guard(environment(), root)
    for (const tool of ["worktree_create", "opencode_worktree_create", "opencode.worktree_create"]) {
      for (const codemode of [false, true]) {
        expect(() => wired.tool(call(tool, codemode)), `${tool} ${codemode}`).toThrow(/\/quenching-git branch/)
      }
    }
  })

  it("sem a chave só avisa, e não toca outras ferramentas nem o disco", async () => {
    const root = repo("tool-warn")
    const { host, entries } = recorder()
    const wired = guard(environment(), root, undefined, host)
    await wired.tool(call("worktree_create"))
    expect(entries.get(WARN_KEY)).toContain("shared.git.worktreeGuard")
    const touches: string[] = []
    const probe: Probe = {
      read: (p) => (touches.push(p), null), stamp: (p) => (touches.push(p), null),
      exists: (p) => (touches.push(p), false), isFile: (p) => (touches.push(p), false),
    }
    const quiet = guard({ probe, rules: new RulesReader(probe), env: {} }, "/w")
    for (const tool of ["read", "worktree_list", "worktree_remove", "bash", "my_worktree_create_x"]) quiet.tool(call(tool))
    expect(touches).toEqual([])
  })
})

describe("a entrada do aviso", () => {
  const MERGE = "gh pr merge 5 --squash"
  const LOOP = "while true; do date; sleep 1; done &"
  const call = (messageID: string | undefined, command: string): ToolCall =>
    ({ tool: "shell", sessionID: "ses_1", messageID, input: { command } })

  /** Um host que anota cada gravação do aviso; `fail` responde às primeiras no lugar dele. */
  const warning = (name: string, ...fail: Array<() => Promise<void>>) => {
    const writes: Array<string | null> = []
    const { host, entries } = recorder()
    const wired = guard(environment(), repo(name), undefined, {
      ...host,
      instruction: async (sessionID, key, value) => {
        if (key === WARN_KEY) {
          writes.push(value)
          const failing = fail.shift()
          if (failing) return failing()
        }
        await host.instruction(sessionID, key, value)
      },
    })
    const run = async (messageID: string | undefined, command: string) => void (await wired.tool(call(messageID, command)))
    return { writes, entries, run, wired }
  }

  it("o mesmo aviso em chamadas seguidas é anunciado uma vez, na mesma mensagem ou na seguinte", async () => {
    const { writes, run } = warning("warn-once")
    await run("msg_1", MERGE)
    await run("msg_1", MERGE)
    await run("msg_2", MERGE)
    await run("msg_2", MERGE)
    await run("msg_3", MERGE)
    expect(writes).toHaveLength(1)
    expect(writes[0]!.match(/cq git pr merge/g)).toHaveLength(1)
  })

  it("soma os avisos de uma mensagem, e a chamada que passa na seguinte retira a entrada", async () => {
    const { writes, entries, run } = warning("warn-add")
    await run("msg_1", MERGE)
    await run("msg_1", LOOP)
    await run("msg_1", "ls")
    expect(entries.get(WARN_KEY)!.split("\n")).toHaveLength(2)
    await run("msg_2", "ls")
    expect(entries.has(WARN_KEY)).toBe(false)
    await run("msg_3", "ls")
    expect(writes).toHaveLength(3)
    // Retirado, o mesmo aviso é anunciado de novo.
    await run("msg_4", MERGE)
    expect(writes).toHaveLength(4)
    expect(entries.get(WARN_KEY)).toContain("cq git pr merge")
  })

  it("um aviso de outra mensagem troca o anterior, e uma chamada sem mensagem só soma", async () => {
    const { entries, run } = warning("warn-swap")
    await run("msg_1", MERGE)
    await run(undefined, "ls")
    expect(entries.get(WARN_KEY)).toContain("cq git pr merge")
    await run("msg_2", LOOP)
    expect(entries.get(WARN_KEY)).not.toContain("cq git pr merge")
    await run(undefined, MERGE)
    expect(entries.get(WARN_KEY)!.split("\n")).toHaveLength(2)
  })

  it("a edição de uma mensagem seguinte também retira a entrada", async () => {
    const { entries, run, wired } = warning("warn-edit")
    await run("msg_1", MERGE)
    await wired.evaluate(evaluation("edit", {
      resources: [join(scratch, "warn-edit", "a.ts")], source: { type: "tool", messageID: "msg_2" },
    }))
    expect(entries.has(WARN_KEY)).toBe(false)
  })

  it("uma gravação recusada ou presa não recusa a chamada, e a seguinte grava de novo", async () => {
    vi.useFakeTimers()
    try {
      for (const [name, failing] of [
        ["warn-reject", () => Promise.reject(new Error("put"))], ["warn-hang", () => new Promise<void>(() => {})],
      ] as const) {
        const { writes, entries, run } = warning(name, failing)
        const first = run("msg_1", MERGE)
        await vi.advanceTimersByTimeAsync(1_000)
        await expect(first).resolves.toBeUndefined()
        expect(entries.has(WARN_KEY), name).toBe(false)
        await run("msg_1", MERGE)
        expect(entries.get(WARN_KEY), name).toContain("cq git pr merge")
        expect(writes, name).toHaveLength(2)
      }
    } finally {
      vi.useRealTimers()
    }
  })
})

describe("a chamada de shell pela entrada do plugin", () => {
  /** Um checkout principal de verdade, em `work`, com a branch `feature` e uma worktree ligada em `linked`. */
  const checkout = (name: string) => {
    const root = realpathSync(repo(name, { git: { worktreeGuard: true } }))
    rmSync(join(root, ".git"), { recursive: true })
    const git = (...args: string[]) =>
      execFileSync("git", ["-C", root, "-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { encoding: "utf-8", stdio: "pipe" })
    git("init", "-q", "-b", "work")
    git("commit", "-q", "--allow-empty", "-m", "init")
    git("branch", "feature")
    const linked = `${root}-linked`
    git("worktree", "add", "-q", "-b", "other", linked)
    return { root, linked }
  }

  it("julga o comando cru: o que vem atrás de outro é negado, no principal e só nele", async () => {
    const { root, linked } = checkout("raw-chain")
    const { shell } = await entry(environment(), root)
    // As listas são as que o OpenCode dá a cada comando.
    for (const [command, resources] of [
      ["git switch feature", ["git switch feature"]],
      ["echo hi && git switch feature", ["echo hi", "git switch feature"]],
      ["cd . && git switch feature", ["git switch feature"]],
      ["echo hi && git push --force origin main", ["echo hi", "git push --force origin main"]],
      ["cat <<'E' | bash\ngit switch feature\nE", ["cat <<'E'", "bash"]],
    ] as Array<[string, string[]]>) {
      for (const options of [{ resources }, { resources, codemode: true }, { resources, tool: "opencode.shell" }]) {
        expect(await shell(command, options), command).toMatchObject({ decision: "deny", by: "execute.before" })
      }
    }
    expect((await shell("git status && ls", { resources: ["git status", "ls"] })).decision).toBe("allow")
    expect((await shell(`cd ${linked} && git switch feature`, { resources: ["git switch feature"] })).decision).toBe("allow")
  })

  it("recusa criar e assumir uma branch no principal com vaga registrada, salvo o prefixo da pessoa", async () => {
    const { root } = checkout("raw-creation")
    const { shell } = await entry(environment(), root)
    const create = "git switch -c novo"
    expect((await shell(create)).decision).toBe("allow") // a worktree `-linked` não é vaga
    execFileSync("git", ["-C", root, "worktree", "add", "-q", "-b", "slotted", `${root}-slot-1`], { stdio: "pipe" })
    const refused = await shell(create)
    expect(refused).toMatchObject({ decision: "deny", by: "execute.before" })
    expect(refused.text).toContain("cq git worktree acquire")
    expect(refused.text).not.toContain("QUENCHING_PRIMARY_BRANCH")
    expect((await shell(`QUENCHING_PRIMARY_BRANCH=1 ${create}`)).decision).toBe("allow")
    expect((await shell("QUENCHING_PRIMARY_BRANCH=1 git switch feature")).decision).toBe("deny")
  })

  it("julga no `workdir` da chamada", async () => {
    const { root, linked } = checkout("raw-workdir")
    mkdirSync(join(root, "sub"))
    const command = "git switch feature"
    const inside = await entry(environment(), root)
    expect((await inside.shell(command, { workdir: "sub" })).decision).toBe("deny")
    expect((await inside.shell(command, { workdir: linked })).decision).toBe("allow")
    const outside = await entry(environment(), linked)
    expect((await outside.shell(command)).decision).toBe("allow")
    expect((await outside.shell(command, { workdir: root })).decision).toBe("deny")
    expect((await outside.shell(command, { workdir: "../raw-workdir" })).decision).toBe("deny")
    vi.stubEnv("HOME", root)
    expect((await outside.shell(command, { workdir: "~" })).decision).toBe("deny")
    expect((await outside.shell(command, { workdir: "~/sub" })).decision).toBe("deny")
    vi.unstubAllEnvs()
  })

  it("não julga o corpo de um here-document citado que nenhum shell lê (3090)", async () => {
    const root = repo("heredoc-text")
    const { shell } = await entry(environment(), root)
    const body = "git push --force origin x"
    const write = `cat > f <<'E'\n${body}\nE`
    for (const [command, resources] of [
      [`${write}\ntrue`, [write, "true"]],
      [`cd /w\n${write}\npython3 -m pytest\nruff check .`, [write, "python3 -m pytest", "ruff check ."]],
      [`cp a b\npython3 -I - <<"E"\nL=['${body}']\nE\ngit status`, ["cp a b", `python3 -I - <<"E"\nL=['${body}']\nE`, "git status"]],
      [`cat <<-\\E > f\n\t${body}\n\tE\nls`, [`cat <<-\\E > f\n\t${body}\n\tE`, "ls"]],
    ] as Array<[string, string[]]>) expect((await shell(command, { resources })).decision, command).toBe("allow")
    for (const [command, resources] of [
      [`bash <<'E'\n${body}\nE\ntrue`, [`bash <<'E'\n${body}\nE`, "true"]],
      [`cat <<'E' | bash\n${body}\nE`, ["cat <<'E'", "bash"]],
      [`true\n${write}\n${body}`, ["true", write, body]],
    ] as Array<[string, string[]]>) expect((await shell(command, { resources })).decision, command).toBe("deny")
  })

  it("o pedido de permissão que não passou por `execute.before` tem cada recurso julgado sozinho", async () => {
    const root = repo("resources-only")
    const { shell, permission } = await entry(environment(), root)
    const push = "git push --force origin main"
    const write = `cat > f <<'E'\n${push}\nE`
    expect(await permission(["echo hi", push])).toMatchObject({ decision: "deny", by: "evaluate" })
    expect((await permission(["echo hi", "ls"])).decision).toBe("allow")
    expect((await permission([write, "true"])).decision).toBe("allow")
    // O texto que passou só vale na mensagem dele, para o que está nele, e no pedido de uma ferramenta.
    const command = `${write}\ntrue`
    expect((await shell(command, { resources: [write, "true"] })).decision).toBe("allow")
    const source = { type: "tool", messageID: "msg_1" }
    expect((await permission(["true"], { source })).decision).toBe("allow")
    expect((await permission([`${push} -v`], { source })).decision).toBe("deny")
    expect((await permission([push], { source: { type: "tool", messageID: "msg_0" } })).decision).toBe("deny")
    expect((await permission([push], { source, sessionID: "ses_2" })).decision).toBe("deny")
    expect((await permission([push])).decision).toBe("deny")
  })

  it("o ponteiro, o aviso e as pendências seguem a chamada, uma vez", async () => {
    const root = repo("raw-reminders", { scopes: { ci: "bash scripts/verify_repo.sh" } })
    const { host, entries } = recorder(root)
    const wired = guard(environment(), root, undefined, host)
    await wired.evaluate(evaluation("edit", { resources: [join(root, "quenching", "assets", "a.py")] }))
    const call = (command: string): ToolCall => ({ tool: "shell", sessionID: "ses_1", messageID: "msg_1", input: { command } })
    await wired.tool(call("ls && python3 quenching/assets/bin/cq deploy --target . --write"))
    expect(entries.get(PENDING_KEY)).not.toContain("cq deploy")
    await wired.tool(call("cd . && bash scripts/verify_repo.sh"))
    expect(entries.has(PENDING_KEY)).toBe(false)
    expect(entries.get(POINTER_KEY)).toContain("spec 7")
    await wired.tool(call("echo hi && gh pr merge 5 --squash"))
    expect(entries.get(WARN_KEY)).toContain("cq git pr merge")
  })

  it("a shell de outro servidor e uma chamada sem comando não são julgadas", async () => {
    const { shell } = await entry(environment(), repo("other-shell"))
    for (const tool of ["ssh_shell", "remote.bash", "shell_output"]) {
      expect((await shell("git push --force origin main", { tool, resources: ["ls"] })).decision, tool).toBe("allow")
    }
    const wired = guard(environment(), repo("no-command"))
    for (const input of [undefined, null, {}, { command: 7 }, { command: "" }]) {
      expect(() => wired.tool({ tool: "shell", sessionID: "ses_1", input })).not.toThrow()
    }
  })
})

describe("o conteúdo de uma edição", () => {
  const call = (tool: string, input: unknown): ToolCall => ({ tool, sessionID: "ses_1", input })
  const FORKED = "---\nname: a\ncontext: fork\n---\nbody\n"

  it("recusa context: fork e haiku nas ferramentas nativas, com e sem espaço de nomes", () => {
    const root = repo("edit-content")
    const wired = guard(environment(), root)
    const skill = join(root, "quenching", "skills", "a", "SKILL.md")
    for (const tool of ["write", "opencode.write", "opencode_write"]) {
      expect(() => wired.tool(call(tool, { filePath: skill, content: FORKED })), tool).toThrow(/context: fork/)
    }
    const memory = "quenching/skills/quenching-knowledge/references/import-memory.md"
    expect(() => wired.tool(call("edit", { filePath: memory, oldString: "model: opus", newString: "model: haiku" })))
      .toThrow(/haiku/)
    expect(() => wired.tool(call("multiedit", { filePath: skill, edits: [{ oldString: "a", newString: "b" }] }))).not.toThrow()
    expect(() => wired.tool(call("read", { filePath: skill, content: FORKED }))).not.toThrow()
  })

  it("recusa pelo caminho real a junção do trecho substituído com o texto vizinho (2339)", () => {
    const root = repo("edit-join")
    mkdirSync(join(root, "src"), { recursive: true })
    const file = join(root, "src", "app.py")
    writeFileSync(file, 'key = "AKIA-ABCDEFGHIJKLMNOP"\n')
    const wired = guard(environment(), root)
    expect(() => wired.tool(call("edit", { filePath: file, oldString: "AKIA-", newString: "AKIA" }))).toThrow(/leak gate/)
    expect(() => wired.tool(call("edit", { filePath: file, oldString: "key", newString: "name" }))).not.toThrow()
  })

  it("recusa a escrita em .specs/ com a store git, declarada ou não, e só onde há arquivo de configuração", () => {
    const root = repo("edit-specs")
    const config = join(root, ".agents", "quenching.json")
    const write = () => guard(environment(), root).tool(call("write", { filePath: ".specs/plans/7.md", content: "x" }))
    expect(write).not.toThrow()
    for (const document of ['{"backend": "git"}', "{}", '{"backend": null}']) {
      writeFileSync(config, document)
      expect(write, document).toThrow(/the spec store is the `quenching` branch/)
    }
    writeFileSync(config, '{"backend": "postgres"}')
    expect(write).toThrow(/the spec store is the Postgres database/)
    for (const document of ['{"backend": "github"}', '{"backend": ["git"]}', "[]", "{"]) {
      writeFileSync(config, document)
      expect(write, document).not.toThrow()
    }
  })
})

describe("o registro", () => {
  it("registra a permissão, a shell e a compactação no contexto", async () => {
    const seen: string[] = []
    const hook = (kind: string) => async (name: unknown) => (seen.push(`${kind}.${String(name)}`), undefined)
    const ctx: GuardContext = {
      location: { directory: "/w" },
      permission: { hook: hook("permission") },
      shell: { hook: hook("shell") },
      tool: { hook: hook("tool") },
      session: {
        get: async () => ({}),
        instructions: { entry: { put: async () => undefined, remove: async () => undefined } },
        hook: hook("session"),
      },
    }
    await register(ctx, environment())
    expect(seen).toEqual(["permission.evaluate", "shell.create.before", "tool.execute.before", "session.compaction"])
  })
})

describe("a promoção seletiva", () => {
  // sob `selective` o guard do OpenCode não roda git: o PR para a primária pelo shell segue negado
  const flow = { integrationBranch: "develop", releaseBranch: "main" }
  const judged = (git: Record<string, unknown>, command: string) =>
    verdict(judgeShell(environment(), command, repo(`selective-${Object.keys(git).length}-${command.length}`, { git })))

  it("nega o PR para a primária pelo shell e aponta o cq", () => {
    for (const command of ["gh pr create --base main --title t", "az repos pr create --target-branch refs/heads/main"]) {
      const out = judged({ ...flow, promotion: "selective" }, command)
      expect(out.decision, command).toBe("deny")
      expect(out.text).toContain("cq git promotion-branch")
      expect(out.text).toContain("cq git pr create")
    }
  })

  it("sem a chave a mensagem é a de hoje, e o PR para a integração passa", () => {
    expect(judged(flow, "gh pr create --base main").text).toContain("only `/quenching-git promote`")
    expect(judged({ ...flow, promotion: "selective" }, "gh pr create --base develop").decision).toBe("allow")
  })

  it("nomeia a head declarada no comando, não o checkout", () => {
    for (const command of ["gh pr create --base main --head develop", "az repos pr create -t main --source-branch=refs/heads/develop"]) {
      const out = judged({ ...flow, promotion: "selective" }, command)
      expect(out.decision, command).toBe("deny")
      expect(out.text).toContain("a PR from `develop`")
    }
  })
})

describe("cada parte que aperta falha sozinha", () => {
  // as reproduções da 2470: quando uma parte lança ou falha, o veredito das outras fica de pé
  const Z1 = "git push --force origin main && cat <<END-NOTES\nDon't forget to tell the team.\nEND-NOTES\n"
  const Z2 = "git push --force origin main\ncat <<EOF\nit's done\n"
  const Z2B = 'git push -f origin main && git commit --allow-empty -F - <<EOF\nfix "x\n'
  const Z3 = 'git push --force origin main && x=$(cat <<EOF\nit\'s\nEOF)\necho "$x"\n'
  const X1 = "git push --force origin main; cat <<EOF\r\nbody\r\nEOF\r\necho $'it\\'s'\r\n"
  const Y1 = "echo \\\r\ngit push -f origin main;cat <<EOF\r\nit's\r\nEOF\n"
  const END_DOC = "cat <<END-DOC\nx\ngit push --force origin main\nEND-DOC\ngit status\n"
  const UNPAIRED = "git push -f origin main; echo \"it's\n"
  const ANSI = "echo $'it\\'s'; cat <<'EOF' && git push --force origin main\nplain body\nEOF\necho 'y\n"
  // uma leitura do CR tokeniza e a outra não: a que falha tem a leitura tolerante dela
  const MIXED = "echo \\\r\ngit push -f origin main;cat <<EOF; echo \"it's\r\na 'b\r\nc\" d\r\nEOF\r\n\r\necho \"x\r\n"
  // as reproduções do verificador no re-spawn da 2470: cada negação tinha uma parte só por trás
  const EARLY = "git push --force origin main || cat <<\\END-NOTES\nx\n\tEND-NOTES\nx'\n"
  const PAREN_CRLF = "x=$(cat <<EOF\r\nEND-DOC\r\nEOF)\r\ntrue; git push -f origin main; "
  const QUOTE_OVER = "cat <<-END && it's\nit's\nEND\ngit push origin +main\nx$'y\n"
  const PAREN_QUOTE = "x=$(cat <<A.B && echo hi\nit's\nA.B)\ngit push -f origin main\ndon't\n"
  const root = repo("parts")
  const decision = (command: string): string => verdict(judgeShell(environment(), command, root)).decision
  const boom = (): never => {
    throw new Error("boom")
  }
  afterEach(() => vi.restoreAllMocks())

  it("an added reading that raises keeps the denials found", () => {
    const probe: Probe = {
      ...disk,
      exists: (path) => (path.includes("boomdir") ? boom() : disk.exists(path)),
      read: (path) => (path.includes("boomdir") ? boom() : disk.read(path)),
    }
    const command = "gh pr merge 1 --admin; env -C boomdir gh pr create --base main"
    expect(verdict(judgeShell(environment(probe), command, root)).decision).toBe("deny")
  })

  it("a leitura extra que não tokeniza deixa a principal de pé", () => {
    for (const command of [Z1, Z2, Z2B, Z3, Y1]) expect(decision(command), command).toBe("deny")
  })

  it("a leitura extra que lança é descartada sozinha", () => {
    vi.spyOn(judgeParts, "extra").mockImplementation(boom)
    for (const command of [Z1, Z2, Z2B, Z3, Y1]) expect(decision(command), command).toBe("deny")
  })

  it("a leitura tolerante que lança é descartada sozinha", () => {
    expect(decision(X1)).toBe("deny")
    vi.spyOn(parts, "tolerantTokens").mockImplementation(boom)
    expect(decision(Z1)).toBe("deny")
    expect(decision("git push -f origin main")).toBe("deny")
    // a leitura principal falha, a extra ainda nega
    expect(decision("cat <<EOF; echo \"it's\ngit push -f origin main\n")).toBe("deny")
    // a leitura ANSI-C ainda vê o push do X1
    expect(decision(X1)).toBe("deny")
    // a leitura do prefixo ainda vê o push antes da aspa aberta
    expect(decision(UNPAIRED)).toBe("deny")
    expect(decision(EARLY)).toBe("deny")
  })

  it("a leitura do prefixo que lança é descartada sozinha", () => {
    vi.spyOn(parts, "prefixTokens").mockImplementation(boom)
    for (const command of [UNPAIRED, EARLY, Z1, MIXED]) expect(decision(command), command).toBe("deny")
    vi.spyOn(parts, "tolerantTokens").mockImplementation(boom)
    // sem os dois apoios, a leitura que não tokeniza não soma nada, nunca um crash
    expect(decision(UNPAIRED)).toBe("allow")
  })

  it("a leitura extra e a leitura inline se apoiam", () => {
    for (const part of ["extra", "inline", "main"] as const) {
      vi.restoreAllMocks()
      vi.spyOn(judgeParts, part).mockImplementation(boom)
      for (const command of [Z1, Z2, Z3, Y1, PAREN_CRLF, EARLY]) expect(decision(command), `${part} ${command}`).toBe("deny")
    }
  })

  it("a aspa aberta na linha do heredoc adia o corpo", () => {
    expect(decision(QUOTE_OVER)).toBe("deny")
    vi.spyOn(judgeParts, "deferred").mockImplementation(boom)
    // o que só a leitura adiada via volta ao veredito de antes dela
    expect(decision(QUOTE_OVER)).toBe("allow")
    expect(decision(Z1)).toBe("deny")
  })

  it("o delimitador seguido de `)` fecha o corpo", () => {
    expect(decision(PAREN_QUOTE)).toBe("deny")
    vi.spyOn(judgeParts, "paren").mockImplementation(boom)
    expect(decision(PAREN_QUOTE)).toBe("allow")
    expect(decision(PAREN_CRLF)).toBe("deny")
  })

  it("a leitura que não tokeniza tem a leitura tolerante dela", () => {
    expect(decision(UNPAIRED)).toBe("deny")
    expect(decision(MIXED)).toBe("deny")
  })

  it("a leitura ANSI-C vê além da aspa escapada", () => {
    expect(decision(ANSI)).toBe("deny")
    expect(decision("echo $'it\\'s' && git push -f origin main")).toBe("deny")
    expect(decision("echo $'it\\'s' && git fetch origin main")).toBe("allow")
    expect(decision("echo $'it\\'s' && git push origin main")).toBe("ask")
  })

  it("a leitura ANSI-C que lança é descartada sozinha", () => {
    vi.spyOn(judgeParts, "ansi").mockImplementation(boom)
    for (const command of [Z1, Z2, Z2B, Z3, X1, Y1, MIXED]) expect(decision(command), command).toBe("deny")
    // o que só a leitura ANSI-C via volta ao veredito de antes dela
    expect(decision(ANSI)).toBe("allow")
  })

  it("a aspa ANSI-C que nunca fecha fica com a leitura tolerante", () => {
    expect(decision("git push -f origin main; echo $'it\\'s")).toBe("deny")
  })

  it("a leitura tolerante só soma negação", () => {
    expect(decision("echo \"it's\nnohup x &")).toBe("allow")
    expect(decision("git push -f origin main; echo $'it\\'s'")).toBe("deny")
  })

  it("o delimitador que lança volta à leitura antiga", () => {
    vi.spyOn(parts, "heredocAt").mockImplementation(boom)
    for (const command of [Z1, Z2, Z2B, Z3, X1, Y1]) expect(decision(command), command).toBe("deny")
    // a leitura antiga toma `END` como delimitador: mais restritiva, nunca mais frouxa
    expect(decision(END_DOC)).toBe("deny")
  })

  // o que uma parte pode devolver no lugar de `{ deny: [...], warn: [...] }`, e o lançar
  const BAD: Record<string, unknown> = {
    null: null, undefined, string: "deny", array: [], "sem listas": { deny: null, warn: [] },
    "sem warn": { deny: [] }, "não strings": { deny: [1], warn: [null] },
  }
  const COMMANDS: Record<string, string> = {
    Z1, Z2, Z2B, Z3, X1, Y1, UNPAIRED, ANSI, MIXED, EARLY, PAREN_CRLF, QUOTE_OVER, PAREN_QUOTE,
  }
  // os comandos que cada parte nega sozinha: as outras ficam de pé sem ela
  const ALONE: Record<string, string[]> = { deferred: ["QUOTE_OVER"], paren: ["PAREN_QUOTE"], ansi: ["ANSI"] }

  it("a parte que devolve algo que não sejam as listas dela é descartada sozinha", () => {
    const names = ["main", "extra", "inline", "deferred", "paren", "ansi", "tolerant", "prefix"] as const
    for (const part of names) {
      for (const [label, value] of [...Object.entries(BAD), ["lança", boom] as const]) {
        vi.restoreAllMocks()
        vi.spyOn(judgeParts, part).mockImplementation((label === "lança" ? boom : () => value) as never)
        for (const [name, command] of Object.entries(COMMANDS)) {
          if ((ALONE[part] ?? []).includes(name)) continue
          expect(decision(command), `${part} ${label} ${name}`).toBe("deny")
        }
      }
    }
  })

  it("o delimitador que devolve algo que não seja o par dele volta à leitura antiga", () => {
    const values: Record<string, unknown> = { null: null, string: "EOF", curto: [3], trocado: ["EOF", 3], lança: boom }
    for (const [label, value] of Object.entries(values)) {
      vi.restoreAllMocks()
      vi.spyOn(parts, "heredocAt").mockImplementation((label === "lança" ? boom : () => value) as never)
      for (const command of [Z1, Z2, Z2B, Z3, X1, Y1, UNPAIRED, EARLY, MIXED]) {
        expect(decision(command), `${label} ${command}`).toBe("deny")
      }
    }
  })

  it("o delimitador que não se lê deixa o heredoc sem ler", () => {
    // uma aspa sem par no delimitador não abre heredoc: a leitura tolerante ainda vê o push
    expect(decision("git push --force origin main && cat <<\"EOF\nit's\n")).toBe("deny")
    // o custo da leitura da base (2473): a regex dela toma `END`, que nunca fecha, e o texto que o
    // heredoc engole é julgado, como f5a47f239 e 6ee0a52f9 julgavam
    expect(decision(END_DOC)).toBe("deny")
  })
})

describe("2473: o delimitador somado ao da leitura da base e o custo com teto", () => {
  const REVIEW = [
    'cat <<"E\\\\F"\nx\nE\\F\ngit push --force\nE\\\\F',
    'cat <<"E\\$F"\nx\nE$F\ngit push --force\nE\\$F',
    "cat <<$'EOF'\nx\nEOF\ngit push --force\n$EOF",
    'cat <<$"EOF"\nx\nEOF\ngit push --force\n$EOF',
  ]
  const REAL_USE = [
    "gh pr create --body \"$(cat <<'EOF'\nDon't merge yet: it's a draft, git push --force later.\nEOF\n)\"",
    "git commit -F - <<'EOF'\nfix: never git push -f\nEOF",
    "python3 - <<'PY'\nprint(\"it's \\\"x)\nPY",
    "cat > notes.txt <<'EOF'\nrun = 'git push --force origin main'\nEOF",
  ]
  const ANSI = "echo $'it\\'s'; cat <<'EOF' && git push --force origin main\nplain body\nEOF\necho 'y\n"
  const QUOTE_OVER = "cat <<-END && it's\nit's\nEND\ngit push origin +main\nx$'y\n"
  const DANGERS = [
    "git push --force origin main && cat <<END-NOTES\nDon't forget to tell the team.\nEND-NOTES\n",
    "git push --force origin main\ncat <<EOF\nit's done\n",
    "git push -f origin main; echo \"it's\n",
    "git push --force origin main || cat <<\\END-NOTES\nx\n\tEND-NOTES\nx'\n",
    ANSI, QUOTE_OVER, ...REVIEW,
  ]
  const chain = "git push --force; echo $'a'\r\n" + Array.from({ length: 330 }, (_, i) => `cat <<E${i} '\r\n`).join("") + "x\r\n".repeat(40000)
  const PATHOLOGICAL = [
    "git push --force origin HEAD\n" + "git rebase origin/develop\n".repeat(1000),
    "git push --force origin HEAD; echo $'ok'\r\n" + "git rebase origin/develop\r\n".repeat(400),
    chain,
  ]
  const root = repo("parts-2473")
  const decision = (command: string): string => verdict(judgeShell(environment(), command, root)).decision
  const boom = (): never => {
    throw new Error("boom")
  }
  afterEach(() => vi.restoreAllMocks())

  it("os quatro delimitadores da revisão são negados, com LF e com CRLF", () => {
    for (const command of REVIEW) {
      expect(decision(command), command).toBe("deny")
      expect(decision(command.replaceAll("\n", "\r\n")), command).toBe("deny")
    }
  })

  it("os usos reais seguem liberados", () => {
    for (const command of REAL_USE) expect(decision(command), command).toBe("allow")
  })

  it("cada leitura do delimitador falha sozinha", () => {
    for (const part of ["heredocAt", "plainWordAt"] as const) {
      for (const value of [boom, () => null, () => "EOF", () => ["EOF", 3]]) {
        vi.restoreAllMocks()
        vi.spyOn(parts, part).mockImplementation(value as never)
        for (const command of REVIEW) expect(decision(command), `${part} ${command}`).toBe("deny")
      }
    }
  })

  it("a conferência do delimitador que falha roda todas as leituras", () => {
    for (const value of [boom, () => null, () => ["x"], () => []]) {
      vi.restoreAllMocks()
      vi.spyOn(judgeParts, "delimiters").mockImplementation(value as never)
      for (const command of [REVIEW[0], REVIEW[1], QUOTE_OVER, ANSI]) expect(decision(command), command).toBe("deny")
    }
  })

  it("a leitura da base que falha deixa as extras de pé", () => {
    vi.spyOn(judgeParts, "base").mockImplementation(boom)
    for (const command of DANGERS) expect(decision(command), command).toBe("deny")
  })

  it("o orçamento nunca pula a leitura da base", () => {
    vi.spyOn(parts, "budgetSpent").mockImplementation(() => true)
    for (const command of ["git push -f origin main", ...REVIEW]) expect(decision(command), command).toBe("deny")
    // o que só uma leitura extra via volta ao veredito da leitura da base
    expect(decision(ANSI)).toBe("allow")
  })

  it("o orçamento que falha roda todas as leituras extras", () => {
    for (const value of [boom, () => "sim", () => null]) {
      vi.restoreAllMocks()
      vi.spyOn(parts, "budgetSpent").mockImplementation(value as never)
      for (const command of DANGERS) expect(decision(command), command).toBe("deny")
    }
  })

  it("as leituras rodam numa ordem fixa e param na primeira negação", () => {
    const ran: string[] = []
    const names = ["base", "main", "inline", "deferred", "paren", "ansi"] as const
    for (const name of names) {
      const real = judgeParts[name] as (...args: unknown[]) => unknown
      vi.spyOn(judgeParts, name).mockImplementation(((...args: unknown[]) => {
        ran.push(`${name}:${String(args[2])}`)
        return real(...args)
      }) as never)
    }
    decision("git push -f origin main\r\n")
    expect(ran).toEqual(["base:false", "base:true"])
    ran.length = 0
    decision("echo $'it\\'s'\r\ncat <<'EOF' && git status\nx\nEOF\n")
    expect(ran.slice(0, 2)).toEqual(["base:false", "base:true"])
    const order = ran.slice(2).map((item) => names.indexOf(item.split(":")[0] as (typeof names)[number]))
    expect(order).toEqual([...order].sort((a, b) => a - b))
    ran.length = 0
    decision(ANSI)
    expect(ran[ran.length - 1].startsWith("ansi:")).toBe(true)
  })

  it("as entradas patológicas da revisão são negadas, e as dez vezes maiores também", () => {
    for (const command of PATHOLOGICAL) expect(decision(command)).toBe("deny")
    for (const command of [PATHOLOGICAL[0].repeat(10), PATHOLOGICAL[1].repeat(10)]) expect(decision(command)).toBe("deny")
  })
})

describe("a permission request is skipped only for a command already judged", () => {
  const primary = join(scratch, "judged-primary")
  mkdirSync(join(primary, ".git", "refs", "heads"), { recursive: true })
  writeFileSync(join(primary, ".git", "HEAD"), "ref: refs/heads/plan/7-x\n")
  writeFileSync(join(primary, ".git", "refs", "heads", "feature"), "0123456789012345678901234567890123456789\n")
  mkdirSync(join(primary, RELATIVE, ".."), { recursive: true })
  writeFileSync(join(primary, RELATIVE), JSON.stringify({ ...shipped, git: { worktreeGuard: true } }))

  /** `line` goes through `execute.before`; then, in the same message, a request with `resource` arrives. */
  const after = async (line: string, resource: string): Promise<string> => {
    const real = await entry({ probe: disk, rules: new RulesReader(disk), env: {} } as any, primary)
    expect((await real.shell(line, { resources: [line] })).decision).toBe("allow")
    return (await real.permission([resource], { source: { type: "tool", messageID: "msg_1" } })).decision
  }
  const SWITCH = "git switch feature"

  it("a quoted or heredoc text is not a judged command", async () => {
    for (const line of [`echo "${SWITCH}"`, `echo "a; ${SWITCH}"`, `echo '(${SWITCH})'`, `cat <<'E'\n${SWITCH}\nE`]) {
      expect(await after(line, SWITCH), line).toBe("deny")
    }
  })

  it("a command of the judged line is not judged again", async () => {
    const worktree = join(scratch, "judged-outside")
    mkdirSync(worktree, { recursive: true })
    for (const line of [`cd ${worktree} && ${SWITCH}`, `cd ${worktree} && X=1 ${SWITCH} 2>&1 | tail -1`,
      `cd ${worktree} && echo $(${SWITCH})`, `cd ${worktree} && if true; then ${SWITCH}; fi`]) {
      expect(await after(line, SWITCH), line).toBe("allow")
    }
  })
})
