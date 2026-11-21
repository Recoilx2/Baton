# Triage roles and labels

Reference for `bt-triage`: load this when you need to name a category or state. The procedure you follow on every issue stays in `SKILL.md`.

## Who decides

The **maintainer** is the orchestrator for routine calls: is it a bug, can it be reproduced, which template. Product calls ("is this even wanted?", "how should it behave?") belong to the owner: file them as a decision ticket (`docs/agents/templates/decision.md`, via `ticket.py new --from <n>`) with your recommendation.

## Categories (exactly one)

- `bug`: something is broken.
- `enhancement`: new feature or improvement.

## States (exactly one)

- `needs-triage`: maintainer needs to evaluate.
- `needs-info`: waiting on an owner decision.
- `ready-for-agent`: fully specified, ready for an AFK agent.
- `ready-for-human`: the owner decides or does it.
- `wontfix`: will not be actioned.

For a PR, the same states read against the attached code: `ready-for-agent` means a brief is filed and an agent should take the next step on the diff; `ready-for-human` means the owner decides.

Every triaged issue carries exactly one category role and one state role. If state roles conflict, resolve that before anything else; a product conflict goes to the owner.

## Label table

| Role in triage | Label | Meaning |
|---|---|---|
| `needs-triage` | `needs-triage` | Not yet triaged; no status yet |
| `needs-info` | `needs-info` | Waiting on an owner decision |
| `ready-for-agent` | `ready-for-agent` | Matches its template; startable |
| `ready-for-human` | `ready-for-human` | Agents stop; the owner decides |
| `wontfix` | `wontfix` | Won't be worked on |
| category: bug | `bug` | Raw issue: something is broken |
| category: enhancement | `enhancement` | Raw issue: new behaviour requested |

The strings are mapped in `docs/agents/triage-labels.md`; full label rules are in `docs/agents/contract.md`. If the mapping file is missing, run `python3 tools/agents/setup.py check`.

## State transitions

An unlabelled issue normally goes to `needs-triage` first; from there it moves to `needs-info`, `ready-for-agent`, `ready-for-human` or `wontfix`. A `needs-info` issue resumes triage once the owner has answered its decision ticket. Move statuses only with `python3 tools/agents/ticket.py set <n> <status> --note "<why>"`; `ticket.py` refuses moves the contract doesn't allow (**Labels** in `docs/agents/contract.md`).
