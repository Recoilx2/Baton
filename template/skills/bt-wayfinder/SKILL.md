---
name: bt-wayfinder
description: "Plan work too big for one agent session as a shared map of decision tickets on GitHub, resolved one at a time until the way is clear. Use when a fuzzy idea spans more decisions or slices than one spec holds, or when handed a wayfinder:map issue."
---
<!-- Derived from mattpocock/skills skills/engineering/wayfinder/SKILL.md; now a Baton fork. -->

A loose idea has arrived, wrapped in fog: the way to the **destination** isn't visible yet. Wayfinding finds that way rather than charging at the destination. It charts a **shared map** on the issue tracker, then works its **decision tickets** (questions whose resolution is a decision, not a slice of build work) one at a time until the route is clear.

Name the destination first; it shapes every ticket: a spec to hand off, a decision to lock before planning, or a change made in place such as a data migration. This is **planning**: the map is done when nothing is left to decide before someone does the thing. The pull to just do the work means you've reached the edge of the map; an effort's **Notes** may override this.

**Refer by name.** In everything the owner reads, name a map or ticket by its title, never a bare number; the link wraps the name.

## The map

One issue labelled `wayfinder:map`, the canonical artifact; its tickets are its sub-issues. It is an **index**: a decision lives in exactly one place, its ticket, and the map only gists and links it. Create it with `python3 tools/agents/ticket.py new --label wayfinder:map --title … --file …`.

```markdown
## Destination
<what reaching the end looks like, in one or two lines; every session orients to it first>

## Notes
<domain; skills every session should consult; standing preferences>

## Decisions so far
- [<closed ticket title>](link): <one-line gist of the answer>

## Not yet specified
<in-scope fog you can't ticket yet>

## Out of scope
<work ruled beyond the destination; never graduates>
```

Open tickets aren't listed; they are the open sub-issues.

## Tickets

Each is a sub-issue of the map, filed `ticket.py new --parent <map> --label wayfinder:<type> --blocked-by <n>,<n>`, blockers first, so every blocking edge names a real issue (`ticket.py block <n> --by <m>` adds an edge onto an existing one). The body is `## Question` and the decision or investigation to resolve No template, no `Type:` line, and no status label such as `ready-for-agent`: the `wayfinder:*` labels are their only labels, and they are exempt from the status count.

**Claim first** with `ticket.py claim <n>`, before any work: a signed "Claimed" comment, never an assignee. Blocking uses GitHub's native dependencies. The **frontier** is the open children with no open blocker and no active claim; first in map order wins.

Each ticket is **HITL** (worked with the owner, who speaks for themselves; an agent that answers its own questions has broken this) or **AFK**:

- **Research** (AFK): facts a decision waits on, from docs, APIs or local sources. A subagent uses `bt-research`.
- **Prototype** (HITL): a cheap rough artifact to react to, via `bt-prototype`, linked as an asset. For "how should it look or behave".
- **Grilling** (HITL): conversation, the default. Use `bt-grilling` and `bt-domain-modeling`.
- **Task** (HITL or AFK): manual work that must happen before a decision can be made (signing up to judge an API, provisioning access, moving data to see its shape). The one type that does rather than decides. The agent does it alone where it can; otherwise it hands the owner a precise checklist. The answer records what was done and the facts later tickets depend on, never secrets.

## Fog of war

The map is deliberately incomplete. **Not yet specified** holds decisions you can tell are coming but can't pin down because they hang on open questions; resolving a ticket graduates whatever becomes specifiable into tickets, until none remain.

**Fog or ticket?** Can you state the question precisely now (not answer it)? Sharp but blocked: ticket. Can't phrase it sharply: fog, loosely written and not pre-sliced; one patch may become several tickets, or none.

**Out of scope** is scope, not sharpness: work past the destination. It never graduates; it returns only if the destination is redrawn, as a fresh effort. When an existing ticket turns out to sit past the destination, close it (`ticket.py close <n> --reason not-planned --note …`) and leave one line in **Out of scope**: the gist, why, and the link. It stays out of Decisions so far, which records the route walked.

## Invocation

**Never resolve more than one ticket per session**, except research.

### Chart the map

1. **Name the destination** with `bt-grilling` and `bt-domain-modeling`; it fixes the scope.
2. **Map the frontier.** Grill again, breadth-first: fan out across the space, surfacing the open decisions and the first steps takeable now. If no fog appears (the way is clear within one spec and the lint limits), you don't need a map: go on to `bt-to-spec` and `bt-to-tickets`, or one slice ticket for a small change.
3. **Create the map**, then the tickets you can specify now, blockers first. Everything else stays in the fog.
4. **Fire the research subagents**: one fresh subagent per `research` ticket, in parallel, using `bt-research`, committing under `docs/research/` on a throwaway `research/<name>` branch (pushed, no PR, never merged, deleted once its findings are on main), with a link from the ticket.
5. Stop. Charting is one session's work and resolves nothing.

### Work through the map

Invoked with a map; a ticket is optional, and without one you pick the next decision, not the owner.

1. Load the map, not every ticket body.
2. Take the named ticket, or the first on the frontier, and **claim it**.
3. Resolve it as its `wayfinder:<type>` label says (read the label; the body never states the type). Fetch any related or closed ticket on demand (`gh issue view <n>`) and use the skills the Notes name. In doubt, grill.
4. **Record it.** Post the signed answer (`ticket.py note <n> --keyword Resolution --file <answer>`), then `ticket.py close <n> --reason completed --answer <comment URL>` (add `--findings <link>` for research), append a one-line pointer to Decisions so far, and cherry-pick a research finding onto the next spec branch.
5. File newly surfaced tickets (blockers first) and graduate fog the answer made specifiable, deleting it from Not yet specified. Rule out of scope any ticket the answer shows is past the destination. Where the decision invalidates other tickets, update them or close them as not-planned with the reason.

Other sessions may edit the tracker concurrently.

Without `tools/agents/ticket.py`: plain git and files under `.scratch/`.
