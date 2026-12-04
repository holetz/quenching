import { describe, expect, it } from "vitest"
import type { Probe } from "../src/probe.ts"
import { RulesReader } from "../src/rules.ts"
import { judgeCoauthor, judgeShell, verdict } from "../src/judge.ts"

/** Um disco que conta cada toque: a regra do dono é que o caminho sem casamento não toca em nada. */
function counting(): { probe: Probe; touches: string[] } {
  const touches: string[] = []
  const note = (op: string, path: string) => touches.push(`${op} ${path}`)
  return {
    touches,
    probe: {
      read: (p) => (note("read", p), null),
      stamp: (p) => (note("stamp", p), null),
      exists: (p) => (note("exists", p), false),
      isFile: (p) => (note("isFile", p), false),
    },
  }
}

describe("o custo do caminho sem casamento", () => {
  const quiet = [
    "ls -la", "npm test", "cat README.md | wc -l", "python3 -m pytest -q", "echo hello world",
    "cd /tmp && rm -rf build", "cp a.cfg ../b.cfg", "cat .sh_envrc",
  ]
  for (const command of quiet) {
    it(`não toca o disco: ${command}`, () => {
      const { probe, touches } = counting()
      const env = { probe, rules: new RulesReader(probe), env: {} }
      expect(verdict(judgeShell(env, command, "/work/repo")).decision).toBe("allow")
      expect(verdict(judgeCoauthor(env, command, "/work/repo")).decision).toBe("allow")
      expect(touches).toEqual([])
    })
  }

  it("as regras lidas valem dentro do prazo sem tocar o disco e recarregam quando o arquivo muda", () => {
    const files = new Map<string, { text: string; stamp: number }>([
      ["/r/.agents/quenching/assets/hooks/rules.json", { text: '{"git":{"protectBranches":true}}', stamp: 1 }],
    ])
    const touches: string[] = []
    const probe: Probe = {
      read: (p) => (touches.push("read"), files.get(p)?.text ?? null),
      stamp: (p) => (touches.push("stamp"), files.get(p)?.stamp ?? null),
      exists: (p) => files.has(p),
      isFile: (p) => (touches.push("isFile"), files.has(p)),
    }
    let clock = 0
    const reader = new RulesReader(probe, () => clock)
    expect(reader.at("/r/sub")?.git.protectBranches).toBe(true)
    touches.length = 0
    expect(reader.at("/r/sub")?.git.protectBranches).toBe(true)
    expect(touches).toEqual([])
    files.set("/r/.agents/quenching/assets/hooks/rules.json", { text: '{"git":{"protectBranches":false}}', stamp: 2 })
    clock = 10_000
    expect(reader.at("/r/sub")?.git.protectBranches).toBe(false)
  })

  it("um arquivo malformado ou ausente vale vazio", () => {
    const probe: Probe = {
      read: () => "{not json", stamp: () => 1, exists: () => true, isFile: () => true,
    }
    expect(new RulesReader(probe).at("/r")).toBeNull()
  })
})
