import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterAll, describe, expect, it } from "vitest"
import { disk } from "../src/probe.ts"
import { RELATIVE, RulesReader } from "../src/rules.ts"
import { judgeCoauthor, judgeCommitMessage, judgeProtect, judgeShell, verdict } from "../src/judge.ts"

const HERE = new URL(".", import.meta.url).pathname
const REPO = join(HERE, "..", "..", "..")
const corpus = JSON.parse(readFileSync(join(REPO, "quenching/tests/fixtures/hooks/cases.json"), "utf-8"))
const shipped = JSON.parse(readFileSync(join(REPO, RELATIVE), "utf-8"))
const scratch = mkdtempSync(join(tmpdir(), "guard-corpus-"))
afterAll(() => rmSync(scratch, { recursive: true, force: true }))

interface Case {
  name: string
  body: string
  branch: string
  git: Record<string, unknown>
  event: Record<string, any>
  expect: { decision: string; contains?: string }
}

function run(item: Case, index: number): { decision: string; text: string } {
  const root = join(scratch, String(index))
  mkdirSync(join(root, ".git"), { recursive: true })
  writeFileSync(join(root, ".git", "HEAD"), `ref: refs/heads/${item.branch}\n`)
  mkdirSync(join(root, RELATIVE, ".."), { recursive: true })
  writeFileSync(join(root, RELATIVE), JSON.stringify({
    version: 1, constants: shipped.constants, git: item.git, generated: { prefixes: [], files: [] },
  }))
  // Sem nenhuma opt-out herdada do ambiente de quem roda o teste.
  const env = { probe: disk, rules: new RulesReader(disk), env: {} }
  const event = JSON.parse(JSON.stringify(item.event).replaceAll("$ROOT", root.replaceAll("\\", "\\\\")))
  switch (item.body) {
    case "commit-msg":
      return verdictOf(judgeCommitMessage(env, root, event.message))
    case "protect-branches":
      return verdictOf(judgeProtect(env, root, event.mode, event.lines ?? ""))
    case "deny-claude-coauthor":
      return verdict(judgeCoauthor(env, event.tool_input.command, event.cwd))
    default:
      return verdict(judgeShell(env, event.tool_input.command, event.cwd))
  }
}

const verdictOf = (found: string[]) => ({ decision: found.length ? "deny" : "allow", text: found.join(" ") })

describe("o corpus de conformidade dos hooks", () => {
  it("é bem formado", () => {
    const names = corpus.cases.map((c: Case) => c.name)
    expect(corpus.version).toBe(1)
    expect(new Set(names).size).toBe(names.length)
  })
  corpus.cases.forEach((item: Case, index: number) => {
    it(item.name, () => {
      const got = run(item, index)
      expect(got.decision).toBe(item.expect.decision)
      expect(got.text).toContain(item.expect.contains ?? "")
    })
  })
})
