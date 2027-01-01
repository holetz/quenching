import { execFileSync } from "node:child_process"
import { mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { basename, join, relative } from "node:path"
import { afterAll, describe, expect, it } from "vitest"
import { WARN_KEY, guard } from "../src/guard.ts"
import { disk } from "../src/probe.ts"
import { RELATIVE, RulesReader } from "../src/rules.ts"
import { entry } from "./entry.ts"
import {
  NOBODY, changesOf, judgeCoauthor, judgeCommitMessage, judgeEdit, judgeEditCall, judgeProtect, judgeShell, judgeTestRun,
  verdict,
} from "../src/judge.ts"

const HERE = new URL(".", import.meta.url).pathname
const REPO = join(HERE, "..", "..", "..")
const corpus = JSON.parse(readFileSync(join(REPO, "quenching/tests/fixtures/hooks/cases.json"), "utf-8"))
const shipped = JSON.parse(readFileSync(join(REPO, RELATIVE), "utf-8"))
const scratch = realpathSync(mkdtempSync(join(tmpdir(), "guard-corpus-")))
afterAll(() => rmSync(scratch, { recursive: true, force: true }))

interface Case {
  name: string
  body: string
  branch: string
  git: Record<string, unknown>
  files?: Record<string, string>
  links?: Record<string, string>
  env?: Record<string, string>
  fill?: Record<string, [string, number]>
  tests?: { scopes: Record<string, string> }
  worktree?: { pointer?: "relative" | "crlf"; dir?: string; marker?: boolean; originHead?: string; primaryLink?: boolean; links?: Record<string, string>; primaryDirs?: string[]; primaryLinks?: Record<string, string> }
  layout?: { gitStore?: boolean; gitPointer?: boolean; submodule?: boolean; bare?: boolean; alias?: string; registered?: string[] }
  event: Record<string, any>
  expect: { decision: string; contains?: string }
}

/** A linked worktree made by `git worktree add`, in the shape `linked_worktree` of the Python runner gives it. */
function linkedWorktree(tmp: string, branch: string, shape: NonNullable<Case["worktree"]>): { primary: string; root: string } {
  const primary = join(tmp, "primary")
  const root = join(tmp, shape.dir ?? "linked")
  if (shape.primaryLink) {
    mkdirSync(join(tmp, "primary-real"), { recursive: true })
    symlinkSync(join(tmp, "primary-real"), primary, "dir")
  } else mkdirSync(primary, { recursive: true })
  const git = (where: string, ...args: string[]) =>
    execFileSync("git", ["-C", where, "-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { encoding: "utf-8", stdio: "pipe" }).trim()
  git(primary, "init", "-q", "-b", "primary-checkout")
  git(primary, "commit", "-q", "--allow-empty", "-m", "init")
  git(primary, "worktree", "add", "-q", "-b", branch, root)
  const gitdir = git(root, "rev-parse", "--absolute-git-dir")
  if (shape.pointer === "relative") writeFileSync(join(root, ".git"), `gitdir: ${relative(root, gitdir)}\n`)
  if (shape.pointer === "crlf") writeFileSync(join(root, ".git"), `gitdir: ${gitdir}\r\n`)
  if (shape.marker) writeFileSync(join(gitdir, "quenching-primary"), `${primary}\n`)
  for (const dir of shape.primaryDirs ?? []) mkdirSync(join(primary, dir), { recursive: true })
  for (const [name, target] of Object.entries(shape.primaryLinks ?? {})) symlinkSync(target, join(primary, name))
  for (const [name, target] of Object.entries(shape.links ?? {})) {
    symlinkSync(target.replace("$PRIMARY", primary).replace("$ROOT", root), join(root, name))
  }
  if (shape.originHead) git(primary, "symbolic-ref", "refs/remotes/origin/HEAD", `refs/remotes/origin/${shape.originHead}`)
  return { primary, root }
}

/** The plain checkout of `plain_layout` in the Python runner. */
function plainLayout(tmp: string, branch: string, shape: NonNullable<Case["layout"]>): string {
  const root = join(tmp, "primary")
  const head = `ref: refs/heads/${branch}\n`
  mkdirSync(root, { recursive: true })
  if (shape.bare) writeFileSync(join(root, "HEAD"), head)
  else if (shape.submodule) {
    const store = join(tmp, ".git", "modules", "sub")
    mkdirSync(store, { recursive: true })
    writeFileSync(join(tmp, ".git", "HEAD"), head)
    writeFileSync(join(store, "HEAD"), head)
    writeFileSync(join(root, ".git"), "gitdir: ../.git/modules/sub\n")
  } else if (shape.gitStore || shape.gitPointer) {
    mkdirSync(join(tmp, "store"))
    writeFileSync(join(tmp, "store", "HEAD"), head)
    if (shape.gitStore) symlinkSync(join(tmp, "store"), join(root, ".git"), "dir")
    else writeFileSync(join(root, ".git"), "gitdir: ../store\n")
  } else {
    mkdirSync(join(root, ".git"))
    writeFileSync(join(root, ".git", "HEAD"), head)
  }
  for (const name of shape.registered ?? []) {
    const listed = join(root, ".git", "worktrees", basename(name))
    mkdirSync(listed, { recursive: true })
    writeFileSync(join(listed, "gitdir"), `${join(root, name, ".git")}\n`)
  }
  if (shape.alias === undefined) return root
  symlinkSync(root, join(tmp, shape.alias), "dir")
  return join(tmp, shape.alias)
}

/** O checkout do caso no disco, o ambiente do guard e o evento com os caminhos dele. */
function stage(item: Case, index: number | string) {
  let root = join(scratch, String(index))
  let primary = root
  if (item.worktree) {
    ;({ primary, root } = linkedWorktree(root, item.branch, item.worktree))
  } else if (item.layout) {
    root = primary = plainLayout(root, item.branch, item.layout)
  } else {
    mkdirSync(join(root, ".git"), { recursive: true })
    writeFileSync(join(root, ".git", "HEAD"), `ref: refs/heads/${item.branch}\n`)
  }
  mkdirSync(join(root, RELATIVE, ".."), { recursive: true })
  writeFileSync(join(root, RELATIVE), JSON.stringify({
    version: 1, constants: shipped.constants, edits: shipped.edits, git: item.git, generated: { prefixes: [], files: [] },
    tests: item.tests ?? { scopes: {} },
  }))
  for (const [rel, content] of Object.entries(item.files ?? {})) {
    mkdirSync(join(root, rel, ".."), { recursive: true })
    writeFileSync(join(root, rel), content)
  }
  for (const [name, target] of Object.entries(item.links ?? {})) {
    mkdirSync(join(root, name, ".."), { recursive: true })
    symlinkSync(target.replace("$ROOT", root), join(root, name))
  }
  // Sem nenhuma opt-out herdada do ambiente de quem roda o teste.
  const variables = Object.fromEntries(Object.entries(item.env ?? {}).map(([name, value]) => [name, value.replaceAll("$ROOT", root)]))
  const env = { probe: disk, rules: new RulesReader(disk), env: variables }
  const filled = Object.entries(item.fill ?? {}).reduce(
    (text, [token, [unit, times]]) => text.replaceAll(token, JSON.stringify(unit.repeat(times)).slice(1, -1)), JSON.stringify(item.event))
  const event = JSON.parse(filled
    .replaceAll("$ROOT", root.replaceAll("\\", "\\\\"))
    .replaceAll("$PRIMARY", primary.replaceAll("\\", "\\\\")))
  return { root, env, event }
}

async function run(item: Case, index: number): Promise<{ decision: string; text: string }> {
  const { root, env, event } = stage(item, index)
  switch (item.body) {
    case "commit-msg":
      return verdictOf(judgeCommitMessage(env, root, event.message))
    case "protect-branches":
      return verdictOf(judgeProtect(env, root, event.mode, event.lines ?? ""))
    case "deny-claude-coauthor":
      return verdict(judgeCoauthor(env, event.tool_input.command, event.cwd))
    case "test-required":
      return verdict(judgeTestRun(env, event.tool_input.command, event.cwd))
    case "guard-edits": {
      const changes = changesOf(event.tool_input)
      const paths = changes.map(([path]) => path)
      // A proteção do primário vive no plugin, não no motor das regras.
      if (item.worktree) {
        const asked = { sessionID: "ses_1", action: "edit", resources: paths, effect: "allow" as const, message: undefined as string | undefined }
        await guard(env, root).evaluate(asked as never)
        if (asked.effect !== "allow") return { decision: asked.effect, text: asked.message ?? "" }
      }
      const edit = judgeEdit(env, paths, event.cwd)
      return verdict(edit.deny.length ? edit : judgeEditCall(env, event.tool_input, event.cwd))
    }
    default:
      return verdict(judgeShell(env, event.tool_input.command, event.cwd))
  }
}

const verdictOf = (found: string[]) => ({ decision: found.length ? "deny" : "allow", text: found.join(" ") })

// Bodies of the Python hooks the plugin has no engine for (a SessionStart warning has no
// per-session channel in OpenCode): the corpus holds them for the Python runner only.
const PYTHON_ONLY = new Set(["warn-deploy-health"])

describe("o corpus de conformidade dos hooks", () => {
  it("é bem formado", () => {
    const names = corpus.cases.map((c: Case) => c.name)
    expect(corpus.version).toBe(1)
    expect(new Set(names).size).toBe(names.length)
  })
  corpus.cases.forEach((item: Case, index: number) => {
    if (PYTHON_ONLY.has(item.body)) return
    it(item.name, async () => {
      const got = await run(item, index)
      expect(got.decision).toBe(item.expect.decision)
      expect(got.text).toContain(item.expect.contains ?? "")
    })
  })
}, 60_000) // trava, não medida: um caso cria um repositório git, e sob carga passa dos 5 s do padrão

describe("o corpus da shell pela entrada do plugin", () => {
  const cases: Case[] = corpus.cases.filter((item: Case) => ["guard-shell", "deny-claude-coauthor"].includes(item.body))
  /** A resposta do plugin a uma chamada: um `ask` é negado, e um aviso chega à sessão pela entrada de instrução. */
  const answer = async (item: Case, index: string, change: (command: string) => string = (command) => command) => {
    const { env, event } = stage(item, index)
    const wired = await entry(env, event.cwd)
    const got = await wired.shell(change(event.tool_input.command))
    return { ...got, warned: wired.entries.get(WARN_KEY) ?? "" }
  }

  cases.forEach((item, index) => {
    it(item.name, async () => {
      const got = await answer(item, `entry-${index}`)
      const { decision, contains = "" } = item.expect
      expect(got.decision).toBe(["deny", "ask"].includes(decision) ? "deny" : "allow")
      if (got.decision === "deny") expect(got.by).toBe("execute.before")
      expect(decision === "warn" ? got.warned : got.text).toContain(contains)
      expect(got.text.includes(NOBODY)).toBe(decision === "ask")
      expect(got.warned !== "").toBe(decision === "warn")
    })
  })

  it("um comando negado sozinho é negado atrás de outro e na frente de outro", async () => {
    const missed: string[] = []
    const denied = cases.filter((item) => item.expect.decision === "deny" || item.expect.decision === "ask")
    for (const [index, item] of denied.entries()) {
      const around: Array<[string, (command: string) => string]> = [
        ["echo hi &&", (command) => `echo hi && ${command}`], ["true;", (command) => `true; ${command}`],
        ["x |", (command) => `x | ${command}`], ["&& true", (command) => `${command} && true`],
      ]
      for (const [at, [label, change]] of around.entries()) {
        if ((await answer(item, `chain-${index}-${at}`, change)).decision !== "deny") missed.push(`${label} ${item.name}`)
      }
    }
    expect(missed).toEqual([])
  }, 120_000)
}, 60_000)
