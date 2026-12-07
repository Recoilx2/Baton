---
name: bt-prototype
description: Build a throwaway prototype on a prototype/<name> branch to answer a design question. Use when the owner wants to sanity-check whether a state model or logic feels right, or explore what a UI should look like; when planning needs a feel for a design before bt-to-spec; or when a wayfinder:prototype ticket is on the frontier. Not for building the real feature.
---
<!-- Derived from mattpocock/skills skills/engineering/prototype/SKILL.md; now a Baton fork. -->

# Prototype

**Throwaway code that answers a question.** The question decides the shape. State it first, in one paragraph visible at the top of the prototype, so it can be checked later.

Build on a branch `prototype/<name>` cut in the current checkout. It is never merged and is deleted when its ticket closes. Scratch files go in `.work/`.

If the owner's prompt or the ticket leaves it open and they're away, go by the code (backend module: logic; page: UI) and state the assumption.

- **"Does this logic or state model feel right?"** → a logic demo.
- **"What should this look like?"** → UI variants.

## Rules for both

1. **Throwaway and marked so.** Put it near the code it prototypes, named so it can't pass for production; follow the project's routing convention.
2. **Trivial to run:** one command in the task runner, or one HTML file the owner double-clicks.
3. **No persistence** unless persistence is the question; then a scratch file in `.work/` named "PROTOTYPE, wipe me".
4. **No polish:** no tests, no error handling beyond runnable, no abstractions.
5. **Surface the state** after every action or variant switch.
6. **Capture it.** Commit and push the branch: it is the primary source, kept until its ticket closes. Leave a pointer to the branch on the prototype's ticket, with the answer (the verdict and the question it settled). The decision reaches `main` only through the normal flow (spec, ticket, ADR), never by merging the branch.

## Logic demo

One self-contained HTML file (plain HTML/CSS/JS, everything inline) that a non-developer can drive, written in the **domain's language**, not the code's.

- Put the logic that answers the question in one small **pure module** in a `<script>` block, with no DOM and no handlers inside it, so it can be lifted into the real codebase later. Pick the shape the question needs (reducer, state machine when "which actions are legal now" is the question, pure functions, or a class owning state). The page calls in; nothing flows back.
- Layout, top to bottom: title and the question in one line; the **current state** as a readable panel (labelled fields, not raw JSON), re-rendered after every click; **free-play buttons**, one per action; **guided walkthroughs**, one tab per scenario with a plain description and the ordered buttons to press, each starting from a reset state. Choose scenarios that are hard on paper: the happy path, a tricky edge case, something that should be illegal.
- Hand over the file's path on the branch; "wait, that shouldn't be possible" is a bug in the _idea_. The follow-up ticket lifts the validated module; the HTML shell never ships.

## UI variants

Generate **several radically different variations** (default 3, at most 5) on one route, switched by a `?variant=` search param and a floating bottom bar.

- **Prefer an existing page.** Variants butting against the real header, data and density expose problems an empty route hides; also when the thing would naturally live inside a page. Keep that page's data fetching, params and auth; only the rendered subtree swaps. Use a new throwaway route (named `prototype`) only if nothing could host it.
- Variants must differ in **structure** (layout, information hierarchy, primary affordance), not colour or copy; three tweaked card grids is wallpaper. Redo a draft that comes out too similar. Use the project's component library; share small pieces, never the layout.
- One switcher component: fixed bottom-centre; left arrow, label (key plus name, `B (Sidebar layout)`), right arrow, both wrapping. It sets the URL param through the router so the variant is shareable and reload-stable; arrow keys also cycle, except while an input, textarea or contenteditable has focus. It looks unlike the page and is hidden in production builds.
- Read-only: point any mutation at a stub.
- When one wins, record which and why. A ticket rebuilds it properly in the real code, with no losing variants or switcher, since prototype code has no tests or error handling. None of it is merged.
