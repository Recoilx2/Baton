---
name: bt-wizard
description: "Generate an interactive bash wizard that walks a human through steps only they can perform. Use for provisioning, API keys (for example before a paid run), credentials or CI secrets, an unfamiliar dashboard, or a one-off migration, or when a ticket or handoff says a step needs a human. Not for steps the agent can do itself."
---
<!-- Derived from mattpocock/skills skills/engineering/wizard/SKILL.md; now a Baton fork. -->

# Wizard

A **wizard** is a bash script that walks a human through a manual procedure that's tedious to do by hand and tedious to re-explain to an AI every time. It opens each URL, says what to click and copy, captures the values, writes them where they belong, confirms at every stage, and shows the stages left.

**Secrets never land in a file inside the repo, not even a gitignored `.env`:** they go to the secret store, the harness environment's env file outside the repo, or GitHub secrets. When the owner has no API keys yet for a paid run, this is how they get set up.

[template.sh](template.sh) already provides the UX: progress, confirmation gates, cross-platform URL opening (including WSL), hidden secret entry, idempotent upserts into an env file outside the repo, `gh secret`/`gh variable` writes and a closing summary. **Your job is only to scope the procedure and author its stages.** Never hand-edit the library above the `STAGES` marker.

A wizard is ephemeral: saved in `.work/` (`.work/tickets/<n>/` for a ticket), deleted when the job is done, never committed with values filled in. If the owner wants a repeatable setup path, commit a copy that captures every value at run time and holds none.

## Process

1. **Scope the procedure.** Read the repo first, don't ask cold: for setup, `.env.example`, the README, `docker-compose*`, framework config and `.github/workflows/*` (every `secrets.*` or `vars.*` is a value to produce); for a migration, the current state, the target and the irreversible actions between. Show the owner the ordered stages and the values each produces; they may add, drop or reorder. Done when each captured value has (a) where the human gets it, (b) where it's written (secret store, env file outside the repo, a GitHub secret, or nowhere) and (c) whether it's secret or public.
2. **Map each stage's journey** precisely: the URL, what to do there, where the value shows ("Dashboard → Developers → API keys → Reveal test key → copy"). Where you don't know the current UI or exact command, say so and check the docs or ask; never invent steps.
3. **Author it.** Copy `template.sh` into `.work/`, replace the example with one `stage` per step in dependency order, using the helpers (`stage`, `say`/`step`, `open_url`, `ask`/`ask_secret`, `write_env`, `set_secret`/`set_var`, `pause`/`confirm`). Set `TOTAL_STAGES` and `ENV_FILE` (outside the repo; `write_env` refuses a path inside it). Open the URL before asking for its value, `ask_secret` for anything secret, `set_secret` only what CI needs, `confirm` before anything irreversible. Each `stage` clears the screen, so keep it to one focused task.
4. **Verify and hand off.** `bash -n`, `shellcheck` if available, `chmod +x`. Don't run it end to end (it opens browsers and blocks on input); trace it: every value from step 1 is captured and lands where planned, none in the repo, every `set_secret` name matches a `secrets.*` reference in CI. Tell the owner the absolute path to run it.
