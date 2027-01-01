# Exceptions

Accepted audit exceptions with their justification, remaining risk, and
re-open trigger. The local audit index lives outside the repository.

## EX-001: pip-audit ignores for transitive test dependencies

- **File:** `.github/pip-audit-ignores.txt`
- **Reviewed:** 2027-01-01
- **Scope:** 46 unique advisory IDs (49 reported findings) in pinned
  non-runtime test dependencies.
- **Justification:** `pytest-homeassistant-custom-component==0.13.375` pins
  `homeassistant==2026.10.4`, which in turn pins `orjson==3.11.9` and
  `Pillow==12.3.0` exactly. Upgrading either package conflicts with that pin,
  so no fixed version can be installed until the test package updates its
  pins. The integration declares no runtime Python requirements
  (`requirements: []`), so these packages are not installed by HACS.
- **Remaining risk:** The advisories affect only the CI and local test
  toolchain when running the test suite, not the integration runtime or HACS
  installations.
- **Re-open trigger:** Revisit when
  `pytest-homeassistant-custom-component` or Home Assistant is bumped to pins
  containing newer `orjson`/`Pillow` releases; regenerate or remove the ignore
  entries then.
