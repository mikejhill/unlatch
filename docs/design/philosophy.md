# Unlatch: Purpose, Philosophy, and Architecture

This is the founding document for Unlatch. It records what the product is for,
the principles every change must respect, and the architecture that follows
from them.

## 1. Core Purpose

> **When Windows says a file is in use, show exactly who is holding it, and let
> the user let go of it safely, in one step.**

Three verbs, in order of importance:

1. **Find** every process that holds a file, a folder, or anything inside a
   folder: open handles, working directories, loaded modules, and program
   images.
2. **Explain** each hold in plain words: which program, which user, which path,
   and what kind of hold it is.
3. **Free** the file: end the process, or, as an advanced action, close the one
   handle that blocks it.

Everything else (the Explorer menu, the CLI, elevation) exists to serve those
three. A feature that does not make one of them faster or more correct is out
of scope.

Unlatch fills the same need as Microsoft PowerToys File Locksmith. It is an
independent implementation with no shared code, written in Python so it
installs with `uv tool install` and runs without PowerToys.

## 2. Principles

### P1. Act Only on What the User Saw

The process list is a snapshot. Between the scan and the click, a process can
exit and Windows can reuse its PID, or a handle value can be reused for a
different file. Every destructive action therefore re-verifies identity first:

- **End process** checks that the PID still belongs to a process with the same
  creation time.
- **Release handle** re-resolves the handle and closes it only if it still
  names the same path.

If verification fails, the action is refused and the list is refreshed. A stale
row never kills an unrelated program.

### P2. Never Hang, Never Freeze

Querying the name of some handles (synchronous named pipes, some device
objects) blocks forever. Unlatch never asks for a name until `GetFileType` says
the handle is a disk file, and resolves names in a watchdog-supervised worker:
a stalled call is abandoned and the scan continues. The GUI scans on a
background thread, so the window stays responsive while it works.

### P3. Honest About Blind Spots

A process that runs elevated or as another user cannot be inspected without
administrator rights. Unlatch says so when it is not elevated and offers
**Restart as administrator** instead of silently showing an incomplete list.
Holds it cannot see (memory-mapped sections without a handle, kernel handles)
are documented as limits, not hidden.

### P4. One Model, Three Faces

The GUI, the CLI, and the Explorer menu share one scan engine and one result
model. The CLI prints exactly what the GUI shows, as a table or as JSON, so
scripts and people get the same answer.

### P5. Fast Enough to Feel Instant

A system can have 100,000 handles. Unlatch reads the system handle table once
with `NtQuerySystemInformation`, filters by object type and target before any
expensive call, and caches names by kernel object. A typical scan finishes in
well under a second; the performance suite enforces the budgets.

### P6. Testable by Construction

Windows calls live behind small interfaces in `unlatch.native`. Everything
else (path matching, handle table parsing, scan orchestration, action safety,
instance grouping, formatting) is pure Python that runs on any OS. That lets
mutation testing run on Linux, and lets unit tests exercise every branch with
fakes, while integration and end-to-end tests prove the real Windows behavior.

## 3. Architecture

```mermaid
flowchart LR
    subgraph Faces
        GUI[gui: Qt window]
        CLI[cli: table / JSON]
        Shell[Explorer menu]
    end
    subgraph Core["core (pure Python)"]
        Finder[LockFinder]
        Matcher[TargetMatcher]
        Actions[LockActions]
        Grouper[BurstPolicy]
    end
    subgraph Native["native (Windows only)"]
        Handles[SystemHandleSource]
        Modules[ModuleSource]
        Procs[ProcessInspector]
        Elev[Elevation]
        Reg[ShellIntegration]
    end
    Shell -->|unlatch-gui paths| GUI
    GUI --> Finder
    CLI --> Finder
    GUI --> Actions
    CLI --> Actions
    Finder --> Matcher
    Finder --> Handles
    Finder --> Modules
    Finder --> Procs
    Actions --> Procs
    Actions --> Handles
    GUI --> Grouper
```

| Package | Responsibility |
| --- | --- |
| `unlatch.models` | Immutable result types: `Hold`, `HoldKind`, `HoldingProcess`, `ScanReport` |
| `unlatch.core.matching` | Normalize Windows paths and decide whether a path is, or is inside, a target |
| `unlatch.core.handle_table` | Parse the raw `SYSTEM_HANDLE_INFORMATION_EX` buffer |
| `unlatch.core.watchdog` | Run a batch of possibly blocking calls, abandoning stalled ones |
| `unlatch.core.devices` | Translate kernel device paths to drive, folder-mount, and network paths |
| `unlatch.core.finder` | Combine hold sources into a `ScanReport` |
| `unlatch.core.actions` | Verified end-process and release-handle actions |
| `unlatch.core.instances` | Decide when a second launch joins the first window |
| `unlatch.native.*` | ctypes bindings: handle table, handle names, modules, processes, elevation, registry |
| `unlatch.cli` | Argument parsing, table and JSON output, exit codes |
| `unlatch.gui.*` | Qt window, background scan worker, single-instance server |

## 4. How a Hold Is Found

1. Resolve each target to a normalized absolute path and note whether it is a
   folder.
2. Read the system handle table once. Learn the `File` object type index by
   opening a probe file and finding that handle in the table.
3. Keep only file handles of other processes. For each process, open it with
   `PROCESS_DUP_HANDLE`, duplicate each handle, and skip non-disk handles.
   Read the kernel object name (`NtQueryObject`) and translate its device
   prefix through a map of drive letters, folder mount points, and the network
   provider (`\Device\Mup`). Fall back to `GetFinalPathNameByHandleW` for
   unknown devices and for names that may hold 8.3 short components. Cache
   names by kernel object address when it is visible, and skip objects that
   stalled in an earlier scan.
4. Collect program images and loaded modules for each process.
5. Match every path against the targets: an exact match for a file, or a path
   inside the folder for a folder target.
6. Group holds by process and attach name, user, and creation time.

## 5. Prior Art

| Project | What Unlatch took from it |
| --- | --- |
| [PowerToys File Locksmith](https://learn.microsoft.com/windows/powertoys/file-locksmith) | The need and the Explorer-first flow |
| [ShowWhatProcessLocksFile](https://github.com/PolarGoose/ShowWhatProcessLocksFile) | Naming handles from kernel object names through a device map, which is about 2.5 times faster than `GetFinalPathNameByHandleW` and also names files on volumes mounted in folders and on network paths |

Unlatch differs from both in verifying identity before every destructive
action, offering handle release, reporting hidden processes, and shipping a
scriptable CLI.

## 6. Out of Scope

- Kernel-mode or driver handles, and memory-mapped sections whose handle was
  closed.
- Remote machines and network file servers' open-file sessions.
- Non-Windows operating systems. The pure core runs anywhere so it can be
  tested anywhere; the product runs on Windows 10 and later.
