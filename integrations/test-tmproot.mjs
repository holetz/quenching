/**
 * The scratch root of the OpenCode plugins' tests, decided here and nowhere else. Loaded for its
 * effect: by the check files that create temporary files, and by the guard's `vitest.config.ts`.
 *
 * A `TMPDIR` the caller chose wins; otherwise `scripts.toolchain.tmproot` picks the root, as it does
 * for the Python suite. The run gets one folder inside it, removed when the process exits.
 */
import { execFileSync } from "node:child_process"
import { mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"

const REPO = fileURLToPath(new URL("..", import.meta.url))

// `tempfile.tempdir` is set first: `gettempdir()` would otherwise write a probe file in the system folder.
const ASK = `import sys, tempfile
tempfile.tempdir = sys.argv[1]
from scripts.toolchain import tmproot
found = tmproot.resolve()
if found.notice: print(found.notice, file=sys.stderr)
print(found.path)`

function root() {
  if (process.env.TMPDIR) return process.env.TMPDIR
  const system = tmpdir()
  try {
    return execFileSync("python3", ["-c", ASK, system], { cwd: REPO, encoding: "utf-8" }).replace(/\r?\n$/, "")
  } catch (error) {
    if (process.env.QUENCHING_TEST_TMPDIR) throw error
    return system
  }
}

const scratch = mkdtempSync(join(root(), "quenching-ts-"))
for (const key of ["TMPDIR", "TEMP", "TMP"]) process.env[key] = scratch
process.on("exit", () => {
  try {
    rmSync(scratch, { recursive: true, force: true })
  } catch {
    // Windows refuses to remove a working directory; a leftover must not turn a green run red.
  }
})
