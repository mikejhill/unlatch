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
   `pyproject.toml` and `uv.lock` and updates `CHANGELOG.md`, then starts CI
   and CodeQL on the release branch so the pull request gets its required
   checks.
3. Merging the release pull request tags `vX.Y.Z` and creates the GitHub
   release. The workflow then builds the sdist and wheel once from the tag,
   checks that the version matches, installs the wheel and verifies it detects
   a held file, attests build provenance, and attaches the files to the
   release.
4. When the repository variable `PYPI_PUBLISH` is `true`, the same files are
   published to PyPI through trusted publishing (no API tokens).

| Commit | Example | Next version from 0.4.2 |
| --- | --- | --- |
| `fix:` / `perf:` | `fix: keep folder targets case-insensitive` | 0.4.3 |
| `feat:` | `feat: add a tray icon` | 0.5.0 |
| `feat!:` / `BREAKING CHANGE:` | `feat!: rename the check command` | 0.5.0 before 1.0.0, then a major bump |
| others | `ci:`, `chore:`, `test:`, `docs:` | no release |

To force a version, add a commit with a `Release-As: 1.0.0` footer.

## One-Time Setup for PyPI

These steps need the PyPI account owner; the workflows cannot do them.

1. On [pypi.org](https://pypi.org/manage/account/publishing/), add a pending
   trusted publisher: project `unlatch`, owner `mikejhill`, repository
   `unlatch`, workflow `release.yml`, environment `pypi`.
2. Set the repository variable: `gh variable set PYPI_PUBLISH --body true`.
3. Re-run the **Publish to PyPI** job of the latest release, or wait for the
   next release.

Until then, releases are published on GitHub only.

## Recovering a Release

If a release was tagged but its build failed, fix the cause on `main`, then
rebuild and attach the files for the existing tag:

```powershell
gh workflow run release.yml -f tag=v0.1.0
```

This never creates a tag or a release; version tags are immutable.
