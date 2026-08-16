"""Stable error categories for template tooling."""

from enum import StrEnum


class TemplateError(RuntimeError):
    code = "TEMPLATE_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(f"{self.code}: {message}")


class ManifestError(TemplateError):
    code = "MANIFEST_INVALID"


class PathSafetyError(TemplateError):
    code = "PATH_UNSAFE"


class RenderError(TemplateError):
    code = "RENDER_INVALID"


class StateError(TemplateError):
    code = "STATE_INVALID"


class VerificationRule(StrEnum):
    """The single stable rule namespace for generated-repository verification."""

    STATE = "GENERATED_STATE"
    PATH_SAFETY = "GENERATED_PATH_SAFETY"
    FILE_SET = "GENERATED_FILE_SET"
    FILE_MODE = "GENERATED_FILE_MODE"
    FILE_DIGEST = "GENERATED_FILE_DIGEST"
    TREE_DIGEST = "GENERATED_TREE_DIGEST"
    TOKEN_RESIDUE = "GENERATED_TOKEN_RESIDUE"


class VerificationError(StateError):
    """A generated-repository failure with a stable machine-readable rule ID."""

    code = "VERIFICATION_FAILED"

    def __init__(self, rule: VerificationRule, message: str) -> None:
        self.rule = rule
        self.rule_id = rule.value
        super().__init__(message)
