"""File names for media that arrives without one.

Telegram documents can lack a file name. A fallback name without an extension
is uploaded as-is, and a saved copy is then not recognised by players or
viewers, so the extension is taken from the MIME type.
"""
import mimetypes

_EXTENSIONS = {
    'video/mp4': '.mp4',
    'video/quicktime': '.mov',
    'video/x-matroska': '.mkv',
    'video/webm': '.webm',
    'audio/mpeg': '.mp3',
    'audio/ogg': '.ogg',
    'audio/mp4': '.m4a',
    'audio/x-wav': '.wav',
    'audio/flac': '.flac',
    'image/jpeg': '.jpg',
    'image/png': '.png',
    'image/webp': '.webp',
    'image/gif': '.gif',
    'application/zip': '.zip',
    'application/x-rar-compressed': '.rar',
    'application/x-7z-compressed': '.7z',
    'application/pdf': '.pdf',
}


def extension_for_mime(mime_type) -> str:
    """Extension with a leading dot, or '' when the type is unknown."""
    mime = str(mime_type or '').split(';', 1)[0].strip().lower()
    if not mime or mime == 'application/octet-stream':
        return ''
    return _EXTENSIONS.get(mime) or mimetypes.guess_extension(mime) or ''


def fallback_file_name(prefix: str, message_id, media) -> str:
    return f"{prefix}_{message_id}{extension_for_mime(getattr(media, 'mime_type', None))}"
