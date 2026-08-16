# Automation governance

This document is rendered from `governance/bots.yml`. External applications remain pending until an administrator installs them and a permission probe matches the manifest. Ordinary repository apply never installs an app or changes billing. Advisory automation never supplies human approval.

## Components

| ID | Provider | Kind | Permissions | Owned labels | Owned functions | Verification | Acceptance |
| --- | --- | --- | --- | --- | --- | --- | --- |
| all-contributors | All Contributors | external_app | contents=write; issues=write; metadata=read; pull_requests=write | none | maintainer_command_contributor_file_update | administrator_installation_confirmed; permission_probe_matches_manifest | pending |
| dco | DCO | external_app | checks=write; contents=read; metadata=read; pull_requests=read; statuses=write | none | dco_signoff_status | administrator_installation_confirmed; permission_probe_matches_manifest | pending |
| dependabot | GitHub | github_native | contents=write; issues=write; pull_requests=write; security_events=read | pull_request:security-update | dependency_alerts; security_update_pull_requests | dependabot_alerts_enabled; security_update_pull_request_uses_owned_label | pending_remote_verification |
| dosu | Dosu | external_app | actions=read; administration=read; checks=read; commit_statuses=read; contents=read; discussions=write; issues=write; metadata=read; pull_requests=write | issue:status:needs-info; issue:status:stale; pull_request:size:l; pull_request:size:m; pull_request:size:s; pull_request:size:xl; pull_request:size:xs; pull_request:status:needs-info; pull_request:status:stale | documentation_drift_comments; issue_q_and_a_comments; issue_stale_handling; issue_voting_reactions | administrator_installation_confirmed; permission_probe_matches_manifest | pending |
| fun-quality-bot | 2718lab | repository_workflow | contents=read; issues=write; pull_requests=read | none | nonblocking_marker_delimited_quality_comment | comment_has_single_marker_pair; quality_result_is_not_required | pending_remote_verification |
| gemini-code-assist | Google Cloud | external_app | contents=read; issues=write; metadata=read; pull_requests=write | none | advisory_pull_request_review; pull_request_summary | administrator_installation_confirmed; permission_probe_matches_manifest | pending |
| github-actions-labeler | GitHub | github_action | contents=read; pull_requests=write | pull_request:area:astrbot; pull_request:area:automation; pull_request:area:code; pull_request:area:dependencies; pull_request:area:docs; pull_request:area:governance; pull_request:area:release; pull_request:area:security; pull_request:area:web | pull_request_area_classification | only_owned_area_labels_are_written; pull_request_target_is_absent | pending_remote_verification |
| github-issue-forms | GitHub | github_native | issues=write; metadata=read | issue:type:bug; issue:type:design-rfc; issue:type:docs; issue:type:feature; issue:type:research | issue_type_classification | each_issue_form_has_one_owned_type_label | pending_remote_verification |
| github-native-security | GitHub | github_native | contents=read; security_events=write | none | code_scanning; dependency_review; push_protection; secret_scanning | code_scanning_present; dependency_review_present; push_protection_present; secret_scanning_present | pending_remote_verification |
| issue-field-labeler | 2718lab | repository_workflow | contents=read; issues=write | issue:platform:astrbot; issue:platform:linux; issue:platform:macos; issue:platform:web; issue:platform:windows | structured_issue_platform_classification | only_owned_issue_platform_labels_are_written | pending_remote_verification |
| release-please | Google | github_action | contents=write; issues=write; pull_requests=write | pull_request:autorelease:pending; pull_request:autorelease:tagged | release_candidate_pull_request; release_changelog_update | autorelease_labels_match_manifest; production_publish_is_absent | pending_remote_verification |
| renovate | Mend | external_app | administration=read; checks=write; commit_statuses=write; contents=write; dependabot_alerts=read; issues=write; members=read; metadata=read; pull_requests=write; workflows=write | pull_request:dependencies | github_action_updates; scheduled_dependency_updates | administrator_installation_confirmed; permission_probe_matches_manifest | pending |
| semantic-pr-classifier | 2718lab | repository_workflow | contents=read; issues=write; pull_requests=read | pull_request:type:bug; pull_request:type:design-rfc; pull_request:type:docs; pull_request:type:feature; pull_request:type:research | validated_conventional_title_classification | invalid_titles_write_no_label; only_owned_pull_request_type_labels_are_written | pending_remote_verification |

## Primary sources

| ID | Documentation | Install | Billing class |
| --- | --- | --- | --- |
| all-contributors | https://allcontributors.org/en/bot/usage/ | https://github.com/apps/allcontributors | free-provider-service |
| dco | https://github.com/apps/dco | https://github.com/apps/dco | free-provider-service |
| dependabot | https://docs.github.com/en/code-security/concepts/supply-chain-security/dependabot-security-updates | not-applicable | github-included |
| dosu | https://app.dosu.dev/9affd04a-e6a9-452c-b927-c639e979994c/documents/222de567-e12f-499d-a153-0b7a05c0faf4 | https://github.com/apps/dosubot/installations/new | provider-account-required |
| fun-quality-bot | https://docs.github.com/en/rest/issues/comments | not-applicable | none |
| gemini-code-assist | https://docs.cloud.google.com/gemini/docs/code-review/review-repo-code | https://github.com/apps/gemini-code-assist | provider-account-required |
| github-actions-labeler | https://github.com/actions/labeler | not-applicable | github-included |
| github-issue-forms | https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-issue-forms | not-applicable | github-included |
| github-native-security | https://docs.github.com/en/code-security/getting-started/github-security-features | not-applicable | github-plan-dependent |
| issue-field-labeler | https://docs.github.com/en/actions/tutorials/manage-your-work/add-labels-to-issues | not-applicable | none |
| release-please | https://github.com/googleapis/release-please/blob/main/docs/design.md | not-applicable | none |
| renovate | https://docs.renovatebot.com/security-and-permissions/ | https://github.com/apps/renovate | free-provider-service |
| semantic-pr-classifier | https://docs.github.com/en/actions | not-applicable | none |

## Boundaries

| ID | Constraints | Forbidden authorities | Fallback |
| --- | --- | --- | --- |
| all-contributors | explicit_maintainer_command_required; generated_pull_request_requires_human_review | automatic_contributor_inference; merge_pull_request; uncommanded_file_write | Maintainers update contributor files manually. |
| dco | check_result_only; required_status_context_is_DCO | code_write; merge_pull_request; pull_request_comment | Maintainers verify Signed-off-by trailers and block merge manually. |
| dependabot | security_updates_enabled; version_updates_disabled | merge_pull_request; nonsecurity_version_updates; production_publish | Maintainers triage alerts and prepare security updates manually. |
| dosu | documentation_changes_are_comment_only; issue_stale_handling_only; owned_labels_only; pull_requests_never_closed_for_inactivity | billing_change; close_pull_request; code_write; merge_pull_request; release_management; repository_settings | Maintainers answer questions, apply owned labels, and review documentation drift manually. |
| fun-quality-bot | one_comment_updated_in_place; result_is_nonblocking | merge_pull_request; multiple_comments_per_pull_request; required_status | Omit the quality comment without changing required checks. |
| gemini-code-assist | advisory_only; cannot_satisfy_human_approval; suggestions_require_human_acceptance | billing_change; code_write; human_approval; merge_pull_request; repository_settings | Human reviewers provide summaries and review comments. |
| github-actions-labeler | existing_labels_only; pull_request_event_only | issue_labeling; label_creation; pull_request_close | Maintainers apply pull request area labels manually. |
| github-issue-forms | declared_issue_form_label_only; preexisting_labels_required | pull_request_labeling; type_label_inference | Maintainers apply the issue type label manually. |
| github-native-security | findings_only; plan_gated_features_report_unavailable | code_write; merge_pull_request; repository_settings_outside_security | Maintainers run local security review and report unavailable platform features. |
| issue-field-labeler | structured_platform_field_only; unknown_platform_writes_no_label | pull_request_labeling; unstructured_text_inference | Maintainers apply the issue platform label manually. |
| release-please | human_merge_required; production_publish_disabled | merge_pull_request; production_publish; repository_settings | Maintainers prepare the version and changelog pull request manually. |
| renovate | automerge_disabled; vulnerability_alert_handling_disabled | merge_pull_request; production_publish; vulnerability_alert_handling | Maintainers prepare dependency update pull requests manually. |
| semantic-pr-classifier | conventional_title_must_validate; one_owned_type_label_only | issue_labeling; pull_request_close | Maintainers classify the pull request type manually. |

Dosu is comment-and-owned-label only: it cannot write code, merge or close pull requests, change repository settings, manage releases, or change billing.
