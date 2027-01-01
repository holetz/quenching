/** The twin of `quenching/tests/test_hook_local_push.py`: real repositories, the same commands, the same answers. */
import { execFileSync } from "node:child_process"
import { mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, unlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { guard, type ToolCall } from "../src/guard.ts"
import { judgeShell, verdict } from "../src/judge.ts"
import { pushesOnlyHere } from "../src/local-push.ts"
import { disk } from "../src/probe.ts"
import { RulesReader } from "../src/rules.ts"

let tmp: string
let bare: string
let work: string
let env: Record<string, string | undefined>

const git = (where: string, ...args: string[]) =>
  execFileSync("git", ["-C", where, "-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { env: env as NodeJS.ProcessEnv, stdio: "pipe" })
const init = (path: string, ...args: string[]) => git(tmp, "init", "-q", ...args, path)
const config = (where: string, ...args: string[]) => git(where, "config", ...args)
const environment = () => ({ probe: disk, rules: new RulesReader(disk), env })
const decision = (command: string, cwd = work, project: string | null = null) =>
  verdict(judgeShell(environment(), command, cwd, project, false, true)).decision
const passes = (command: string, cwd = work, project: string | null = null) => expect(decision(command, cwd, project), command).toBe("allow")
const held = (command: string, cwd = work, project: string | null = null, answer = "ask") =>
  expect(decision(command, cwd, project), command).toBe(answer)

beforeEach(() => {
  tmp = realpathSync(mkdtempSync(join(tmpdir(), "local-push-")))
  env = { PATH: process.env.PATH, HOME: tmp, XDG_CONFIG_HOME: join(tmp, "xdg"), GIT_EDITOR: "true" }
  bare = join(tmp, "bare.git")
  work = join(tmp, "work")
  init(bare, "--bare")
  init(work, "-b", "main")
  git(work, "commit", "-q", "--allow-empty", "-m", "init")
  git(work, "remote", "add", "origin", bare)
})
afterEach(() => rmSync(tmp, { recursive: true, force: true }))

function project(): string {
  const root = join(tmp, "project")
  init(root, "-b", "main")
  git(root, "commit", "-q", "--allow-empty", "-m", "init")
  git(root, "worktree", "add", "-q", "-b", "side", join(tmp, "side"))
  return root
}

function bareIn(folder: string): string {
  const nested = join(folder, "nested.git")
  init(nested, "--bare")
  return nested
}

/** A superproject holding a submodule, both with a commit. */
function submodule(): [string, string] {
  const top = join(tmp, "top")
  init(top, "-b", "main")
  git(top, "-c", "protocol.file.allow=always", "submodule", "add", "-q", work, "sub")
  git(top, "commit", "-q", "-m", "init")
  return [top, join(top, "sub")]
}

describe.skipIf(process.platform === "win32")("a push to a throwaway repository on this disk", () => {
  it("passes in its plain forms", () => {
    for (const command of ["git push origin main", "git push -u origin HEAD:main", "git push -q origin main 2>&1 | tail -3",
      "git push origin main 2>/dev/null; git push origin main", "git push origin"]) passes(command)
    passes(`cd ${work} && git push origin main`, tmp)
    passes(`git -C ${work} push origin main`, tmp)
    passes("git -C work push origin main", tmp)
    config(work, "remote.origin.url", `file://${bare}`)
    passes("git push origin main")
  })

  it("asks for an address that is not a plain local path", () => {
    for (const url of [`file://localhost${bare}`, `file://host${bare}`, `//server${bare}`, "\\\\server\\share\\bare.git",
      `host:${bare}`, `user@host:${bare}`, `ssh://host${bare}`, "https://example.com/x.git", "../bare.git",
      `ext::git-receive-pack ${bare}`, `file://${tmp}/work/../bare.git`, `file://${tmp}/bare%2egit`, join(tmp, "missing.git")]) {
      config(work, "remote.origin.url", url)
      held("git push origin main")
    }
  })

  it("judges every push address, rewrites applied", () => {
    const other = join(tmp, "other.git")
    init(other, "--bare")
    config(work, "--add", "remote.origin.pushurl", bare)
    config(work, "--add", "remote.origin.pushurl", other)
    passes("git push origin main")
    config(work, "--add", "remote.origin.pushurl", "https://example.com/x.git")
    held("git push origin main")
    config(work, "--unset-all", "remote.origin.pushurl")
    for (const key of ["insteadOf", "pushInsteadOf"]) {
      config(work, `url.https://example.com/.${key}`, `${tmp}/`)
      held("git push origin main")
      config(work, "--unset", `url.https://example.com/.${key}`)
    }
    writeFileSync(join(tmp, ".gitconfig"), `[url "https://example.com/"]\n\tpushInsteadOf = ${tmp}/\n`)
    held("git push origin main")
  })

  it("asks for a destination that belongs to a repository, runs something or is not bare", () => {
    const root = project()
    const nested = join(root, "nested.git")
    const inSide = join(tmp, "side", "nested.git")
    const inWork = join(work, "nested.git")
    for (const path of [nested, inSide, inWork]) init(path, "--bare")
    symlinkSync(nested, join(tmp, "link.git"))
    symlinkSync(join(root, ".git"), join(tmp, "gitlink.git"))
    for (const url of [root, join(root, ".git"), join(tmp, "side"), nested, inSide, join(tmp, "link.git"), join(tmp, "gitlink.git"), inWork]) {
      config(work, "remote.origin.url", url)
      held("git push origin main", work, root)
    }
    config(work, "remote.origin.url", join(root, ".git"))
    held("git push origin main")
    config(work, "remote.origin.url", nested)
    mkdirSync(join(root, "sub"))
    symlinkSync(join(root, "sub"), join(tmp, "sublink"))
    held(`git -C ${work} push origin main`, join(tmp, "sublink"))

    config(work, "remote.origin.url", bare)
    const hook = join(bare, "hooks", "post-receive")
    writeFileSync(hook, "#!/bin/sh\n")
    held("git push origin main")
    unlinkSync(hook)
    passes("git push origin main")
    config(bare, "core.hooksPath", "relative")
    held("git push origin main")
    config(bare, "--unset", "core.hooksPath")
    rmSync(join(bare, "refs"), { recursive: true })
    symlinkSync(join(work, ".git", "refs"), join(bare, "refs"))
    held("git push origin main")
  })

  it("asks for the checkout of a submodule and of its superproject, from a linked worktree too", () => {
    const [top, sub] = submodule()
    config(sub, "remote.origin.url", bare)
    passes("git push origin main", sub)
    const side = join(tmp, "subside")
    git(sub, "worktree", "add", "-q", "-b", "side", side)
    for (const folder of [sub, top]) {
      config(sub, "remote.origin.url", bareIn(folder))
      held("git push origin main", sub)
      held("git push origin main", side)
    }
  })

  it("asks for the checkout of a separate git dir, and from its linked worktree", () => {
    const checkout = join(tmp, "checkout")
    init(checkout, "-b", "main", "--separate-git-dir", join(tmp, "store"))
    git(checkout, "commit", "-q", "--allow-empty", "-m", "init")
    git(checkout, "remote", "add", "origin", bare)
    passes("git push origin main", checkout)
    const side = join(tmp, "sepside")
    git(checkout, "worktree", "add", "-q", "-b", "side", side)
    // from a linked worktree git records nowhere where the main checkout is
    held("git push origin main", side)
    config(checkout, "remote.origin.url", bareIn(checkout))
    held("git push origin main", checkout)
    held("git push origin main", side)
  })

  it("asks for the folder core.worktree names", () => {
    const elsewhere = join(tmp, "elsewhere")
    mkdirSync(elsewhere)
    config(work, "core.worktree", elsewhere)
    passes("git push origin main")
    config(work, "remote.origin.url", bareIn(elsewhere))
    held("git push origin main")
  })

  it("asks for an address that holds a control character or is not UTF-8", () => {
    // `get-url` prints it as two lines that both look harmless; git pushes to the joined path
    for (const separator of ["\n", "\r", "\t"]) {
      config(work, "remote.origin.url", `${bare}${separator}${bare}`)
      held("git push origin main")
    }
    config(work, "remote.origin.url", bare)
    config(work, "--add", "remote.origin.pushurl", `${bare}\n${bare}`)
    config(work, "--add", "remote.origin.pushurl", bare)
    held("git push origin main")
    config(work, "--unset-all", "remote.origin.pushurl")
    // a byte that is not UTF-8 decodes to U+FFFD, which may name another folder that exists
    init(join(tmp, "x\uFFFD.git"), "--bare")
    const file = join(work, ".git", "config")
    writeFileSync(file, Buffer.concat([readFileSync(file), Buffer.from(`[remote "origin"]\n\tpushurl = ${tmp}/x`), Buffer.from([0xff]), Buffer.from(".git\n")]))
    held("git push origin main")
  })

  it("asks for a folder git does not read as a repository", () => {
    const fake = join(tmp, "fake")
    mkdirSync(join(fake, "objects"), { recursive: true })
    mkdirSync(join(fake, "refs"))
    writeFileSync(join(fake, "HEAD"), "nothing\n")
    writeFileSync(join(fake, "config"), "[core]\n\tbare = true\n")
    config(work, "remote.origin.url", fake)
    held("git push origin main")
  })

  it("asks when the repository pushed from runs something or sends elsewhere", () => {
    for (const name of ["pre-push", "reference-transaction"]) {
      const hook = join(work, ".git", "hooks", name)
      writeFileSync(hook, "#!/bin/sh\n")
      held("git push origin main")
      unlinkSync(hook)
    }
    for (const [key, value] of [["core.hooksPath", "relative"], ["remote.origin.receivepack", "sh x"], ["remote.origin.vcs", "hg"],
      ["remote.origin.push", "+refs/heads/*:refs/heads/*"], ["remote.origin.mirror", "false"],
      ["push.recurseSubmodules", "on-demand"], ["submodule.recurse", "true"]]) {
      config(work, key, value)
      held("git push origin main")
      config(work, "--unset", key)
    }
    passes("git push origin main")
    for (const where of [work, bare]) {
      config(where, "hook.mirror.command", "sh mirror.sh")
      held("git push origin main")
      config(where, "--unset", "hook.mirror.command")
    }
  })

  it("asks when the command changes what is read, wraps the push or expands", () => {
    const away = join(tmp, "away")
    init(away, "-b", "main")
    git(away, "remote", "add", "origin", "https://example.com/x.git")
    for (const command of [`cd ${away} && git push origin main`, `git -C ${away} push origin main`,
      "git -c remote.origin.pushurl=https://example.com/x.git push origin main",
      `git --git-dir=${away}/.git push origin main`, `git --git-dir ${away}/.git push origin main`,
      "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=remote.origin.pushurl GIT_CONFIG_VALUE_0=x:y git push origin main",
      `GIT_DIR=${away}/.git git push origin main`, `HOME=${away} git push origin main`, "export GIT_DIR=x; git push origin main",
      "git remote set-url origin https://example.com/x.git && git push origin main",
      "git config remote.origin.pushurl x:y; git push origin main", "echo x > .git/config; git push origin main",
      "git push origin main > .git/config", "git push origin main & git remote set-url origin x:y",
      "git push origin main | tee .git/config", "cd nowhere && git push origin main", "cd /nowhere; git push origin main",
      "cd .. && git push origin main", "sh -c 'git push origin main'", 'bash -c "git push origin main"', "env git push origin main",
      "sudo git push origin main", "xargs git push origin main", "timeout 5 git push origin main", "eval git push origin main",
      "command git push origin main", "/usr/bin/git push origin main", "(git push origin main)", "git push $REMOTE main",
      'git push "origin" main', "git push origin main $(true)", "git push orig\\\nin main", "git push origin main # x",
      "if true; then git push origin main; fi", "bash <<EOF\ngit push origin main\nEOF"]) held(command)
  })

  it("keeps the answer of every other push form", () => {
    for (const command of [`git push ${bare} main`, "git push", "git push --all origin", "git push --receive-pack=x origin main",
      "git push --no-verify origin main", "git push --tags origin", "git push origin v1.2.3", "git push --force-with-lease origin main",
      "git push -d origin main", "git push origin :main", "git send-pack origin main"]) held(command)
    for (const command of ["git push --force origin main", "git push -f origin main", "git push origin +main", "git push --mirror origin",
      "git push origin main && git push -f origin main"]) held(command, work, null, "deny")
  })

  it("asks under an inherited GIT_ variable or a spent budget", () => {
    expect(pushesOnlyHere(env, "git push origin main", work, null)).toBe(true)
    expect(pushesOnlyHere(env, "git push origin main", work, null, 0)).toBe(false)
    for (const name of ["GIT_DIR", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_COUNT", "GIT_EXEC_PATH"]) {
      expect(pushesOnlyHere({ ...env, [name]: "x" }, "git push origin main", work, null), name).toBe(false)
    }
  })

  it("passes through execute.before, and not through the permission fallback, whose directory is a guess", () => {
    const wired = guard(environment(), work)
    const call: ToolCall = { tool: "shell", sessionID: "ses_p", input: { command: "git push origin main", workdir: work } }
    expect(() => wired.tool(call)).not.toThrow()
    const event = { sessionID: "ses_q", action: "bash", resources: ["git push origin main"], effect: "allow" as const }
    wired.evaluate(event)
    expect(event.effect).toBe("deny")
  })
})
