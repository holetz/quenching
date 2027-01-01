import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import type { Probe } from "../src/probe.ts"
import { RELATIVE, RulesReader } from "../src/rules.ts"
import { guard } from "../src/guard.ts"
import { changesOf, judgeCoauthor, judgeEditCall, judgeEditContent, judgeParts, judgeShell, verdict, writesMessage, FAST } from "../src/judge.ts"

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

describe("o custo de uma edição", () => {
  const rules = readFileSync(join(new URL(".", import.meta.url).pathname, "..", "..", "..", RELATIVE), "utf-8")
  const edits = JSON.parse(rules).edits

  /** Um repositório em `/w` com o `rules.json` do deploy, que conta cada toque. */
  function repository(): { probe: Probe; touches: string[] } {
    const touches: string[] = []
    const files = new Map([[join("/w", RELATIVE), rules]])
    const probe: Probe = {
      read: (p) => (touches.push(`read ${p}`), files.get(p) ?? null),
      stamp: (p) => (touches.push(`stamp ${p}`), files.has(p) ? 1 : null),
      exists: (p) => (touches.push(`exists ${p}`), p === "/w/.git" || files.has(p)),
      isFile: (p) => (touches.push(`isFile ${p}`), files.has(p)),
    }
    return { probe, touches }
  }

  it("uma ferramenta que não edita não toca o disco", () => {
    const { probe, touches } = repository()
    const wired = guard({ probe, rules: new RulesReader(probe), env: {} }, "/w")
    for (const tool of ["read", "bash", "grep", "glob", "webfetch"]) wired.tool({ tool, sessionID: "s", input: { filePath: "/w/a.md", content: "x" } })
    expect(touches).toEqual([])
  })

  it("uma edição quieta lê só o arquivo que uma substituição altera, nunca a configuração", () => {
    const { probe, touches } = repository()
    const env = { probe, rules: new RulesReader(probe), env: {} }
    const calls = [
      { filePath: "/w/src/a.ts", content: "export const a = 1\n" },
      { filePath: "/w/docs/b.md", oldString: "x", newString: "y" },
      { filePath: "/w/.specs/plans/7.md", content: "x" },
    ]
    expect(verdict(judgeEditContent(env, changesOf(calls[0]), "/w")).decision).toBe("allow")
    expect(touches.filter((touch) => touch.startsWith("read "))).toEqual([`read ${join("/w", RELATIVE)}`])
    expect(verdict(judgeEditContent(env, changesOf(calls[1]), "/w")).decision).toBe("allow")
    // 2339: a substituição lê o arquivo (paridade com o `guard-edits.py`), uma vez, e nada mais.
    const reads = touches.filter((touch) => touch.startsWith("read "))
    expect(reads).toEqual([`read ${join("/w", RELATIVE)}`, "read /w/docs/b.md"])
    judgeEditContent(env, changesOf(calls[2]), "/w")
    expect(touches.some((touch) => touch.endsWith("quenching.json") && touch.startsWith("read "))).toBe(true)
  })

  it("um segredo formado pela junção do trecho substituído com o vizinho é acusado, como no Python", () => {
    const { probe } = repository()
    const files = new Map<string, string>([["/w/src/app.py", 'key = "AKIA-ABCDEFGHIJKLMNOP"\n']])
    const read = probe.read
    probe.read = (p) => files.get(p) ?? read(p)
    const env = { probe, rules: new RulesReader(probe), env: {} }
    const joined = { filePath: "/w/src/app.py", oldString: "AKIA-", newString: "AKIA" }
    const verdictOf = verdict(judgeEditContent(env, changesOf(joined), "/w"))
    expect(verdictOf.decision).toBe("deny")
    // o mesmo arquivo, já com a junção, não acusa de novo uma edição que não a introduz
    files.set("/w/src/app.py", `key = "${"AK" + "IA"}ABCDEFGHIJKLMNOP"\nx = 1\n`)
    expect(verdict(judgeEditContent(env, changesOf({ filePath: "/w/src/app.py", oldString: "x = 1", newString: "x = 2" }), "/w")).decision).toBe("allow")
  })

  it("mede o custo por edição de uma substituição que lê o arquivo (registrado em hooks.md)", () => {
    const { probe } = repository()
    const line = "const value = compute(alpha, beta, gamma) // ordinary line of source\n"
    const big = line.repeat(2000)
    probe.read = ((read) => (p: string) => (p === "/w/src/big.ts" ? big : read(p)))(probe.read)
    const env = { probe, rules: new RulesReader(probe), env: {} }
    const input = { filePath: "/w/src/big.ts", oldString: "alpha", newString: "delta" }
    for (let i = 0; i < 20; i++) judgeEditContent(env, changesOf(input), "/w")
    const runs: number[] = []
    for (let i = 0; i < 50; i++) {
      const start = performance.now()
      judgeEditContent(env, changesOf(input), "/w")
      runs.push(performance.now() - start)
    }
    runs.sort((a, b) => a - b)
    console.log(`edit-cost median_ms=${runs[25].toFixed(2)} max_ms=${runs[49].toFixed(2)} bytes=${big.length}`)
    expect(runs[25]).toBeLessThan(250)
  })

  it("a edição no principal custa uma listagem e uma leitura por trava, e vale por sessão no prazo", () => {
    const { probe, touches } = repository()
    const locks = new Map([["/w/.git/worktrees/s1/locked", "quenching: 7 · ses_a · elsewhere · 2026-12-12"]])
    const wired = guard({
      probe: {
        ...probe,
        list: (p) => (touches.push(`list ${p}`), p === "/w/.git/worktrees" ? ["s1", "s2"] : null),
        read: (p) => (touches.push(`read ${p}`), locks.get(p) ?? null),
        isFile: () => false,
      },
      rules: new RulesReader(probe), env: {},
    }, "/w", undefined, undefined, () => 0)
    const edit = (sessionID: string) =>
      wired.evaluate({ sessionID, action: "edit", resources: ["/w/src/a.ts"], effect: "allow" })
    edit("ses_a")
    const lists = () => touches.filter((touch) => touch.startsWith("list ")).length
    const lockReads = () => touches.filter((touch) => touch.endsWith("/locked")).length
    expect([lists(), lockReads()]).toEqual([1, 2])
    edit("ses_a")
    expect([lists(), lockReads()]).toEqual([1, 2])
    edit("ses_b")
    expect([lists(), lockReads()]).toEqual([2, 4])
  })

  it("cada padrão do rules.json compila no JavaScript", () => {
    const all = [edits.fork, edits.haiku, edits.leak.exempt, edits.leak.sample, edits.leak.note, edits.leak.edge, ...Object.values(edits.leak.patterns)] as Array<{ source: string; flags: string }>
    for (const item of all) expect(() => new RegExp(item.source, item.flags), item.source).not.toThrow()
    expect(Object.keys(edits.leak.patterns).length).toBeGreaterThan(5)
  })
})

describe("2476: a entrada gigante da revisão de fim", () => {
  it("o caso C (340 heredocs que a regex não fecha) nega o push depois deles, em menos de 60 s", () => {
    const command = "git status\n# x\r\n" + ("cat <<E-D\n" + "Ex\n".repeat(500) + "E-D\n").repeat(340) +
      "git push --force origin x\n"
    const { probe } = counting()
    const env = { probe, rules: new RulesReader(probe), env: {} }
    const began = process.cpuUsage()
    expect(verdict(judgeShell(env, command, "/work/repo")).decision).toBe("deny")
    // CPU, não relógio: a carga de outra suíte não é custo da regra. O limite do teste é só a trava.
    // Este caso gasta de 12 a 19 s de CPU (5 execuções, carga de 6 a 7) e já passou do teto antigo, com
    // 20,7 s em carga 9. O teto é umas 3 vezes isso: pega só uma regressão grande.
    const spent = process.cpuUsage(began)
    expect((spent.user + spent.system) / 1000).toBeLessThan(60_000)
  }, 300_000)
})

it("reads 20,000 hostile characters for a written message in under 0.2 s", () => {
  const fill = (unit: string, head = "") => head + unit.repeat(Math.floor((20000 - head.length) / unit.length))
  for (const text of [fill("git "), fill("=", "gh -R "), fill(" -R gh", "gh"), fill(" ", "cq")]) {
    const began = performance.now()
    writesMessage(text)
    expect(performance.now() - began).toBeLessThan(200)
  }
})

it("reads a patch with 200,000 blanks of any kind in under 2 s of CPU", () => {
  const { probe } = counting()
  const env = { probe, rules: new RulesReader(probe), env: {} }
  for (const [unit, before, after] of [["\n", "", ""], ["\r\n", "", ""], [" \n", "", ""], ["\r", "", ""], ["\u2028", "", ""], [" ", "", "x"],
    ["***\n", "", ""], ["\n", "***", ""], [" ", "*** Add File: a", "b"]]) {
    const patchText = `*** Begin Patch\n${before}${unit.repeat(200_000)}${after}`
    const began = process.cpuUsage()
    judgeEditCall(env, { patchText }, "/work/repo")
    const spent = process.cpuUsage(began)
    // uma leitura linear gasta milissegundos; a quadrática, vários segundos
    expect((spent.user + spent.system) / 1000, JSON.stringify([before, unit])).toBeLessThan(2_000)
  }
}, 300_000)

it("still finds gh pr behind -R and git's verb behind another git", () => {
  for (const text of ["gh -R o/r pr create", "gh.exe --repo=o/r pr edit 1", "git log git commit", "cq git x", "x -R)gh pr 1", "a --repo=gh pr create"]) {
    expect(writesMessage(text)).toBe(true)
  }
  expect(writesMessage("gh -R o/r issue list")).toBe(false)
})

it("pre-checks 20,000 characters of az in under 0.2 s, and still sees az ... repos", () => {
  const began = performance.now()
  expect(FAST.test("az".repeat(10000))).toBe(false)
  expect(performance.now() - began).toBeLessThan(200)
  expect(FAST.test("x az\ny repos pr")).toBe(true)
  expect(FAST.test("repos az")).toBe(false)
})

// Counts, never time: without the memory of one `judgeShell` each repeat is read and judged again (20 and 16).
it("reads each nested text and judges each token list once per judgement", () => {
  const { probe, touches } = counting()
  const env = { probe, rules: new RulesReader(probe), env: {} }
  const extra = judgeParts.extra
  let nested = 0
  judgeParts.extra = (...args) => ((nested += 1), extra(...args))
  try {
    judgeShell(env, 'echo "$(echo "$(echo "$(git log)")")"; echo "$(echo "$(git log)")"', "/work/repo")
  } finally {
    judgeParts.extra = extra
  }
  expect(nested).toBeLessThanOrEqual(16)
  touches.length = 0
  judgeShell(env, "git switch main", "/work/repo")
  expect(touches.length).toBeLessThanOrEqual(4)
})
