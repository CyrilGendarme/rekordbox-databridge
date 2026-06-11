import re

import mido

try:
    from .config import CHANNEL_FADER_CC, CHANNEL_NAMES, INPUT_REGEX
    from .state import MixerStateMirror
except ImportError:
    from config import CHANNEL_FADER_CC, CHANNEL_NAMES, INPUT_REGEX
    from state import MixerStateMirror


def get_input_name(regex: str = INPUT_REGEX) -> str:
    names = mido.get_input_names()
    pattern = re.compile(regex, re.IGNORECASE)
    for name in names:
        if pattern.search(name):
            return name
    available = "\n- ".join(["Available MIDI inputs:", *names])
    raise RuntimeError(f"No MIDI input matches '{regex}'.\n{available}")


def listen_channel_faders() -> None:
    mido.set_backend("mido.backends.rtmidi")
    input_name = get_input_name()
    last_values: dict[int, int] = {}
    mirror = MixerStateMirror()

    print(f"Listening on: {input_name}")
    print("Mirroring ChannelFader values only. Ctrl+C to stop.\n")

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
