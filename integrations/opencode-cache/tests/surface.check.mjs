/**
 * The security contour, read in the code: no network, one process (`cq`), one place that writes, no log,
 * and nothing for the model but the handoff a person asks for.
 *
 *   node integrations/opencode-cache/tests/surface.check.mjs
 */
import { readdirSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { fileURLToPath } from "node:url"

const root = fileURLToPath(new URL("..", import.meta.url))
const read = (file) => readFileSync(join(root, file), "utf8")
const files = readdirSync(join(root, "src"), { recursive: true }).map((file) => `src/${file.replaceAll("\\", "/")}`).filter((file) => /\.tsx?$/.test(file))
const fail = []
const rule = (pattern, allowed, what) => {
  for (const file of files) if (pattern.test(read(file)) && !allowed.includes(file)) fail.push(`${file}: ${what}`)
}
rule(/\bfetch\s*\(|XMLHttpRequest|WebSocket|node:(https?|net|tls)\b|https?:\/\//, [], "network")
rule(/node:child_process|\bspawn\s*\(|\bexec(File|Sync)\w*\s*\(/, ["src/cq.ts"], "a process outside src/cq.ts")
rule(/\bshell\s*:\s*true/, [], "shell: true")
rule(/\bconsole\./, [], "log")
rule(/from "node:fs\/promises"/, ["src/index.ts"], "files outside src/index.ts")
rule(/\beval\s*\(|new Function\s*\(/, [], "dynamic code")

const server = read("src/index.ts")
const reached = (pattern) => [...new Set([...server.matchAll(pattern)].map((m) => m[1]))].sort().join()
if (reached(/\bctx\.(\w+)/g) !== "event,experimental,model,rpc,session,storage") fail.push(`src/index.ts reaches ctx: ${reached(/\bctx\.(\w+)/g)}`)
if (reached(/\bctx\.session\.(\w+)/g) !== "compact,context,create,generate,get,hook,prompt") fail.push(`src/index.ts reaches ctx.session: ${reached(/\bctx\.session\.(\w+)/g)}`)
if (reached(/\.hook\("([^"]+)"/g) !== "prompt") fail.push("src/index.ts hooks more than the prompt")
// Outside the global mode the command is in neither the palette nor the `/` completion, and goes to the model as text.
if (!read("src/tui.tsx").includes('mode: "global"')) fail.push("src/tui.tsx: the command is outside the global mode")
// The window has no network, process or file of its own: only the plugin's RPC.
if (/\bfetch\s*\(|XMLHttpRequest|WebSocket|https?:\/\/|\brequire\s*\(\s*["']node:|GetService\(\s*["'](Http|Process|Workspace|Terminal|Secrets|Composer)["']|RequestAsync/.test(read("gui/init.js"))) fail.push("gui/init.js leaves the RPC's contour")
if (fail.length) {
  console.error(`FALHOU:\n${fail.join("\n")}`)
  process.exit(1)
}
console.log("surface: ok")
