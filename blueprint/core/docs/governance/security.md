# Security operations

Security reports use private vulnerability reporting. Workflow, dependency, release, governance, and security changes require CODEOWNER review. The following action ceilings are rendered from `governance/action-permissions.yml`.

## Action ceilings

| Key | Value |
| --- | --- |
| workflow_defaults.contents | "read" |
| job_permissions.explicit_write_grants_required | true |
| fork_pull_requests.repository_secrets | false |
| fork_pull_requests.token | "read_only" |
| checkout.persist_credentials | false |
| third_party_actions.allowed_publishers | ["actions","github","googleapis"] |
| third_party_actions.immutable_full_sha_required | true |
| forbidden_events | ["pull_request_target"] |
| forbidden_operations | ["secret_access_from_forks","unpinned_action_reference","unreviewed_third_party_action","workflow_file_writeback"] |

Fork pull requests receive no repository secrets. `pull_request_target`, workflow writeback, unpinned actions, and unreviewed publishers are forbidden.
