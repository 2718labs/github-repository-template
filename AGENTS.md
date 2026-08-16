# Repository operating policy

## Authority and scope

The approved design and phase plans are authority for implementation order and boundaries. Do not
implement a later phase, remote mutation, app installation, billing action, release, or publication
without its explicit gate. Preserve unrelated dirty work and never reset or rewrite it.

## Source and blueprint drift

Concrete mother-repository community files and their tokenized `blueprint/core` counterparts must
retain structural parity where the design requires it. Mother files contain the fixed
`2718labs/github-repository-template` identity and no generation tokens. Root `LICENSE` must remain
byte-identical to the verified AGPL payload. A source-document change must update its intended
generated counterpart or explicitly prove why no counterpart exists.

## Implementation and tests

For behavior changes, first add a focused failing test, observe the expected failure, implement the
smallest change, and run affected regressions. Use the checked-in environment for pytest, Ruff, and
Pyright. Never weaken deterministic source, path-containment, unresolved-token, or non-mutation
contracts to make a test pass.

## Security and completion

Do not commit secrets, private host paths, caches, temporary artifacts, or user data. External
actions require reviewed immutable pins and least privilege. Completion claims require fresh command
output, exact scope and status review, classified skips, and separation of local, remote, and release
acceptance.
