"""AstrBot v4 plugin entrypoint for __2718LAB_DISPLAY_NAME__."""

from astrbot.api import AstrBotConfig
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star


class AstrBotPlugin(Star):
    """Provide the generated plugin's starter command."""

    def __init__(self, context: Context, config: AstrBotConfig | None = None) -> None:
        super().__init__(context)
        self.config = config if config is not None else {}

    @filter.command("hello")
    async def hello(self, event: AstrMessageEvent):
        """Reply with a deterministic greeting when the plugin is enabled."""
        if not self.config.get("enabled", True):
            return
        yield event.plain_result("Hello from __2718LAB_DISPLAY_NAME__!")
