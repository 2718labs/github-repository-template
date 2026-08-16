"""Contracts for bots, repository settings, and action permission ceilings."""

import json
from pathlib import Path
from typing import cast

import pytest

ROOT = Path(__file__).resolve().parents[2]
GOVERNANCE = ROOT / "governance"
BOT_DOCS = (
    ROOT / "docs" / "governance" / "bots.md",
    ROOT / "blueprint" / "core" / "docs" / "governance" / "automation.md",
)
COMPONENT_KEYS = {
    "acceptance_state",
    "billing_class",
    "configuration_constraints",
    "configured_by_default",
    "documentation_url",
    "fallback",
    "forbidden_authorities",
    "id",
    "install_url",
    "installed_by_ordinary_apply",
    "kind",
    "owned_functions",
    "owned_labels",
    "provider",
    "purpose",
    "requested_permissions",
    "verification_steps",
    "writer_id",
}
EXTERNAL_APPS = {
    "all-contributors",
    "dco",
    "dosu",
    "gemini-code-assist",
    "renovate",
}
EXPECTED_COMPONENT_FUNCTIONS = {
    "all-contributors": ["maintainer_command_contributor_file_update"],
    "dco": ["dco_signoff_status"],
    "dependabot": ["dependency_alerts", "security_update_pull_requests"],
    "dosu": [
        "documentation_drift_comments",
        "issue_q_and_a_comments",
        "issue_stale_handling",
        "issue_voting_reactions",
    ],
    "fun-quality-bot": ["nonblocking_marker_delimited_quality_comment"],
    "gemini-code-assist": ["advisory_pull_request_review", "pull_request_summary"],
    "github-actions-labeler": ["pull_request_area_classification"],
    "github-issue-forms": ["issue_type_classification"],
    "github-native-security": [
        "code_scanning",
        "dependency_review",
        "push_protection",
        "secret_scanning",
    ],
    "issue-field-labeler": ["structured_issue_platform_classification"],
    "release-please": ["release_candidate_pull_request", "release_changelog_update"],
    "renovate": ["github_action_updates", "scheduled_dependency_updates"],
    "semantic-pr-classifier": ["validated_conventional_title_classification"],
}


def load_json_yaml(name: str) -> dict[str, object]:
    loaded = json.loads((GOVERNANCE / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return cast(dict[str, object], loaded)


def components() -> list[dict[str, object]]:
    return cast(list[dict[str, object]], load_json_yaml("bots.yml")["components"])


def table_rows(path: Path, heading: str) -> list[tuple[str, ...]]:
    text = path.read_text(encoding="utf-8")
    section = text.split(f"## {heading}\n", maxsplit=1)[1].split("\n## ", maxsplit=1)[0]
    table = [line for line in section.splitlines() if line.startswith("|")]
    assert len(table) >= 2, (path, heading)
    return [tuple(cell.strip() for cell in line.strip("|").split("|")) for line in table[2:]]


def code_block_lines(path: Path, heading: str) -> list[str]:
    text = path.read_text(encoding="utf-8")
    section = text.split(f"## {heading}\n", maxsplit=1)[1].split("\n## ", maxsplit=1)[0]
    return [
        line
        for line in section.split("```text\n", maxsplit=1)[1]
        .split("```", maxsplit=1)[0]
        .splitlines()
        if line
    ]


def flat_rows(value: dict[str, object], prefix: str = "") -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for key, item in value.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(item, dict):
            rows.extend(flat_rows(cast(dict[str, object], item), path))
        else:
            rows.append((path, json.dumps(item, ensure_ascii=False, separators=(",", ":"))))
    return rows


def component_doc_rows() -> list[tuple[str, ...]]:
    rows: list[tuple[str, ...]] = []
    for component in components():
        permissions = cast(dict[str, str], component["requested_permissions"])
        labels = cast(list[dict[str, str]], component["owned_labels"])
        rows.append(
            (
                cast(str, component["id"]),
                cast(str, component["provider"]),
                cast(str, component["kind"]),
                "; ".join(f"{key}={value}" for key, value in permissions.items()) or "none",
                "; ".join(f"{item['target']}:{item['label']}" for item in labels) or "none",
                "; ".join(cast(list[str], component["owned_functions"])),
                "; ".join(cast(list[str], component["verification_steps"])),
                cast(str, component["acceptance_state"]),
            )
        )
    return rows


def component_source_rows() -> list[tuple[str, ...]]:
    return [
        (
            cast(str, component["id"]),
            cast(str, component["documentation_url"]),
            cast(str, component["install_url"]) if component["install_url"] else "not-applicable",
            cast(str, component["billing_class"]),
        )
        for component in components()
    ]


def component_boundary_rows() -> list[tuple[str, ...]]:
    return [
        (
            cast(str, component["id"]),
            "; ".join(cast(list[str], component["configuration_constraints"])),
            "; ".join(cast(list[str], component["forbidden_authorities"])),
            cast(str, component["fallback"]),
        )
        for component in components()
    ]


def test_bot_manifest_has_exact_fields_and_canonical_order() -> None:
    manifest = load_json_yaml("bots.yml")
    items = components()
    ids = [cast(str, item["id"]) for item in items]

    assert list(manifest) == ["schema_version", "components", "local_verification_commands"]
    assert manifest["schema_version"] == 1
    assert ids == sorted(EXPECTED_COMPONENT_FUNCTIONS)
    assert len({item.casefold() for item in ids}) == len(ids)
    for component in items:
        assert set(component) == COMPONENT_KEYS
        assert component["configured_by_default"] is True
        assert component["installed_by_ordinary_apply"] is False
        assert isinstance(component["purpose"], str) and component["purpose"]
        assert cast(str, component["documentation_url"]).startswith("https://")
        assert isinstance(component["fallback"], str) and component["fallback"]
        permissions = cast(dict[str, str], component["requested_permissions"])
        assert list(permissions) == sorted(permissions)
        assert set(permissions.values()) <= {"read", "write"}
        for key in ("configuration_constraints", "verification_steps", "forbidden_authorities"):
            values = cast(list[str], component[key])
            assert values == sorted(values)


def test_component_responsibilities_are_complete_and_nonoverlapping() -> None:
    actual_functions: dict[str, list[str]] = {}
    seen_functions: set[str] = set()
    for component in components():
        component_id = cast(str, component["id"])
        functions = cast(list[str], component["owned_functions"])
        assert not seen_functions.intersection(functions)
        seen_functions.update(functions)
        actual_functions[component_id] = functions

    assert actual_functions == EXPECTED_COMPONENT_FUNCTIONS


def test_owned_labels_exactly_cover_nonhuman_label_writers_once() -> None:
    label_manifest = load_json_yaml("labels.yml")
    ownership = cast(list[dict[str, str]], label_manifest["ownership"])
    expected = {
        (item["writer"], item["target"], item["label"])
        for item in ownership
        if item["writer"] != "human:maintainer"
    }
    actual: set[tuple[str, str, str]] = set()
    for component in components():
        writer = cast(str, component["writer_id"])
        for item in cast(list[dict[str, str]], component["owned_labels"]):
            record = (writer, item["target"], item["label"])
            assert record not in actual
            actual.add(record)

    assert actual == expected


def test_dosu_is_strictly_bounded_and_cannot_close_pull_requests() -> None:
    dosu = next(item for item in components() if item["id"] == "dosu")
    forbidden = set(cast(list[str], dosu["forbidden_authorities"]))
    permissions = cast(dict[str, str], dosu["requested_permissions"])
    labels = {
        (item["target"], item["label"]) for item in cast(list[dict[str, str]], dosu["owned_labels"])
    }

    assert permissions["contents"] == "read"
    assert {
        "billing_change",
        "close_pull_request",
        "code_write",
        "merge_pull_request",
        "release_management",
        "repository_settings",
    } <= forbidden
    assert labels == {
        (target, label)
        for target in ("issue", "pull_request")
        for label in ("status:needs-info", "status:stale")
    } | {("pull_request", f"size:{size}") for size in ("xs", "s", "m", "l", "xl")}


def test_external_apps_are_pending_and_never_installed_by_ordinary_apply() -> None:
    external = {
        cast(str, item["id"]): item for item in components() if item["kind"] == "external_app"
    }

    assert set(external) == EXTERNAL_APPS
    for component in external.values():
        assert component["configured_by_default"] is True
        assert component["installed_by_ordinary_apply"] is False
        assert component["acceptance_state"] == "pending"
        assert cast(str, component["install_url"]).startswith("https://")
        assert {
            "administrator_installation_confirmed",
            "permission_probe_matches_manifest",
        } <= set(cast(list[str], component["verification_steps"]))
    assert external["gemini-code-assist"]["billing_class"] == "provider-account-required"
    assert "billing_change" in cast(
        list[str], external["gemini-code-assist"]["forbidden_authorities"]
    )


def test_repository_and_main_ruleset_intent_is_exact() -> None:
    manifest = load_json_yaml("repository-settings.yml")

    assert list(manifest) == [
        "schema_version",
        "repository",
        "main_ruleset",
        "ordinary_apply",
        "verification_commands",
    ]
    assert manifest["schema_version"] == 1
    assert manifest["repository"] == {
        "default_branch": "main",
        "delete_branch_on_merge": True,
        "discussions": True,
        "issues": True,
        "merge_commit": False,
        "private_vulnerability_reporting": True,
        "projects": False,
        "rebase_merge": False,
        "squash_merge": True,
        "template": {"enable_stage": "final_publication_only", "is_template": False},
        "visibility": "public",
        "wiki": False,
    }
    assert manifest["main_ruleset"] == {
        "ai_review_satisfies_human_approval": False,
        "block_deletions": True,
        "block_force_pushes": True,
        "branch": "main",
        "enforcement": "active",
        "require_code_owner_review": True,
        "require_conversation_resolution": True,
        "require_pull_request": True,
        "require_signed_off_commits": True,
        "require_status_checks": True,
        "required_approving_human_reviews": 1,
        "required_checks": {
            "apply_behavior": "block_until_exact_names_are_reviewed",
            "source": "accepted_workflow_contract",
        },
        "restrict_branch_creation": True,
        "restrict_branch_updates_to_pull_requests": True,
        "signed_off_status_context": "DCO",
    }
    ordinary_apply = cast(dict[str, object], manifest["ordinary_apply"])
    assert ordinary_apply["allowed_stages"] == ["bootstrap", "protection"]
    assert ordinary_apply["billing_changes"] == "forbidden"
    assert ordinary_apply["destructive_changes"] == "forbidden"
    assert ordinary_apply["external_app_installation"] == "forbidden"
    assert ordinary_apply["template_publication"] == "final_publication_only"
    assert {
        item["operation"]
        for item in cast(list[dict[str, str]], ordinary_apply["excluded_operations"])
    } == {
        "app_installation",
        "billing_change",
        "environment_approver_change",
        "label_deletion",
        "release_creation",
        "secret_creation",
        "template_publication",
    }


def test_action_permissions_are_fail_closed_and_nonmutating() -> None:
    manifest = load_json_yaml("action-permissions.yml")

    assert manifest["schema_version"] == 1
    assert manifest["workflow_defaults"] == {"contents": "read"}
    assert manifest["job_permissions"] == {"explicit_write_grants_required": True}
    assert manifest["fork_pull_requests"] == {"repository_secrets": False, "token": "read_only"}
    assert manifest["checkout"] == {"persist_credentials": False}
    assert manifest["forbidden_events"] == ["pull_request_target"]
    assert manifest["third_party_actions"] == {
        "allowed_publishers": ["actions", "github", "googleapis"],
        "immutable_full_sha_required": True,
    }
    forbidden = set(cast(list[str], manifest["forbidden_operations"]))
    assert {
        "secret_access_from_forks",
        "unpinned_action_reference",
        "unreviewed_third_party_action",
        "workflow_file_writeback",
    } <= forbidden


@pytest.mark.parametrize("path", BOT_DOCS, ids=("mother", "blueprint"))
def test_bot_documentation_is_manifest_derived(path: Path) -> None:
    assert table_rows(path, "Components") == component_doc_rows()
    assert table_rows(path, "Primary sources") == component_source_rows()
    assert table_rows(path, "Boundaries") == component_boundary_rows()


def test_repository_and_security_documentation_is_manifest_derived() -> None:
    repository = load_json_yaml("repository-settings.yml")
    actions = load_json_yaml("action-permissions.yml")
    repository_doc = ROOT / "docs" / "governance" / "repository-settings.md"
    security_doc = ROOT / "blueprint" / "core" / "docs" / "governance" / "security.md"

    assert table_rows(repository_doc, "Repository intent") == flat_rows(
        cast(dict[str, object], repository["repository"])
    )
    assert table_rows(repository_doc, "Main ruleset") == flat_rows(
        cast(dict[str, object], repository["main_ruleset"])
    )
    assert table_rows(security_doc, "Action ceilings") == flat_rows(
        {
            key: value
            for key, value in actions.items()
            if key not in {"schema_version", "verification_commands"}
        }
    )


def test_remote_apply_docs_preserve_exclusions_and_verification_commands() -> None:
    repository = load_json_yaml("repository-settings.yml")
    remote_doc = ROOT / "docs" / "governance" / "remote-apply.md"
    ordinary_apply = cast(dict[str, object], repository["ordinary_apply"])
    exclusions = cast(list[dict[str, str]], ordinary_apply["excluded_operations"])

    assert table_rows(remote_doc, "Excluded operations") == [
        (item["operation"], item["reason"]) for item in exclusions
    ]
    assert code_block_lines(remote_doc, "Verification commands") == cast(
        list[str], repository["verification_commands"]
    )


def test_remote_apply_docs_retain_independent_ordinary_apply_prohibitions() -> None:
    repository = load_json_yaml("repository-settings.yml")
    actions = load_json_yaml("action-permissions.yml")
    remote_doc = ROOT / "docs" / "governance" / "remote-apply.md"
    ordinary_apply = cast(dict[str, object], repository["ordinary_apply"])
    main_ruleset = cast(dict[str, object], repository["main_ruleset"])
    excluded_operations = {
        item["operation"]
        for item in cast(list[dict[str, str]], ordinary_apply["excluded_operations"])
    }

    assert (
        "A successful local test does not install external apps, prove permissions, "
        "change billing, enable the template flag, create secrets, delete labels, "
        "or publish a release."
    ) in remote_doc.read_text(encoding="utf-8")
    assert ordinary_apply["external_app_installation"] == "forbidden"
    assert ordinary_apply["billing_changes"] == "forbidden"
    assert ordinary_apply["destructive_changes"] == "forbidden"
    assert {
        "app_installation",
        "billing_change",
        "label_deletion",
        "release_creation",
        "secret_creation",
    } <= excluded_operations
    assert all(
        main_ruleset[setting] is True
        for setting in (
            "block_deletions",
            "block_force_pushes",
            "require_code_owner_review",
            "require_conversation_resolution",
            "require_pull_request",
            "require_status_checks",
            "restrict_branch_creation",
            "restrict_branch_updates_to_pull_requests",
        )
    )
    assert actions["workflow_defaults"] == {"contents": "read"}
    assert actions["job_permissions"] == {"explicit_write_grants_required": True}
    assert actions["fork_pull_requests"] == {"repository_secrets": False, "token": "read_only"}
    assert actions["checkout"] == {"persist_credentials": False}
    assert actions["forbidden_events"] == ["pull_request_target"]
