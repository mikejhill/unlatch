# Releasing

Releases are automatic. Versions follow [SemVer](https://semver.org/) and are
computed from [Conventional Commits](https://www.conventionalcommits.org/) on
`main` by [release-please](https://github.com/googleapis/release-please).

## How a Release Happens

1. Pull requests are squash-merged into `main`; the PR title (checked by CI)
   becomes the commit message. `main` accepts only pull requests whose
   **CI passed** check and CodeQL results are green.
2. On every push to `main`, the **Release** workflow opens or updates a release
   pull request titled `chore: release X.Y.Z`. It bumps the version in
   `pyproject.toml` and `uv.lock` and updates `CHANGELOG.md`. The workflow
   acts as the owner's release App (repository variable
   `RELEASE_APP_CLIENT_ID`, secret `RELEASE_APP_PRIVATE_KEY` in the `main`
   environment), so the pull request's own events start its required checks.
   The App is required: without it the Release job fails with "release App not
   configured".
3. Merging the release pull request tags `vX.Y.Z` (as the App) and creates
   the GitHub release. The App's tag push starts the **Release** workflow on
   the tag, which checks that the tag is a SemVer tag on `main` with a GitHub
   release, waits for `main`'s CI run on exactly the tagged commit and stops
   unless it passed, builds the sdist and wheel once from exactly the tagged commit,
   checks that the version matches, installs the wheel and verifies it detects
   a held file, attests build provenance, and attaches the files to the
   release. Runs on `main` never build or publish.
4. The same files are published to PyPI through trusted publishing (no API
   tokens).

| Commit | Example | Next version from 0.4.2 |
| --- | --- | --- |
| `fix:` / `perf:` | `fix: keep folder targets case-insensitive` | 0.4.3 |
| `feat:` | `feat: add a tray icon` | 0.5.0 |
| `feat!:` / `BREAKING CHANGE:` | `feat!: rename the check command` | 0.5.0 before 1.0.0, then a major bump |
| others | `ci:`, `chore:`, `test:`, `docs:` | no release |

To force a version, add a commit with a `Release-As: 1.0.0` footer.

## PyPI

PyPI publishing uses a trusted publisher (project `unlatch`, workflow
`release.yml`, environment `pypi`, which only `v*` tags may use).
The repository variable `PYPI_PUBLISH=true` turns the publish job on; set it to
anything else to pause publishing without changing the workflow.

## Recovering a Release

If a release was tagged but its build failed for a transient reason (runner,
network, or registry outage), dispatch the workflow on the existing tag to
rebuild and attach its files:

```powershell
gh workflow run release.yml --ref vX.Y.Z
```

If the release stopped because CI failed for such a reason, rerun CI's failed
jobs, then the release's. If the commit has no CI run, start one first with
`gh workflow run ci.yml --ref vX.Y.Z`.

This never creates a tag or a release; version tags are immutable. A dispatch
runs the `release.yml` stored at the tag, so this command works only for tags
whose `release.yml` has the `tags: ['v*']` trigger. Tags `v0.2.0` through
`v0.8.0` carry the older workflow, which needs its `tag` input:

```powershell
gh workflow run release.yml --ref vX.Y.Z -f tag=vX.Y.Z
```

For `v0.1.0`, ship a new patch release instead. If the build failed because of
the tagged source, fix it on `main` with a `fix:` commit and ship the next
patch release.

## Repository Setup

These settings are listed so they can be checked or restored:

1. **Tag rulesets**: version tags `v*` are immutable, and only the release App
   may create them. A tag run loads `release.yml` from the tagged commit, so
   these rulesets are what limit publishing to tags the App created.
2. **`pypi` environment**: its deployment policy allows tags `v*`; every
   publish runs from a tag.
3. **`main` environment**: holds `RELEASE_APP_PRIVATE_KEY` and is limited to
   `main`; tag runs never read it.

Before setting `RELEASE_AUTO_MERGE` to `true`, add a **Release branch writer**
ruleset that lets only the release App update `release-please--branches--*`.
Auto-merge checks the release PR's head only when it is armed; without the
ruleset, a later push by any writer can merge.
