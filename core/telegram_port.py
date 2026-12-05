"""Alternate Telegram ports for hosts whose outbound TCP 443 is not usable.

Some hosts (e.g. Instabox) pass outbound TCP 443 through an HTTPS-only proxy,
which closes MTProto connections. Telegram data centres also listen on 5222
and 80, so every client in the process can be moved to one of those.

TG_PORT pins a port; without it the bot rotates ports when startup fails and
remembers the one that worked, so later starts use it straight away.
"""

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_PORT = 443
FALLBACK_PORTS = (443, 5222, 80)

_port = DEFAULT_PORT
_pinned = False
_installed = False

_STATE_FILE = Path(__file__).resolve().parent.parent / "local_db" / "telegram_port"


def _read_saved_port():
    try:
        port = int(_STATE_FILE.read_text().strip())
    except (OSError, ValueError):
        return None
    return port if port in FALLBACK_PORTS else None


def remember() -> None:
    """Persist the port the bot just connected on. Never fatal."""
    if _pinned or _read_saved_port() == _port:
        return
    try:
        if _port == DEFAULT_PORT:
            _STATE_FILE.unlink(missing_ok=True)
        else:
            _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            _STATE_FILE.write_text(str(_port))
            logger.info("Telegram port %s saved for future starts", _port)
    except OSError as e:
        logger.debug("Could not save Telegram port: %s", e)


def current_port() -> int:
    return _port


def _read_env_port():
    raw = (os.environ.get("TG_PORT") or "").strip()
    if not raw:
        return None
    try:
        port = int(raw)
    except ValueError:
        port = 0
    if not 0 < port < 65536:
        logger.warning("Ignoring invalid TG_PORT=%r", raw)
        return None
    return port


def install() -> None:
    """Patch the library connection so every client honours the selected port."""
    global _port, _pinned, _installed
    if _installed:
        return

    from pyrogram.connection import Connection

    original_init = Connection.__init__

    def patched_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        # Only the direct default port is rewritten: proxies and test servers keep theirs.
        if _port != DEFAULT_PORT and not self.proxy and self.address[1] == DEFAULT_PORT:
            self.address = (self.address[0], _port)

    Connection.__init__ = patched_init
    _installed = True

    env_port = _read_env_port()
    if env_port is not None:
        _port = env_port
        _pinned = True
        logger.info("Telegram port pinned by TG_PORT: %s", _port)
        return

    saved_port = _read_saved_port()
    if saved_port is not None:
        _port = saved_port
        logger.info("Using saved Telegram port: %s", _port)


def rotate() -> bool:
    """Switch to the next fallback port. Returns False when the port is pinned."""
    global _port
    if not _installed or _pinned:
        return False
    try:
        index = FALLBACK_PORTS.index(_port)
    except ValueError:
        index = -1
    _port = FALLBACK_PORTS[(index + 1) % len(FALLBACK_PORTS)]
    logger.warning("Switching Telegram port to %s", _port)
    return True
