---
type: decision
status: accepted
authority: normative
criticality: normal
review:
  status: unreviewed
---

# 0002: Change the Explorer Menu Only on Explicit Commands

## Context

Release 0.3.1 registered the **Check locks with Unlatch** Explorer entry on
first run and refreshed it after upgrades. Users did not ask for that change
to their shell, it needed a settings file and an environment switch to turn
off, and stale entries from older releases could survive.

## Decision

Unlatch changes the Explorer menu only when the user runs
`unlatch shell install` or `unlatch shell uninstall`. `unlatch shell status`
reports whether the entry is installed, current, or has leftovers.
`HISTORIC_KEYS` in `unlatch.native.shell` lists every registry verb key any
release has written. It is append-only: `uninstall` removes all of them, and
`install` removes stale ones before writing the current entry.

## Alternatives

- **Register on first run (0.3.1).** Convenient, but it changes the user's
  shell without consent and is hard to undo completely.
- **Register from an installer.** Python package installers run no
  post-install hooks, so there is no reliable place to do it.

## Consequences

- Installing or upgrading the package never touches the registry.
- Users run `unlatch shell install` once, and again when `shell status` says
  the entry is out of date.
- A future change to the entry's location or verb must append the old key to
  `HISTORIC_KEYS`; a test fails if a current key is missing from it.
- Shipped as a breaking change in 0.4.0.
