# Contributing to Unlatch

Read [docs/design/philosophy.md](docs/design/philosophy.md) first: it explains
what Unlatch is for and the principles every change must respect.

## Setup

```powershell
uv sync
uv run poe check   # Must pass before you open a pull request
```

## Making a Change

1. **Keep Windows calls behind `unlatch.native`.** Logic that can be pure goes
   in `unlatch.core`, where unit, property, and mutation tests can reach it on
   any OS. `uv run poe boundaries` (part of `poe check`) fails if the core
   imports an adapter or an adapter imports the CLI or GUI.
2. **Verify before acting.** Anything that ends a process or closes a handle
   goes through `LockActions`, which re-checks the target first.
3. **UX first.** If the change is visible, add or update the row in
   [docs/design/ux-contract.md](docs/design/ux-contract.md) and a journey in
   `tests/ux/` that cites its ID. Look at the result with
   `uv run poe ux-snapshots`.
4. **Keep the gate green.** Do not weaken ruff, ty, or coverage settings to
   pass. See [docs/testing.md](docs/testing.md) for the suites.

## Pull Requests

Titles follow Conventional Commits (`feat:`, `fix:`, `docs:`, ...), because
the squash-merge title becomes the commit that drives versioning. Before
merging, resolve every review thread and code-scanning finding on the final
head.
