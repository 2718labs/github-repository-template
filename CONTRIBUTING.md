# Contributing

## Before proposing a change

Use Discussions for support, an Issue Form for actionable work, and private vulnerability reporting
for security findings. Search existing issues and keep one change focused on one stated problem.

## Development process

Create a short-lived branch, add a focused failing test for behavior changes, make the smallest
implementation, and update affected documentation. Architecture or governance changes require a
record under [the approved design](docs/superpowers/specs/2026-08-16-2718lab-github-repository-template-design.md).

## Pull requests

Use the repository pull request template. Include the linked issue, changed contracts, RED and GREEN
evidence, exact verification commands, dependency licenses, AI-assistance disclosure, and DCO
sign-off. Do not include secrets, caches, private paths, or unrelated changes.

## Review

CODEOWNERS identifies sensitive paths. At least one human maintainer reviews changes; automation and
AI review remain advisory. See [GOVERNANCE.md](GOVERNANCE.md) for decisions and escalation.
