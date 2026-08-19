import re
import logging

import mido

from .config import CHANNEL_FADER_CC, CHANNEL_NAMES, INPUT_REGEXES
from .state import MixerStateMirror

logger = logging.getLogger(__name__)


def get_input_name(regexes: list[str] = INPUT_REGEXES) -> str:
    names = mido.get_input_names()
    for regex in regexes:
        pattern = re.compile(regex, re.IGNORECASE)
        for name in names:
            if pattern.search(name):
                return name
    available = "\n- ".join(["Available MIDI inputs:", *names])
    raise RuntimeError(
        f"No MIDI input matches any of the provided regexes.\n{available}"
    )


def listen_channel_faders() -> None:
    mido.set_backend("mido.backends.rtmidi")
    input_name = get_input_name()
    last_values: dict[int, int] = {}
    mirror = MixerStateMirror()

    logger.info(f"Listening on: {input_name}")
    logger.info("Mirroring ChannelFader values only. Ctrl+C to stop.")

    with mido.open_input(input_name) as inport:
        # Blocking iteration keeps CPU usage very low when no MIDI messages arrive.
        for msg in inport:
            if msg.type != "control_change" or msg.control != CHANNEL_FADER_CC:
                continue

            channel_name = CHANNEL_NAMES.get(msg.channel)
            if channel_name is None:
                continue
            if last_values.get(msg.channel) == msg.value:
                continue

            last_values[msg.channel] = msg.value
            mirror.update(channel_name, msg.value)
