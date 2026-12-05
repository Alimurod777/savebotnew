"""Alternate Telegram ports for hosts whose outbound TCP 443 is not usable.

Some hosts (e.g. Instabox) pass outbound TCP 443 through an HTTPS-only proxy,
which closes MTProto connections. Telegram data centres also listen on 5222
and 80, so every client in the process can be moved to one of those.

TG_PORT pins a port; without it the bot probes the ports before connecting,
uses the first one Telegram answers on and remembers it for later starts.
"""

import asyncio
import logging
import os
import struct
import time
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_PORT = 443
FALLBACK_PORTS = (443, 5222, 80)
# Port filtering is per host, not per data centre, so one DC is enough to probe.
PROBE_HOST = "149.154.167.51"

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
        # Only direct Telegram ports are rewritten: proxies and test servers keep theirs.
        if (not self.proxy and not self.test_mode
                and self.address[1] in FALLBACK_PORTS and self.address[1] != _port):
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


async def _answers(host: str, port: int, timeout: float) -> bool:
    """True when a Telegram data centre replies to an unauthenticated req_pq on this port."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    try:
        msg_id = (int(time.time() * 2 ** 32) // 4) * 4
        body = struct.pack("<qqiI", 0, msg_id, 20, 0xBE7E8EF1) + os.urandom(16)
        # 0xef selects the abridged transport; the next byte is the length in 4-byte words.
        writer.write(b"\xef" + bytes([len(body) // 4]) + body)
        await writer.drain()
        return bool(await asyncio.wait_for(reader.read(1), timeout))
    except (OSError, asyncio.TimeoutError):
        return False
    finally:
        writer.close()


async def select_port(timeout: float = 5.0) -> int:
    """Pick a port Telegram actually answers on, before the client connects.

    The library retries a dead port forever once a session is authorised, so the
    choice cannot wait for a start failure.
    """
    global _port
    if not _installed or _pinned:
        return _port
    candidates = [_port] + [p for p in FALLBACK_PORTS if p != _port]
    for port in candidates:
        if await _answers(PROBE_HOST, port, timeout):
            if port != _port:
                logger.warning("Telegram port %s is not answering, using %s", _port, port)
                _port = port
            remember()
            return _port
    logger.warning("No Telegram port answered the probe %s; keeping %s", candidates, _port)
    return _port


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
