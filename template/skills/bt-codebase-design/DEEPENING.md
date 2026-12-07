# Deepening

How to deepen a cluster of shallow modules safely, using the vocabulary in [SKILL.md](SKILL.md). Classify the cluster's dependencies; the category decides how the deepened module is tested across its seam.

1. **In-process**: pure computation, in-memory state, no I/O. Always deepenable: merge the modules and test through the new interface. No adapter.
2. **Local-substitutable**: has a local test stand-in (PGLite for Postgres, an in-memory filesystem). Deepenable if the stand-in exists; test with it running. The seam is internal.
3. **Remote but owned** (your own services over a network): define a **port** at the seam; the deep module owns the logic and the transport is an injected **adapter**, in-memory for tests, HTTP/gRPC/queue in production.
4. **True external** (Stripe, Twilio): inject the dependency as a port; tests provide a mock adapter.

## Seam discipline

- Add a port only when two adapters are justified (typically production and test); one is just indirection.
- Keep internal seams internal; don't expose one through the interface because tests use it.

## Testing: replace, don't layer

Delete the old unit tests on the shallow modules once tests exist at the deepened interface. Test observable outcomes through that interface, not internal state. A test that must change when the implementation changes is testing past the interface.
