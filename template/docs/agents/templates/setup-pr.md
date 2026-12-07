# Setup PR body

Used for the setup PR (`setup/baton`) and for contract syncs
(`setup/sync-<version>`); the commands are in `tools/agents/setup/README.md`. No `Closes` or Probes line: lint
exempts `setup/*` heads from the ticket rules, not from the `— orchestrator` last line.

Install:

```markdown
## Summary

Installs the agent contract (baton): `AGENTS.md`, `docs/agents/`,
`tools/agents/`, the `bt-` skills and the contract workflow.

- **Contract version:** <n.n> (master commit <hash>)
- **Verify command:** `<command>` → <passes now | what fails>
- **Machine:** <what `survey` found missing or off, and what was installed with the owner's OK; "all present" if nothing>
- **Checked:** <what `check` found; each warning with what was done about it>
- **Notifications:** <`notify_command`, or "none">
- **Resume command:** <`resume_command` and its `[verified: <command>]` or `[unverified]` mark, or "unset">
- **Harnesses:** <each harness, its headless command, and its smoke-test result as recorded in `project.md`; what failed and what was done>
- **Extras:** <each extra enabled, for which roles, and its smoke-test result; "none" if none. Say if anything was installed globally (only with the owner's OK) or the Context7 key is unset>
- **Setup record:** <`setup_mode`, labels applied, `small_fixes_spec`, CI workflow if added>
- **Open for the owner:** <what the close asked of them: the guard confirmation when no role is headless; `CODING_STANDARDS.md` empty, so reviews give only advisory smells>
- **After it lands:** a newer contract arrives as a `setup/sync-<version>` PR; `ticket.py merge` merges `main` into every open `spec/*` and `batch/*` branch.
- **Merge:** the owner merges this PR on GitHub. The contract applies only
  once it's merged; agents don't merge it.

— orchestrator
```

Sync:

```markdown
## Summary

Syncs the agent contract (baton) from <from> to <to> (master commit <hash>).

- **Bump:** MINOR | MAJOR. For MAJOR: the owner approved applying it
  (<where, when>).
- **What changed:** one line per DESIGN.md entry between the two versions.
- **Verify command:** `<command>` → <result>
- **Untouched:** `docs/agents/project.md` and `CODING_STANDARDS.md`
  (project-owned). `project.json` only gains missing template keys (a renamed key keeps its
  value) and loses retired ones, and `.gitignore` gains missing entries; list each in the PR.
- **After it lands:** `ticket.py merge` merges `main` into every open `spec/*` and
  `batch/*` branch.
- **Merge:** a fresh reviewer approves; the orchestrator runs `ticket.py
  merge <pr>` (MAJOR: add `--owner-go-ahead '<the owner's words>'`).

— orchestrator
```
