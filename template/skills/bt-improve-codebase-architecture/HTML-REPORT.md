# HTML Report Format

One self-contained HTML file at `.work/architecture-review-<date>.html`. Tailwind and Mermaid come from CDNs (the Mermaid ESM import from jsdelivr); there is no other script and no interactivity. Mix Mermaid for graph-shaped diagrams (calls, dependencies, sequences) with hand-built divs and inline SVG for the editorial ones; Mermaid alone looks generic.

**Layout.** A header with the repo name, date and a one-line legend (solid box = module, dashed line = seam, red arrow = leakage, thick dark box = deep module), then straight into the candidates, then **Top recommendation**: one card with the candidate, one sentence why, and an anchor link.

**Candidate card** (one `<article>`; the diagrams carry the weight, prose is sparse):

- **Title** naming the deepening ("Collapse the Order intake pipeline").
- **Badges**: strength (`Strong` emerald, `Worth exploring` amber, `Speculative` slate) and dependency category (`in-process`, `local-substitutable`, `ports & adapters`, `mock`).
- **Files**, monospaced.
- **Before / After diagram**, side by side, about 320px tall. If it needs a paragraph to be understood, redraw it. Vary the pattern: a Mermaid graph (red leakage edges, dark deep module); boxes and arrows when the "after" should read as one thick deep module; a cross-section of layered bands (six thin layers, then one thick); a mass diagram (interface rectangle against implementation rectangle); a call-graph collapse.
- **Problem** and **Solution**: one sentence each.
- **Wins**: bullets of six words or fewer, in the vocabulary of `bt-codebase-design` ("locality: bugs concentrate in one module"), never "cleaner code".
- **ADR callout**, if any: one line in an amber box.

**Tone.** Editorial, generous whitespace, one accent colour plus red for leakage and amber for warnings. Use exactly module, interface, implementation, depth, seam, adapter, leverage, locality; never component, service, API, boundary or layer in their place. No hedging, no throat-clearing.
