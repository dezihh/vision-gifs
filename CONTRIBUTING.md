# Contributing

Thanks for your interest in Vision GIFs.

## Before you start

- Search existing issues and pull requests first.
- Open an issue for bugs and non-trivial features before starting larger work.
- Report security vulnerabilities privately as described in
  [SECURITY.md](SECURITY.md). Do not open a public issue for them.
- Discuss with the maintainer before adding dependencies, changing configuration
  options or services, introducing breaking changes, starting large refactors,
  or changing CI, release, or security setup.

## Development setup

The Python toolchain is pinned in `requirements_test.txt` and matches CI. Running
the toolchain in a container that matches CI is recommended.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements_test.txt
```

Run the Python gates:

```bash
make gates-fast
make gates-full
```

- `make gates-fast`: Ruff lint, Ruff format check, mypy type checks, and the
  Python tests.
- `make gates-full`: fast checks plus coverage and diff coverage (90% threshold),
  dead-code scanning, import-cycle/duplicate-code checks, and a transitive
  dependency audit (documented ignores in `.github/pip-audit-ignores.txt`, see
  [docs/exceptions.md](docs/exceptions.md)).

For frontend changes, use Node.js 22 and run:

```bash
npm ci
npm audit --audit-level=high
npm run lint
npm run typecheck
npm test
```

- `npm run lint`: ESLint (flat config) on the frontend card and its tests.
- `npm run typecheck`: TypeScript `checkJs` type check for the same files.
- `npm test`: Vitest frontend tests in jsdom.

CI runs lint, typecheck, dead-code/cycle checks, and the dependency audit on
Python 3.14, while pytest and coverage run on Python 3.14 and 3.15. The
`vitest` job runs the frontend lint, typecheck, and tests on Node.js 22.

The `main-ci` ruleset requires these status checks on `main`: `hassfest`,
`HACS validation`, `ruff`, `pytest`, `Dependency Review`, `CodeQL Python`,
and `vitest`. All of them must be green before a pull request is merged,
including Renovate automerge.

All applicable gates must pass before a change is proposed. Run the relevant
tests during development, `make gates-fast` before committing, and the full
checks before asking for merge.

## Guidelines

- Keep code, comments, documentation, and public communication in English.
- Use conventional commit messages (`feat:`, `fix:`, `chore:`, `test:`,
  `docs:`, `ci:`).
- Keep one topic per branch and commit.
- Add tests for new behavior and regression tests for bug fixes.
- Do not run blocking file, database, `ffmpeg`, or network calls in the Home
  Assistant event loop; use async APIs or the executor.
- Keep LLM Vision optional; the core must work without LLM Vision and without
  access to LLM Vision's database.
- Do not include secrets, local paths, or instance data.
- Keep documentation and translations in sync when behavior or configuration
  changes.

## Dependency updates

Renovate keeps dependencies in `requirements_test.txt` and `package.json`
pinned and current. The policy is:

- Weekly run (Monday before 6am Europe/Berlin), at most one open PR at a time.
- Non-major updates are grouped in one PR and automerged only after all
  required checks of the `main-ci` ruleset pass.
- Major updates are grouped, never automerged, and need approval in the
  dependency dashboard before a PR is opened.
- `habluetooth` stays below v10 until compatibility is verified.
- Security (vulnerability) alerts get the `security` label, may be raised at
  any time, and automerge after the required checks pass. Security updates use
  `vulnerabilityAlerts.minimumReleaseAge` (unset by default), so the top-level
  `minimumReleaseAge` does not delay them.

## Pull requests

1. Branch from the current `main` and keep the diff focused on one topic.
2. Fill in the pull request template, including the related issue and test
   results.
3. Make sure the requested review feedback is addressed.
4. After merge, delete the working branch.

## Release

Versions follow [Semantic Versioning](https://semver.org/).

1. Before a release, update the `version` in
   `custom_components/vision_gifs/manifest.json` and add the release entry to
   `CHANGELOG.md` (`## [X.Y.Z] - YYYY-MM-DD`).
2. Releases are cut only from `main` after all required `main-ci` checks are
   green, never from unfinished branches.
3. Tag the release on `main` as `vX.Y.Z` and push the tag.
4. Create the GitHub release from that tag with `gh release create`, using the
   matching `CHANGELOG.md` section as the release notes.
