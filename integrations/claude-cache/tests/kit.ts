// The suite's one test limit. The kit's 5 s default is wall-clock, and `claude plugin test` runs
// outside the pytest slot sharing, so a host loaded by parallel gates trips it on any test.
// Every test file imports `test` from here instead of the kit; a test's own `timeoutMs` still wins.
import { test as kitTest } from 'claude-code/testing'

export const SUITE_TIMEOUT = 60_000

export const test = ((name: string, a: unknown, b?: unknown) =>
  typeof a === 'function'
    ? (kitTest as Function)(name, { timeoutMs: SUITE_TIMEOUT }, a)
    : (kitTest as Function)(name, { timeoutMs: SUITE_TIMEOUT, ...(a as object) }, b)) as typeof kitTest
