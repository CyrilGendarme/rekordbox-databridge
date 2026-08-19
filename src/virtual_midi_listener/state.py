import logging
from .config import CHANNEL_NAMES

logger = logging.getLogger(__name__)


class MixerStateMirror:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.values = {name: 0 for name in CHANNEL_NAMES.values()}
            cls._instance.normalized = {name: 0.0 for name in CHANNEL_NAMES.values()}
        return cls._instance

    def update(self, name: str, value: int) -> None:

        if name not in self.values:
            logger.warning(f"Unknown channel name '{name}'")
            return

        if name == "crossfader":
            self.normalized[name] = value / 127
            return

        self.values[name] = value

        crossfader_normmalized_value = float(self.normalized.get("crossfader", 0.0))
        crossfader_signed = 0.0

        if name in ["channel_1", "channel_3"]:
            if crossfader_normmalized_value <= 0.5:
                crossfader_signed = 1
            else:
                crossfader_signed = 2 - 2 * crossfader_normmalized_value
        elif name in ["channel_2", "channel_4"]:
            if crossfader_normmalized_value >= 0.5:
                crossfader_signed = 1
            else:
                crossfader_signed = 2 * crossfader_normmalized_value

        self.normalized[name] = value / 127 * crossfader_signed

    def snapshot(self) -> dict[str, dict[str, float | int]]:
        return {
            "values": dict(self.values),
            "normalized": dict(self.normalized),
        }
