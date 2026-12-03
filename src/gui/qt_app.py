"""QApplication bootstrap shared by the GUI entry points (main window, collection browser)."""

import functools
import logging
import signal
import sys
import threading
from typing import Any, Callable

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from qt_ui_kit import apply_theme

_THEMED_PROPERTY = "_rbdb_themed"

logger = logging.getLogger(__name__)


def safe_slot(fn: Callable[..., Any]) -> Callable[..., None]:
    """Wrap a slot so an exception is logged instead of aborting the process.

    Tk printed callback exceptions and kept running; PyQt6 aborts on an
    exception escaping a slot. Extra signal arguments (e.g. `checked`) are dropped.
    """

    @functools.wraps(fn)
    def wrapper(*_args: Any) -> None:
        try:
            fn()
        except Exception:
            logger.exception("Error in GUI callback %r", fn)

    return wrapper


def get_app() -> QApplication:
    """Return the running QApplication, creating and theming it on first use."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    if not app.property(_THEMED_PROPERTY):
        apply_theme(app)
        app.setProperty(_THEMED_PROPERTY, True)
    return app


def run_app() -> int:
    """Run the Qt event loop until the last main window closes (Tk `mainloop`).

    A periodic no-op timer hands control back to Python so SIGINT/SIGTERM
    handlers still run while the loop is blocking. A SystemExit raised by such a
    handler (main.py's `_shutdown`) stops the loop and is re-raised after it, as
    it propagated out of Tk's mainloop (PyQt would otherwise exit the process
    from inside the event loop). When the loop ends, the remaining top-level windows are
    hidden, as Tk destroyed its Toplevels with the root window.
    """
    app = get_app()
    pending_exit: list[SystemExit] = []

    def _guarded(handler: Callable[..., Any]) -> Callable[..., None]:
        def run(signum: int, frame: Any) -> None:
            try:
                handler(signum, frame)
            except SystemExit as exc:
                pending_exit.append(exc)
                app.quit()

        return run

    previous = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            handler = signal.getsignal(signum)
            if callable(handler):
                previous[signum] = handler
                signal.signal(signum, _guarded(handler))

    wake_timer = QTimer()
    wake_timer.timeout.connect(lambda: None)  # Python signal handlers run here.
    wake_timer.start(250)
    try:
        code = app.exec()
    finally:
        wake_timer.stop()
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        for widget in app.topLevelWidgets():
            widget.hide()
        app.processEvents()
    if pending_exit:
        raise pending_exit[0]
    return code
