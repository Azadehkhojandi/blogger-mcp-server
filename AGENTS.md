## Specification-driven development

- Specifications are stored in `spec/`.
- Naming convention: `spec-NN-descriptive-name.md`.
- Read only the specification relevant to the current task
  and its explicit dependencies.
- Do not load unrelated specifications.
- Ask for clarification if the applicable specification
  cannot be identified.
- Do not modify approved specifications without approval.
- Update README.md file after every change

## Engineering quality gates

Use the repository Makefile as the standard interface for development and validation.

- `make check`: Run all quality checks.
- `make -k check`: Run all quality checks even if individual checks fail.
- `make test`: Run automated tests.
- `make fix`: Apply automated lint and formatting fixes when authorised.

After implementing any change, run `make -k check`.

Report all failures and resolve issues within the approved implementation scope.

Do not disable quality rules, weaken tests or bypass security requirements simply to pass validation.

Do not consider implementation complete until all required quality checks pass.
