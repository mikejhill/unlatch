# Testing

`uv run poe check` runs formatting, lint, strict type checking (ty, every rule
at error), every test with at least 90% branch coverage, and the performance
budgets (separately, because coverage tracing slows Python). CI runs the same
commands.

## Suites

| Suite | Folder | Runs on | Proves |
| --- | --- | --- | --- |
| Unit | `tests/unit` | Any OS | Path matching, handle table decoding, the stall guard, scan orchestration, verified actions, CLI parsing and commands, output, and launch grouping, with fakes |
| Property | `tests/unit/test_properties.py` | Any OS | Invariants over generated paths and handle tables ([Hypothesis](https://hypothesis.readthedocs.io/)) |
| Integration | `tests/integration` | Windows | Real handle enumeration, handle closing, module and image detection, process control, registry entries, and target resolution against child processes |
| End to end | `tests/e2e` | Windows | The `unlatch` command in a separate process, the window ending a real process, and the single-instance channel between real processes |
| Performance | `tests/perf` | Windows | Budgets for decoding a 2-million-handle table, matching 200,000 paths, whole scans, and launch to visible window; a check that the scan engine is not loaded before the window shows |
| UX | `tests/ux` | Any OS (offscreen on Linux) | Each row of the [UX contract](design/ux-contract.md), driving real widgets over a fake machine |
| Mutation | `tests/unit` under mutmut | Linux | That the unit tests notice small changes to the portable core |

Windows suites are marked `native` automatically and skipped on other systems.
Child processes in the native suites run the base interpreter directly
(`tests/holder.py`), because a virtual environment's `python.exe` is a launcher
whose PID is not the process that holds the files.

| Command | Runs |
| --- | --- |
| `uv run poe test` | Everything except performance budgets, with coverage |
| `uv run poe perf` | Performance budgets, without coverage tracing |
| `uv run poe unit` | Unit and property tests |
| `uv run poe integration` / `e2e` / `ux` | One suite |
| `uv run poe ux-snapshots` | UX journeys, saving a PNG per step in `docs/ux/snapshots` |

Tests run in random order ([pytest-randomly](https://github.com/pytest-dev/pytest-randomly)).
Rerun a failure with the printed `-p randomly --randomly-seed=N`.

## Mutation Testing

mutmut changes the code in small ways and checks that a test fails for each
change. It forks, so it runs on Linux or WSL, over the portable modules listed
in `[tool.mutmut] only_mutate`:

```bash
uv run --group mutation poe mutate
```

The **Mutation testing** workflow runs weekly and on demand on `main`, never on
pull requests. `scripts/mutation_report.py` scores the run:

- A complete run at or above the floor (`MUTATION_FLOOR` in
  `.github/workflows/mutation.yml`) passes and closes any open alert.
- A complete run below the floor opens or updates one issue labelled
  `mutation-score`. Surviving mutants are listed in the job summary.
- A crashed or incomplete run is never scored; it opens or updates a separate
  issue labelled `mutation-run-failure`.
