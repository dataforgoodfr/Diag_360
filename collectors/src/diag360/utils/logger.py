"""Configuration du logging diag360.

Modules : ne jamais appeler logging.basicConfig — utilisez simplement
    logger = logging.getLogger(__name__)
Point d'entrée (scripts, console scripts) : appelez configure_logging().
"""

import logging
import sys

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
DATE_FORMAT = "%H:%M:%S"


def configure_logging(level: str = "INFO") -> None:
    """Configure le logging racine. À appeler une seule fois, dans un entry point."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format=LOG_FORMAT,
        datefmt=DATE_FORMAT,
        stream=sys.stdout,
        force=True,  # réinitialise les handlers si basicConfig a déjà été appelé
    )
