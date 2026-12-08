// Baton's OpenCode plugin (OpenCode v2.4): the two hooks template/.claude/settings.json gives Claude Code.
// Baton's own Python does the work, so both harnesses refuse and report the same way.
// Every step fails open: no tools/agents/, no python3 or a crashed script never stops a session.
import { Plugin } from "@opencode/plugin"
import { spawnSync } from "node:child_process"
import { existsSync } from "node:fs"
import { join } from "node:path"

const python = (cwd, args, input) => spawnSync("python3", args, { cwd, input, encoding: "utf8", timeout: 20000 })

export default Plugin.define({
  id: "baton",
  async setup(ctx) {
    // The launch directory can be a subfolder; tools/agents lives at the git root.
    const root = ctx.location.project?.directory ?? ctx.location.directory
    const guard = join(root, "tools/agents/guard/claude_pretooluse.py")
    const setup = join(root, "tools/agents/setup")
    if (!existsSync(guard) || !existsSync(setup)) return

    // OpenCode's bash tool is `shell`. The hook script reads Claude's JSON and exits 2 to refuse,
    // so one script serves both; only a throw stops the call, and its message is what the agent reads.
    await ctx.tool.hook("execute.before", (event) => {
      const command = event.input?.command
      if (event.tool !== "shell" || typeof command !== "string") return
      const r = python(root, [guard], JSON.stringify({ tool_name: "Bash", tool_input: { command }, cwd: root }))
      if (r.status === 2) throw new Error((r.stderr || "refused by Baton's guard").trim())
    })

    // OpenCode has no session-start hook. `context` runs before every model request with a system prompt
    // rebuilt each time, so append every time and run the check once per session. The check exits 1
    // when something fails, but its stdout is still the report the agent needs.
    const notes = new Map()
    await ctx.session.hook("context", (event) => {
      if (!notes.has(event.sessionID)) {
        const r = python(root, [setup, "check", "--quick", "--harness", "OpenCode"])
        notes.set(event.sessionID, (r.stdout || "").trim())
      }
      const text = notes.get(event.sessionID)
      if (text) event.system.push({ type: "text", text }) // a bare string is ignored
    })
  },
})
