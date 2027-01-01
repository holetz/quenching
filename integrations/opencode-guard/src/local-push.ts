/**
 * The one place the guard answers less, the twin of `pushes_only_here` in `guard-shell.py`: the plain-push
 * refusal is dropped when EVERY push address of the remote is a bare repository on this disk that belongs to
 * no registered worktree. It shares no code with the shell readings, which guess generously to deny; this one
 * reads a very small language, and anything outside it, or anything git does not answer, keeps the refusal.
 * It is the only part of the plugin that starts a process: git itself applies `insteadOf` and the includes.
 */
import { execFileSync } from "node:child_process"
import { accessSync, constants, existsSync, lstatSync, statSync } from "node:fs"
import { basename, dirname, isAbsolute, join } from "node:path"
import { realPath } from "./probe.ts"

const LOCAL_COMMAND = /^[A-Za-z0-9 \t\n_./@:+=,&|;-]+$/
const LOCAL_DROPPED = /(?<![^ \t\n])(?:2>&1|2>\/dev\/null|>\/dev\/null)(?![^ \t\n;&|])/g
const LOCAL_OPERATOR = /(&&|[;\n|])/
const LOCAL_FLAGS = ["-u", "--set-upstream", "-q", "--quiet", "-v", "--verbose", "--progress"]
const LOCAL_NAME = /^[A-Za-z0-9_][A-Za-z0-9_./-]*$/
const LOCAL_REF = /^[A-Za-z0-9_][A-Za-z0-9_./@-]*(?::[A-Za-z0-9_][A-Za-z0-9_./@-]*)?$/
const LOCAL_ENV = /^GIT_(?:EDITOR|SEQUENCE_EDITOR|PAGER|TERMINAL_PROMPT|ASKPASS|OPTIONAL_LOCKS|(?:AUTHOR|COMMITTER)_(?:NAME|EMAIL|DATE))$/
const RECEIVE_HOOKS = ["pre-receive", "update", "post-receive", "post-update", "reference-transaction",
  "push-to-checkout", "proc-receive", "pre-auto-gc"]
const SEND_HOOKS = ["pre-push", "reference-transaction"] // git-lfs uploads from `pre-push`, wherever it is set to
const OFF = ["", "no", "false", "off", "0", "check"]
const CONTROL = /[\x00-\x1f\x7f]/
/** All git calls together, in ms. */
export const LOCAL_BUDGET = 5_000

type Environment = Record<string, string | undefined>
type Git = (...args: string[]) => string | null
type Config = Map<string, string>

const isDirectory = (path: string): boolean => statSync(path, { throwIfNoEntry: false })?.isDirectory() ?? false
const entry = (path: string) => lstatSync(path, { throwIfNoEntry: false })
const climbs = (path: string): boolean => path.split("/").includes("..")
/** `os.path.join`: an absolute part starts over, and nothing is normalised. */
const under = (base: string, path: string): string => (isAbsolute(path) ? path : `${base}/${path}`)

/** Whether `path`, or a folder above it as git reaches it, holds a `.git`. */
function inRepository(path: string): boolean {
  let folder = realPath(path)
  while (folder !== null) {
    if (existsSync(join(folder, ".git"))) return true
    if (dirname(folder) === folder) break
    folder = dirname(folder)
  }
  return false
}

/** `[directory, remote]` of each push of a command made only of `cd <absolute path>`,
 *  `git [-C <path>] push <remote> [ref...]` and `| tail`/`| head`; null for anything else. */
function localPushes(command: string, start: string): Array<[string, string]> | null {
  const text = command.replace(LOCAL_DROPPED, "")
  if (!LOCAL_COMMAND.test(text)) return null
  const parts = text.split(LOCAL_OPERATOR)
  const pushes: Array<[string, string]> = []
  let directory = start
  let piped = false
  for (let index = 0; index < parts.length; index += 2) {
    const words = parts[index].split(/[ \t\n]+/).filter(Boolean)
    const before = index ? parts[index - 1] : ""
    const after = parts[index + 1]
    if (parts[index].includes("&")) return null
    if (!words.length) {
      if (before === "|" || before === "&&" || after === "|" || after === "&&") return null
      continue
    }
    if (before === "|") {
      if (!["tail", "head"].includes(words[0]) || !/^(?:-n ?)?-?\d*$/.test(words.slice(1).join(" "))) return null
      piped = true
      continue
    }
    if (after === "|" && words[0] !== "git") return null
    if (words[0] === "cd") {
      if (piped || words.length !== 2 || !words[1].startsWith("/") || climbs(words[1]) || !isDirectory(words[1])) return null
      accessSync(words[1], constants.X_OK)
      directory = words[1]
      continue
    }
    if (words[0] !== "git") return null
    let place = directory
    let rest = words.slice(1)
    while (rest.length > 1 && rest[0] === "-C") {
      if (climbs(rest[1]) || rest[1].startsWith("-")) return null
      place = under(place, rest[1])
      rest = rest.slice(2)
    }
    if (rest[0] !== "push") return null
    const args = rest.slice(1)
    const names = args.filter((arg) => !arg.startsWith("-"))
    if (args.some((arg) => arg.startsWith("-") && !LOCAL_FLAGS.includes(arg)) || !names.length ||
      !LOCAL_NAME.test(names[0]) || !names.slice(1).every((ref) => LOCAL_REF.test(ref))) return null
    pushes.push([place, names[0]])
  }
  return pushes.length ? pushes : null
}

/** The configuration git reads there, every scope and include applied: the last value of each key. */
function localConfig(git: Git, ...where: string[]): Config | null {
  const out = git(...where, "config", "--list", "-z")
  if (out === null) return null
  const entries = out.split("\0").filter(Boolean).map((item): [string, string] => {
    const at = item.indexOf("\n")
    return at < 0 ? [item, "true"] : [item.slice(0, at), item.slice(at + 1)]
  })
  // `get-url` prints one address per line, so one holding a line break reads as two harmless ones;
  // every value counts, not only the last one of a key
  if (entries.some(([key, value]) => /^(?:remote|url)\./.test(key) && CONTROL.test(key + value))) return null
  return new Map(entries)
}

/** The checkouts and common git folders of the repository of each place, and of the superprojects above it;
 *  null when one of them cannot be read for certain. `git worktree list` names the git folder, not the main
 *  checkout, where that folder is not `<checkout>/.git`: a submodule, `--separate-git-dir`. */
function protectedFolders(git: Git, places: Array<string | null>): string[] | null {
  const found: string[] = []
  const queue = [...places]
  const seen = new Set<string>()
  const line = (out: string): string => out.replace(/\n$/, "")
  while (queue.length) {
    const place = queue.shift()!
    if (place === null) continue
    const real = realPath(place)
    if (real === null || seen.has(real) || !inRepository(place)) continue
    seen.add(real)
    const listed = git("-C", place, "worktree", "list", "--porcelain", "-z")
    const common = git("-C", place, "rev-parse", "--path-format=absolute", "--git-common-dir")
    const own = git("-C", place, "rev-parse", "--absolute-git-dir")
    const config = localConfig(git, "-C", place)
    if (listed === null || common === null || own === null || config === null) return null
    const store = realPath(line(common))
    if (store === null) return null
    for (const item of listed.split("\0")) if (item.startsWith("worktree ")) found.push(item.slice("worktree ".length))
    found.push(store)
    const top = git("-C", place, "rev-parse", "--show-toplevel") // none inside a git folder
    if (top !== null) {
      const above = git("-C", place, "rev-parse", "--show-superproject-working-tree")
      if (above === null) return null
      found.push(line(top))
      if (above) queue.push(line(above))
    }
    let main = config.get("core.worktree")
    if (main !== undefined) {
      if (main.startsWith("~") || main.startsWith("%")) return null // git expands these
      main = under(store, main)
      found.push(main)
      queue.push(main)
    } else if (basename(store) !== ".git" && config.get("core.bare")?.toLowerCase() !== "true" &&
      (top === null || realPath(line(own)) !== store)) {
      return null // git records the main checkout nowhere
    }
  }
  return found
}

/** Whether a push address is a bare repository on this disk that no protected folder holds and that runs
 *  nothing on what it receives. */
function throwaway(git: Git, address: string, guarded: string[]): boolean {
  const path = address.startsWith("file://") ? address.slice("file://".length) : address
  if (!path.startsWith("/") || path.startsWith("//") || address.includes("%") || climbs(path)) return false
  const real = realPath(path)
  if (real === null) return false
  const inside = (name: string): string => join(real, name)
  // git's own reading of the folder: another one, as `<path>.git`, is never tried in its place
  if (git(`--git-dir=${real}`, "rev-parse", "--git-dir") === null ||
    !["objects", "refs"].every((name) => isDirectory(inside(name))) ||
    ["HEAD", "config", "objects", "objects/pack", "refs", "refs/heads", "refs/tags", "packed-refs"]
      .some((name) => entry(inside(name))?.isSymbolicLink()) ||
    [".git", "commondir", "worktrees"].some((name) => entry(inside(name)))) return false
  const config = localConfig(git, `--git-dir=${real}`)
  if (config === null || config.get("core.bare")?.toLowerCase() !== "true" || config.has("core.worktree") ||
    config.has("core.alternaterefscommand") || configuredHooks(config)) return false
  const hooks = config.get("core.hookspath")
  if (hooks !== undefined && !hooks.startsWith("/")) return false
  if (RECEIVE_HOOKS.some((name) => entry(join(hooks ?? inside("hooks"), name)))) return false
  const roots = guarded.flatMap((root) => statSync(root, { bigint: true, throwIfNoEntry: false }) ?? [])
  let folder = real
  for (;;) {
    const here = statSync(folder, { bigint: true })
    if (roots.some((root) => root.dev === here.dev && root.ino === here.ino)) return false
    if (dirname(folder) === folder) return true
    folder = dirname(folder)
  }
}

/** A hook declared in the configuration (`hook.<name>.command`), which has no file to find. */
const configuredHooks = (config: Config): boolean => [...config.keys()].some((key) => key.startsWith("hook."))

/** Whether the repository pushed from runs no hook of its own on a push. */
function sendsQuietly(git: Git, place: string, config: Config): boolean {
  const common = git("-C", place, "rev-parse", "--git-common-dir")
  const hooks = config.get("core.hookspath")
  if (common === null || (hooks !== undefined && !hooks.startsWith("/")) || configuredHooks(config)) return false
  const folder = hooks ?? `${under(place, common.replace(/\n$/, ""))}/hooks`
  return !SEND_HOOKS.some((name) => entry(join(folder, name)))
}

/** Whether every push of `command` reaches only throwaway repositories on this disk. False on any doubt,
 *  an error included. */
export function pushesOnlyHere(
  env: Environment, command: string, directory: string | null, project: string | null, budget = LOCAL_BUDGET,
): boolean {
  try {
    if (process.platform === "win32" || directory === null || !isAbsolute(directory) ||
      Object.keys(env).some((name) => name.startsWith("GIT_") && !LOCAL_ENV.test(name))) return false
    const pushes = localPushes(command, directory)
    if (pushes === null) return false
    const deadline = Date.now() + budget
    const git: Git = (...args) => {
      const left = deadline - Date.now()
      if (left <= 0) return null
      try {
        const out = execFileSync("git", args, { env: env as NodeJS.ProcessEnv, encoding: "utf-8", timeout: left, stdio: ["ignore", "pipe", "ignore"] })
        return out.includes("\uFFFD") ? null : out // a byte that is not UTF-8 names another path once decoded
      } catch {
        return null
      }
    }
    for (const [place, remote] of pushes) {
      const config = localConfig(git, "-C", place)
      const remotes = git("-C", place, "remote")
      if (!inRepository(place) || config === null || remotes === null || !remotes.split("\n").includes(remote) ||
        !sendsQuietly(git, place, config) ||
        ["receivepack", "vcs", "push", "mirror"].some((key) => config.has(`remote.${remote}.${key}`)) ||
        ["push.recursesubmodules", "submodule.recurse"].some((key) => !OFF.includes((config.get(key) ?? "").toLowerCase()))) return false
      const addresses = git("-C", place, "remote", "get-url", "--push", "--all", remote)
      const guarded = protectedFolders(git, [place, directory, project])
      if (!addresses || guarded === null ||
        !addresses.replace(/\n$/, "").split("\n").every((address) => throwaway(git, address, guarded))) return false
    }
    return true
  } catch {
    return false
  }
}
