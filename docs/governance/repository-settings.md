# Repository settings governance

The desired repository and main ruleset state below is rendered from `governance/repository-settings.yml`. AI review is advisory and never satisfies the required human approval.

## Repository intent

| Key | Value |
| --- | --- |
| default_branch | "main" |
| delete_branch_on_merge | true |
| discussions | true |
| issues | true |
| merge_commit | false |
| private_vulnerability_reporting | true |
| projects | false |
| rebase_merge | false |
| squash_merge | true |
| template.enable_stage | "final_publication_only" |
| template.is_template | false |
| visibility | "public" |
| wiki | false |

## Main ruleset

| Key | Value |
| --- | --- |
| ai_review_satisfies_human_approval | false |
| block_deletions | true |
| block_force_pushes | true |
| branch | "main" |
| enforcement | "active" |
| require_code_owner_review | true |
| require_conversation_resolution | true |
| require_pull_request | true |
| require_signed_off_commits | true |
| require_status_checks | true |
| required_approving_human_reviews | 1 |
| required_checks.apply_behavior | "block_until_exact_names_are_reviewed" |
| required_checks.source | "accepted_workflow_contract" |
| restrict_branch_creation | true |
| restrict_branch_updates_to_pull_requests | true |
| signed_off_status_context | "DCO" |

Unsupported plan or account-tier features are reported as unavailable. They are never silently weakened or recorded as enabled.
