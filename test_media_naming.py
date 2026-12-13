from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.downloader.resume import ResumableDownloader
from core.media_naming import extension_for_mime, fallback_file_name


def document_message(mime_type, file_name=None, message_id=1871):
    document = SimpleNamespace(file_name=file_name, mime_type=mime_type, file_size=553_380, file_id='synthetic')
    return SimpleNamespace(id=message_id, video=None, document=document, audio=None, photo=None,
                           animation=None, voice=None, video_note=None, sticker=None)


@pytest.mark.parametrize('mime, extension', [
    ('video/mp4', '.mp4'), ('VIDEO/MP4; codecs="avc1"', '.mp4'), ('application/pdf', '.pdf'),
    ('audio/mpeg', '.mp3'), ('image/jpeg', '.jpg'),
    ('application/octet-stream', ''), ('', ''), (None, ''), ('x-unknown/none', ''),
])
def test_extension_for_mime(mime, extension):
    assert extension_for_mime(mime) == extension


def test_nameless_video_document_gets_a_playable_name():
    downloader = object.__new__(ResumableDownloader)
    assert downloader._get_file_info(document_message('video/mp4'))[0] == 'document_1871.mp4'


def test_existing_name_is_kept_and_unknown_type_adds_nothing():
    downloader = object.__new__(ResumableDownloader)
    assert downloader._get_file_info(document_message('video/mp4', 'dars.bin'))[0] == 'dars.bin'
    assert downloader._get_file_info(document_message('application/octet-stream'))[0] == 'document_1871'
    assert fallback_file_name('doc', 5, SimpleNamespace()) == 'doc_5'
