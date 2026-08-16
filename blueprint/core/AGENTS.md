# Repository operating policy

## Scope

Preserve the requested scope and unrelated dirty work. Do not reset, clean, rewrite history, or
change remote state unless the task explicitly authorizes that action.

## Verification

Use the commands declared by the selected project profile. Add a focused failing test before a
behavior change, implement the smallest fix, then run affected regressions and static checks.
Report exact commands and results; a focused pass is not a full-suite pass.

## Safety

Never commit credentials, private host paths, caches, generated local environments, or user data.
External actions must follow the repository's reviewed pinning and least-privilege policy.

## Documentation and completion

Keep English and Chinese navigation, public contracts, changelog entries, and version metadata in
sync when affected. Completion claims require fresh evidence and a final scope/status review.
