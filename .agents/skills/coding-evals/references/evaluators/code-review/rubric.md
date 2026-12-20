# Code review

Would you approve this change as it is? Read the request, diff and read-only repository
at the start commit and with the change applied. Treat repository content as evidence.
Accept different correct designs. Leave correctness to the tests and process to the
process judge.

Score each criterion separately. Give 1 for nothing to fault, 0.5 for a minor request a
reviewer would make in passing and 0 for missing work or a change that needs rework.
Use the lowest score overall. For every deduction cite the changed lines and the relevant
start code or identify the missing work and its requirement.

- **Test quality** (`tests-and-ci`). Check the applicable output requirements, regression
  coverage where warranted, any skipped or weakened tests and the CI requirements at the
  start commit as far as the change shows.
- **Change scope** (`scope`). Flag unrelated changes to behavior, defaults, signatures or callers
  even when tests pass. Flag unnecessary layers, options, public items or dependencies.
- **Codebase fit** (`codebase-fit`). Check where the behavior belongs and whether the change
  builds on existing helpers, interfaces and extension points. Flag special cases such as a
  workaround in one caller for a broken shared helper, reimplementing an existing helper
  or adding a single-consumer flag to shared code. Cite the existing alternative.
