# Setup PR body

Used for the setup PR (`setup/baton`) and for contract syncs
(`setup/sync-<version>`). No `Closes` or Probes line: lint
exempts `setup/*` heads.

```markdown
## Summary

Installs the agent contract (baton): `AGENTS.md`, `docs/agents/`,
`tools/agents/`, the `bt-` skills and the contract workflow.

- **Contract version:** <n.n> (master commit <hash>)
- **Verify command:** `<command>`
- **Merge:** the owner merges this PR on GitHub. The contract applies only
  once it's merged; agents don't merge it.

— <role> · <harness> · <model>
```
