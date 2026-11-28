---
type: decision
status: accepted
authority: normative
criticality: normal
review:
  status: unreviewed
---

# 0001: Pure Python Core Behind Windows Adapters

## Context

Unlatch finds file holders through Windows APIs: the system handle table,
handle duplication, module lists, and the registry. Those calls only run on
Windows, but the logic around them (path matching, handle table decoding,
scan orchestration, action safety, and output) is where most defects would
hide. Mutation testing with mutmut forks processes, so it runs only on POSIX.

## Decision

Keep every Windows call in `unlatch.native`, behind small interfaces. Keep the
logic in `unlatch.core` and `unlatch.models` as pure Python that imports
nothing from `unlatch.native`, `unlatch.gui`, or the delivery modules. The
CLI and GUI wire concrete adapters into the core.

## Alternatives

- **One Windows-only package.** Simpler imports, but unit and mutation tests
  could run only on Windows, and mutmut cannot run there at all.
- **Mock the Windows APIs inside the core.** Keeps one package, but tests
  would prove the mocks, not the behavior.

## Consequences

- Unit, property, and mutation tests run on Linux CI against the core.
- Integration and end-to-end tests on Windows prove the adapters against real
  processes.
- A change that needs a Windows call in core logic must add or extend an
  adapter interface instead.
- Principle P6 in the [philosophy](../design/philosophy.md) depends on this
  boundary.
