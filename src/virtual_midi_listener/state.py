from config import CHANNEL_NAMES


class MixerStateMirror:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.values = {name: 0 for name in CHANNEL_NAMES.values()}
            cls._instance.normalized = {name: 0.0 for name in CHANNEL_NAMES.values()}
        return cls._instance

    def update(self, name: str, value: int) -> None:
        self.values[name] = value
        self.normalized[name] = value / 127.0

    def get_computed_level(self, channel_name: str) -> float:
        channel_level = float(self.normalized.get(channel_name, 0.0))
        crossfader_01 = float(self.normalized.get("crossfader", 0.0))
        crossfader_signed = (crossfader_01 * 2.0) - 1.0
        return channel_level * crossfader_signed

    def snapshot(self) -> dict[str, dict[str, float | int]]:
        return {
            "values": dict(self.values),
            "normalized": dict(self.normalized),
        }
