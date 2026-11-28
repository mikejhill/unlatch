# Unlatch

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/mikejhill/unlatch/main/docs/brand/wordmark-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/mikejhill/unlatch/main/docs/brand/wordmark-light.png">
  <img
    src="https://raw.githubusercontent.com/mikejhill/unlatch/main/docs/brand/wordmark-light.png"
    alt="Unlatch" width="280">
</picture>

[![CI](https://github.com/mikejhill/unlatch/actions/workflows/ci.yml/badge.svg)](https://github.com/mikejhill/unlatch/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/unlatch.svg)](https://pypi.org/project/unlatch/)
[![Release](https://img.shields.io/github/v/release/mikejhill/unlatch)](https://github.com/mikejhill/unlatch/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/mikejhill/unlatch/blob/main/LICENSE)

"The action can't be completed because the file is open in another program."
Unlatch tells you which program, and lets it go.

Right-click a file or folder, choose **Check locks with Unlatch**, and Unlatch
lists every process that has it open, has a working directory inside it, or
has it loaded as a program or DLL. End the process in one click, or, as an
advanced step, close just the handle that blocks you.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/mikejhill/unlatch/main/docs/images/window-dark.png">
  <img
    src="https://raw.githubusercontent.com/mikejhill/unlatch/main/docs/images/window-light.png"
    alt="The Unlatch window: two items held by three processes, each with its
      PID, user, and what it holds"
    width="760">
</picture>

## Features

- **Finds every kind of hold**: open file and folder handles, working
  directories, loaded DLLs, and program files, for a file, a folder and
  everything inside it, or several items at once. Works on local drives,
  volumes mounted in folders, network shares, and WSL paths.
- **Explorer integration**: a per-user **Check locks with Unlatch** entry for
  files, folders, folder backgrounds, and drives. Selecting several items opens
  one window.
- **Safe actions**: before ending a process or closing a handle, Unlatch checks
  that the PID and handle still belong to what you saw, so a stale row never
  ends an unrelated program.
- **Honest about blind spots**: when not elevated it says how many processes
  it could not inspect and offers **Restart as administrator**.
- **Scriptable**: `unlatch scan --json`, `unlatch check` (exit code 3 when
  held), `unlatch kill`, and `unlatch release`.
- **Fast**: one read of the system handle table, filtered before any expensive
  call; a typical scan takes well under a second.

Unlatch fills the same need as Microsoft PowerToys File Locksmith. It is an
independent Python implementation that installs on its own.

## Install

Requires Windows 10 or later and Python 3.13 or later.

```powershell
uv tool install unlatch
```

Or with pip: `pip install unlatch`. Wheels with build provenance are also
attached to each [GitHub release](https://github.com/mikejhill/unlatch/releases).
The first time Unlatch runs (any `unlatch` command, or `unlatch-gui`), it adds
**Check locks with Unlatch** to the Explorer menu for your account, with no
administrator rights needed. Later runs keep the entry pointing at the current
version, so it survives `uv tool upgrade unlatch`. On Windows 11 it is under
**Show more options** (Shift+F10), like other classic menu entries.

Python installers cannot run code when a package is removed, so take the entry
out before uninstalling:

```powershell
unlatch shell uninstall
uv tool uninstall unlatch
```

`unlatch shell uninstall` also stops Unlatch from adding the entry back;
`unlatch shell install` turns it on again.

## Use

| Do this | Run |
| --- | --- |
| Open the window | `unlatch` or `unlatch-gui` (no console) |
| Open the window on paths | `unlatch gui C:\path\file.txt C:\path\folder` |
| List holders | `unlatch scan C:\path\file.txt` |
| List holders as JSON | `unlatch scan --json C:\path\folder` |
| Test in a script | `unlatch check C:\path\file.txt` (0 free, 3 held, 1 error) |
| End every holder | `unlatch kill C:\path\file.txt` (asks first; `--yes` to skip) |
| Close the blocking handles only | `unlatch release C:\path\file.txt` (asks first) |

In the window: **F5** scans again, **Delete** ends the selected process,
**Ctrl+F** filters, **Ctrl+C** copies details, and right-click offers **Open
file location** and **Release handle**. Drop files or folders onto the window
to add them.

Closing a handle without ending its program is the advanced option: the
program is not told, so it may lose data or crash. Ending the process is the
safer choice.

## Limits

- Without administrator rights, processes of other users and elevated
  processes are not visible. Unlatch counts them and offers to restart
  elevated.
- Kernel-mode handles (including files opened by other computers over SMB,
  which belong to the System process) and memory-mapped files whose handle was
  closed are not reported.

## Documentation

| Document | Contents |
| --- | --- |
| [Philosophy and architecture](docs/design/philosophy.md) | Purpose, principles, and how a hold is found |
| [UX contract](docs/design/ux-contract.md) | Promises the window keeps, each proven by a test |
| [Brand](docs/brand/README.md) | Name, icon, and asset rules |
| [Testing](docs/testing.md) | Test suites, markers, and mutation testing |
| [Releasing](docs/releasing.md) | How versions and releases are produced |
| [Contributing](CONTRIBUTING.md) | Setup and the quality gate |

## License

MIT. See [LICENSE](LICENSE).
