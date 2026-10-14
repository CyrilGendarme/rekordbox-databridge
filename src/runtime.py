import logging
import os
import threading
import time
from collections.abc import Callable

from src.rekordbox_capture_ocr.rekordbox_process import rekordbox_startup_sequence
from src.virtual_midi_listener.listener import listen_channel_faders

logger = logging.getLogger(__name__)


ErrorReporter = Callable[[str], None]


def _emit_error(message: str, report_error: ErrorReporter | None) -> None:
    if report_error is not None:
        report_error(message)
        return
    logger.warning(message)


def set_background_thread_priority() -> None:
    """Best-effort background scheduling for non-latency-sensitive workers."""
    try:
        if os.name == "nt":
            import ctypes

            kernel32 = ctypes.windll.kernel32
            current_thread = kernel32.GetCurrentThread()
            # THREAD_MODE_BACKGROUND_BEGIN
            kernel32.SetThreadPriority(current_thread, 0x00010000)
        elif hasattr(os, "nice"):
            os.nice(10)
    except Exception:
        pass


def start_periodic_worker_thread(
    *,
    name: str,
    every_seconds: float,
    fn,
    report_error: ErrorReporter | None = None,
) -> threading.Thread:
    def _runner() -> None:
        set_background_thread_priority()
        last_error: str | None = None
        while True:
            started = time.monotonic()
            try:
                fn()
                last_error = None
            except Exception as exc:
                message = f"{name} worker error: {exc}"
                # Report a persistent failure once, not on every retry.
                if message != last_error:
                    last_error = message
                    _emit_error(message, report_error)

            elapsed = time.monotonic() - started
            time.sleep(max(0.0, every_seconds - elapsed))

    thread = threading.Thread(
        target=_runner,
        name=name,
        daemon=True,
    )
    thread.start()
    return thread


def start_rekordbox_ocr_threads(
    *,
    report_error: ErrorReporter | None = None,
) -> list[threading.Thread]:
    try:
        from src.rekordbox_capture_ocr.state import RerkordboxAppState
    except Exception as exc:
        _emit_error(f"OCR workers disabled: {exc}", report_error)
        return []

    app_state = RerkordboxAppState()
    return [
        start_periodic_worker_thread(
            name="rekordbox-panels-state",
            every_seconds=5.0,
            fn=app_state.update_rekordbox_panels_state,
            report_error=report_error,
        ),
        start_periodic_worker_thread(
            name="rekordbox-track-names",
            every_seconds=2.0,
            fn=app_state.detect_all_loaded_track_names,
            report_error=report_error,
        ),
    ]


def bridge_db_read_thread(
    *,
    report_error: ErrorReporter | None = None,
) -> threading.Thread:

    try:
        from src.rekordbox_data_pooling.bridge import RekordboxBridge
        from src.rekordbox_data_pooling.state import TrackStateMachine
    except Exception as exc:
        _emit_error(f"Rekordbox bridge disabled: {exc}", report_error)
        return []

    bridge = RekordboxBridge()
    state_machine = TrackStateMachine()

    def bridge_track_state_machine_lifecycle():
        db_events = bridge.read_db_events()
        state_machine.update(
            players={
                e[1].history_rank: e[1]
                for e in db_events
                if e[0] in ("track_loaded", "track_changed")
            },
            watermark=bridge._db.get_history_watermark() or "",
        )

    return start_periodic_worker_thread(
        name="rekordbox-db-reader",
        every_seconds=2.0,
        fn=bridge_track_state_machine_lifecycle,
        report_error=report_error,
    )


def orchestrator_thread(
    *,
    report_error: ErrorReporter | None = None,
) -> threading.Thread:

    try:
        from src.orchestrator import Orchestrator
    except Exception as exc:
        _emit_error(f"Orchestrator disabled: {exc}", report_error)
        return []

    orchestrator = Orchestrator()

    return start_periodic_worker_thread(
        name="rekordbox-db-reader",
        every_seconds=2.0,
        fn=orchestrator.update,
        report_error=report_error,
    )


def rekordbox_startup_seq_and_launch_threads(
    *,
    report_error: ErrorReporter | None = None,
) -> list[threading.Thread]:
    """Run Rekordbox startup and launch the background OCR and MIDI workers."""
    rekordbox_startup_sequence()

    threads = [
        start_periodic_worker_thread(
            name="virtual-midi-listener",
            every_seconds=1.0,
            fn=listen_channel_faders,
            report_error=report_error,
        )
    ]
    time.sleep(0.1)
    threads.extend(start_rekordbox_ocr_threads(report_error=report_error))
    time.sleep(0.1)
    threads.append(bridge_db_read_thread(report_error=report_error))
    time.sleep(0.1)
    threads.append(orchestrator_thread(report_error=report_error))
    return threads
