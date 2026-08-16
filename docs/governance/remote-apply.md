# Remote apply boundary

This is an operator contract for `2718labs/github-repository-template`, not evidence that any remote state exists. Plan, apply, and verification remain separate hash-bound steps. No command on this page was executed while defining this contract.

## Excluded operations

| Operation | Reason |
| --- | --- |
| app_installation | Administrator installation and a matching permission probe are separate acceptance gates. |
| billing_change | Ordinary apply has no billing authority. |
| environment_approver_change | Environment approvers require a separately reviewed release gate. |
| label_deletion | Label pruning requires an explicit destructive plan and is outside ordinary apply. |
| release_creation | Release creation belongs to the gated release phase. |
| secret_creation | Credentials and repository secrets require a separate trusted setup. |
| template_publication | The template flag is enabled only at final publication. |

## Verification commands

These commands are reserved for a later explicitly authorized remote acceptance using the exact accepted source commit.

```text
uv run python tools/configure_github.py verify --repo 2718labs/github-repository-template --source-commit SOURCE_COMMIT --stage bootstrap
uv run python tools/configure_github.py verify --repo 2718labs/github-repository-template --source-commit SOURCE_COMMIT --stage protection
```

A successful local test does not install external apps, prove permissions, change billing, enable the template flag, create secrets, delete labels, or publish a release.
