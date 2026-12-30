# Contributing

Thanks for your interest in Vision GIFs.

## Development setup

The test and lint toolchain is pinned in `requirements_test.txt` and is meant
to run inside a container matching the CI environment.

```bash
pip install -r requirements_test.txt
make gates-fast
make gates-full
```

## Quality gates

- `make gates-fast`: ruff check, ruff format check, pytest.
- `make gates-full`: fast gates plus coverage report with a 90% threshold.

All gates must pass before a change is proposed.

## Pull requests

- Use conventional commit messages (`feat:`, `fix:`, `chore:`, `test:`,
  `docs:`, `ci:`).
- Keep one topic per branch and commit.
- Add tests for new behavior and regression tests for bug fixes.
- Keep code, docs, and public communication in English.
- Do not include secrets, local paths, or instance data.
- Do not run blocking I/O in the Home Assistant event loop; use async APIs or
  the executor.
