// The conversation row the handoff reads; `src/handoff.ts` maps OpenCode's session context into it.
export type ToolUse = { tool: string; input: unknown; isError?: boolean }
export type SessionMessage = { role: string; text: string; toolUses: ToolUse[] }
