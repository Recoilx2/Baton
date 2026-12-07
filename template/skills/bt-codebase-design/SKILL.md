---
name: bt-codebase-design
description: Shared vocabulary for designing deep modules. Use when the owner wants to design or improve a module's interface, find deepening opportunities, decide where a seam goes, make code more testable or AI-navigable, or when another skill needs the deep-module vocabulary.
---
<!-- Derived from mattpocock/skills skills/engineering/codebase-design/SKILL.md; now a Baton fork. -->

# Codebase Design

Design **deep modules**: a lot of behaviour behind a small interface, placed at a clean seam, testable through that interface. The aim is leverage for callers, locality for maintainers, and testability for everyone.

## Glossary

Use these terms exactly; consistent language is the point.

- **Module**: anything with an interface and an implementation, at any scale (function, class, package, tier-spanning slice). _Avoid_: unit, component, service.
- **Interface**: everything a caller must know to use the module correctly: the type signature, but also invariants, ordering constraints, error modes, required configuration, performance. _Avoid_: API, signature.
- **Implementation**: what's inside a module. Distinct from an **adapter**: a small adapter can have a large implementation (a Postgres repo), a large adapter a small one (an in-memory fake). Say "adapter" when the seam is the topic.
- **Depth**: leverage at the interface, the behaviour a caller or test can exercise per unit of interface to learn. **Deep**: much behaviour behind a small interface. **Shallow**: an interface nearly as complex as the implementation.
- **Seam** _(Michael Feathers)_: a place where you can alter behaviour without editing in that place; where a module's interface lives. Where to put it is its own design decision. _Avoid_: boundary (overloaded with DDD's bounded context).
- **Adapter**: a concrete thing that satisfies an interface at a seam; it names a role, not substance.
- **Leverage**: what callers get from depth: one implementation pays back across N call sites and M tests.
- **Locality**: what maintainers get from depth: change, bugs, knowledge and verification concentrate in one place. Fix once, fixed everywhere.

Depth is measured as leverage, not as the ratio of implementation lines to interface lines (that rewards padding).

## Principles

- **Depth is a property of the interface, not the implementation.** A deep module may be built of small, swappable parts; they just aren't part of the interface. It can have **internal seams** (private, used by its own tests) besides its **external seam**.
- **The deletion test.** Imagine deleting the module. If complexity vanishes, it was a pass-through; if it reappears across N callers, it was earning its keep.
- **The interface is the test surface.** Callers and tests cross the same seam. To test _past_ the interface means the module is the wrong shape.
- **One adapter is a hypothetical seam; two are a real one.** Introduce a seam only where something varies across it.

When designing an interface, ask whether you can cut methods, simplify parameters, or hide more complexity inside.

## Designing for testability

1. **Accept dependencies, don't create them** (`processOrder(order, paymentGateway)`, not `new StripeGateway()` inside).
2. **Return results, don't produce side effects** (`calculateDiscount(cart): Discount`, not a function that mutates `cart.total`).
3. **Small surface area:** fewer methods mean fewer tests, fewer parameters simpler setup.

## Going deeper

- Deepening a cluster, given its dependencies: [DEEPENING.md](DEEPENING.md).
- Exploring alternative interfaces with parallel sub-agents: [DESIGN-IT-TWICE.md](DESIGN-IT-TWICE.md).
