import { Plugin } from "@opencode/plugin"

export default Plugin.define({
  id: "quenching-guard",
  async setup() {
    // As guardas se registram nas tarefas seguintes; o motor já vive em `judge.ts`.
  },
})
