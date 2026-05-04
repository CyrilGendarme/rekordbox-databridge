"""GUI entry point for Rekordbox DataBridge."""

import logging
import os

from src.gui.main_window import MainWindow


def _configure_logging() -> None:
    level_name = os.environ.get("PRODJ_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def main() -> None:
    _configure_logging()
    app = MainWindow()
    app.run()


if __name__ == "__main__":
    main()
