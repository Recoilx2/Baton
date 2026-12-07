# GLOSSARY.md Format

```md
# {Context Name}

{One or two sentences: what this context is and why it exists.}

## Language

**Order**:
{One or two sentences: what it IS, not what it does.}
_Avoid_: Purchase, transaction

**Customer**:
A person or organization that places orders.
_Avoid_: Client, buyer, account
```

- **Be opinionated.** Where several words name one concept, pick the best and list the others under `_Avoid_`.
- **Only terms specific to this context.** General programming concepts (timeouts, error types) don't belong, however much the project uses them.
- **Group under subheadings** when clusters emerge; a flat list is fine otherwise.

## Multiple contexts

One context (most repos): a root `GLOSSARY.md`. Several: a root `GLOSSARY-MAP.md` lists each context, where it lives and how they relate:

```md
# Glossary Map

## Contexts

- [Ordering](./src/ordering/GLOSSARY.md): receives and tracks customer orders
- [Billing](./src/billing/GLOSSARY.md): generates invoices and processes payments

## Relationships

- **Ordering → Billing**: Ordering emits `OrderPlaced`; Billing consumes it to invoice
```

If neither file exists, create a root `GLOSSARY.md` when the first term resolves.
