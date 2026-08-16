"""Stable error categories for template tooling."""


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


class VerificationError(StateError):
    """A generated-repository failure with a stable machine-readable rule ID."""

    code = "VERIFICATION_FAILED"

    def __init__(self, rule_id: str, message: str) -> None:
        self.rule_id = rule_id
        super().__init__(f"{rule_id}: {message}")
