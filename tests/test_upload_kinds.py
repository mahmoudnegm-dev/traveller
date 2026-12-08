"""What the uploader will take. A voice note is a chat feature, so the
recorder's formats are on the list with the pictures."""

from conftest import main


def test_audio_is_recognised():
    assert main.sniff_upload(b'\x1aE\xdf\xa3' + b'\x00' * 12) == ('audio/webm', '.webm')
    assert main.sniff_upload(b'OggS' + b'\x00' * 12) == ('audio/ogg', '.ogg')
    assert main.sniff_upload(b'RIFF\x00\x00\x00\x00WAVEfmt ') == ('audio/wav', '.wav')
    assert main.sniff_upload(b'ID3\x04\x00\x00') == ('audio/mpeg', '.mp3')
    assert main.sniff_upload(b'\xff\xfb\x90\x00') == ('audio/mpeg', '.mp3')
    assert main.sniff_upload(b'\x00\x00\x00\x20ftypM4A ') == ('audio/mp4', '.m4a')


def test_pictures_and_pdf_still_work():
    assert main.sniff_upload(b'\xff\xd8\xff\xe0') == ('image/jpeg', '.jpg')
    assert main.sniff_upload(b'\x89PNG\r\n\x1a\n') == ('image/png', '.png')
    assert main.sniff_upload(b'%PDF-1.7') == ('application/pdf', '.pdf')


def test_anything_else_is_refused():
    assert main.sniff_upload(b'<html>hello') == (None, None)
    assert main.sniff_upload(b'MZ\x90\x00') == (None, None)
