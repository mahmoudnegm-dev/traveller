"""A chat's files: video, documents, voice notes, their thumbnails and the cap.

The page draws the thumbnail and reads the length because the server has no
converter. What the server will not do is take the sender's word for what the
file is: the bytes decide the type, the thumbnail has to be a picture, and a
length past the cap is refused.
"""

import base64
import io

from conftest import auth, main, make_user


PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64

JPG = b'\xff\xd8\xff\xe0' + b'\x00' * 64

# An ISO media file whose brand says video.
MP4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 200

# The recorder's own container: an EBML header that names webm.
WEBM = (
    b'\x1aE\xdf\xa3\x9f\x42\x86\x81\x01\x42\xf7\x81\x01\x42\xf2\x81\x04'
    b'\x42\xf3\x81\x08\x42\x82\x84webm\x42\x87\x81\x04'
) + b'\x00' * 64

OGG = b'OggS\x00\x02' + b'\x00' * 64

MP3 = b'ID3\x03\x00' + b'\x00' * 64

PDF = b'%PDF-1.4\n' + b'\x00' * 64

ZIP = b'PK\x03\x04' + b'\x00' * 64


def data_url(payload, declared='image/jpeg'):
    return 'data:%s;base64,%s' % (
        declared,
        base64.b64encode(payload).decode('ascii')
    )


def upload(client, user, payload=PNG, name='file.bin', **fields):
    data = {'file': (io.BytesIO(payload), name)}
    data.update(fields)

    return client.post(
        '/api/community/upload',
        data=data,
        content_type='multipart/form-data',
        headers=auth(user)
    )


# ------------------------------------------------------------- the formats

def test_a_video_is_identified_by_its_bytes_and_plays_in_place(client):
    user = make_user('filmer')

    body = upload(client, user, MP4, 'holiday.mp4').get_json()

    assert body['media_kind'] == 'video'
    assert body['file_type'] == 'video/mp4'

    served = client.get(body['file_url'])

    assert served.status_code == 200
    assert served.headers['Content-Type'].startswith('video/')
    assert served.headers['Content-Disposition'].startswith('inline')


def test_a_pdf_is_a_download_and_never_renders_in_the_chat(client):
    user = make_user('reader')

    body = upload(client, user, PDF, 'ticket.pdf').get_json()

    assert body['media_kind'] == 'document'

    served = client.get(body['file_url'])

    assert served.headers['Content-Disposition'].startswith('attachment')
    assert served.headers['X-Content-Type-Options'] == 'nosniff'


def test_a_document_from_an_office_suite_is_accepted_as_a_zip(client):
    user = make_user('reader_two')

    body = upload(client, user, ZIP, 'itinerary.docx').get_json()

    assert body['media_kind'] == 'document'
    assert body['file_name'] == 'itinerary.docx'


def test_a_web_page_is_still_refused(client):
    user = make_user('trickster')

    response = upload(
        client,
        user,
        b'<html><script>alert(1)</script></html>',
        'holiday.mp4'
    )

    assert response.status_code == 400
    assert response.get_json()['code'] == 'unsupported_file_type'


# ------------------------------------------------------------ the thumbnail

def test_the_pages_thumbnail_is_checked_and_kept(client):
    user = make_user('filmer_two')

    body = upload(
        client,
        user,
        MP4,
        'holiday.mp4',
        thumbnail=data_url(JPG)
    ).get_json()

    assert body['thumbnail_url'].startswith('/api/community/media/')

    served = client.get(body['thumbnail_url'])

    assert served.status_code == 200
    assert served.headers['Content-Type'].startswith('image/')


def test_a_thumbnail_that_is_not_a_picture_is_refused(client):
    user = make_user('filmer_three')

    response = upload(
        client,
        user,
        MP4,
        'holiday.mp4',
        thumbnail=data_url(b'<html>not a picture</html>', 'image/jpeg')
    )

    assert response.status_code == 400
    assert response.get_json()['code'] == 'thumbnail_invalid'
    assert main.mongo.db['fs.files'].count_documents({}) == 0


def test_a_thumbnail_does_not_spend_the_accounts_room(client):
    user = make_user('filmer_four')

    upload(client, user, MP4, 'holiday.mp4', thumbnail=data_url(JPG))

    assert main.chat_media_used('filmer_four') == len(MP4)


# ------------------------------------------------------------- the length

def test_a_length_the_page_measured_is_kept(client):
    user = make_user('filmer_five')

    body = upload(
        client,
        user,
        MP4,
        'holiday.mp4',
        duration='12.5'
    ).get_json()

    assert body['duration'] == 12.5


def test_a_length_past_the_cap_is_refused(client):
    user = make_user('filmer_six')

    response = upload(client, user, MP4, 'holiday.mp4', duration='4000')

    assert response.status_code == 400
    assert response.get_json()['code'] == 'duration_too_long'


def test_a_length_that_is_not_a_number_is_refused(client):
    user = make_user('filmer_seven')

    response = upload(client, user, MP4, 'holiday.mp4', duration='soon')

    assert response.status_code == 400
    assert response.get_json()['code'] == 'duration_invalid'


# ---------------------------------------------------------------- the room

def test_the_accounts_room_is_measured_and_the_next_file_is_refused(
    client, monkeypatch
):
    monkeypatch.setattr(main, 'CHAT_MEDIA_USER_QUOTA_BYTES', 100)

    user = make_user('filler')

    first = upload(client, user, PNG, 'one.png')

    assert first.status_code == 201

    second = upload(client, user, PNG, 'two.png')

    assert second.status_code == 413
    assert second.get_json()['code'] == 'quota_exceeded'
    assert main.mongo.db['fs.files'].count_documents({}) == 1


def test_the_quota_route_says_what_is_left(client):
    user = make_user('filler_two')

    upload(client, user, PNG, 'one.png')

    body = client.get('/api/community/upload/quota', headers=auth(user)).get_json()

    assert body['used'] == len(PNG)
    assert body['limit'] == main.CHAT_MEDIA_USER_QUOTA_BYTES
    assert body['left'] == main.CHAT_MEDIA_USER_QUOTA_BYTES - len(PNG)
    assert body['file_limit'] == main.CHAT_MEDIA_MAX_BYTES
    assert body['chunk_size'] == main.CHAT_MEDIA_CHUNK_BYTES


# --------------------------------------------------------------- in pieces

def start(client, user, size, name='holiday.mp4'):
    return client.post(
        '/api/community/upload/session',
        json={'size': size, 'file_name': name},
        headers=auth(user)
    )


def piece(client, user, upload_id, index, payload):
    return client.put(
        '/api/community/upload/session/%s/chunk/%d' % (upload_id, index),
        data=payload,
        content_type='application/octet-stream',
        headers=auth(user)
    )


def finish(client, user, upload_id, **body):
    return client.post(
        '/api/community/upload/session/%s/finish' % upload_id,
        json=body,
        headers=auth(user)
    )


def test_a_file_too_big_for_one_body_arrives_in_pieces(client, monkeypatch):
    monkeypatch.setattr(main, 'CHAT_MEDIA_CHUNK_BYTES', 64)

    user = make_user('chunker')

    payload = MP4 + b'\x01' * 100

    opened = start(client, user, len(payload))

    assert opened.status_code == 201, opened.get_json()

    upload_id = opened.get_json()['upload_id']

    pieces = opened.get_json()['chunks']

    assert pieces == (len(payload) + 63) // 64

    for index in range(pieces):
        sent = piece(client, user, upload_id, index, payload[index * 64:(index + 1) * 64])
        assert sent.status_code == 200, sent.get_json()

    done = finish(client, user, upload_id, duration='9')

    assert done.status_code == 201, done.get_json()

    body = done.get_json()

    assert body['file_size'] == len(payload)
    assert body['media_kind'] == 'video'

    served = client.get(body['file_url'])

    assert served.status_code == 200
    assert served.data == payload

    # The pieces are gone once the file exists.
    assert main.mongo.db[main.UPLOAD_CHUNK_COLLECTION].count_documents({}) == 0
    assert main.mongo.db[main.UPLOAD_SESSION_COLLECTION].count_documents({}) == 0


def test_a_missing_piece_stops_the_finish(client, monkeypatch):
    monkeypatch.setattr(main, 'CHAT_MEDIA_CHUNK_BYTES', 64)

    user = make_user('chunker_two')

    payload = MP4 + b'\x01' * 100

    upload_id = start(client, user, len(payload)).get_json()['upload_id']

    piece(client, user, upload_id, 0, payload[:64])

    refused = finish(client, user, upload_id)

    assert refused.status_code == 400
    assert refused.get_json()['code'] == 'missing_chunks'


def test_another_account_cannot_touch_the_upload(client):
    owner = make_user('chunker_three')
    stranger = make_user('chunker_four')

    upload_id = start(client, owner, 200).get_json()['upload_id']

    assert piece(client, stranger, upload_id, 0, b'x' * 10).status_code == 404
    assert finish(client, stranger, upload_id).status_code == 404


def test_a_piece_larger_than_the_piece_size_is_refused(client):
    user = make_user('chunker_five')

    upload_id = start(client, user, 200).get_json()['upload_id']

    response = piece(
        client, user, upload_id, 0, b'x' * (main.CHAT_MEDIA_CHUNK_BYTES + 1)
    )

    assert response.status_code == 413
    assert response.get_json()['code'] == 'chunk_too_large'


def test_an_upload_may_not_declare_more_than_one_file_holds(client):
    user = make_user('chunker_six')

    response = start(client, user, main.CHAT_MEDIA_MAX_BYTES + 1)

    assert response.status_code == 413
    assert response.get_json()['code'] == 'file_too_large'


def test_an_upload_can_be_given_up(client):
    user = make_user('chunker_seven')

    upload_id = start(client, user, 200).get_json()['upload_id']

    piece(client, user, upload_id, 0, b'x' * 10)

    dropped = client.delete(
        '/api/community/upload/session/%s' % upload_id,
        headers=auth(user)
    )

    assert dropped.status_code == 200
    assert main.mongo.db[main.UPLOAD_CHUNK_COLLECTION].count_documents({}) == 0


# ------------------------------------------------------------ the message

def test_a_message_carries_its_length_and_its_thumbnail(client):
    person = make_user('sender')

    uploaded = upload(
        client, person, MP4, 'holiday.mp4', thumbnail=data_url(JPG), duration='7'
    ).get_json()

    sent = client.post('/api/community/send', json={
        'room': 'global_group',
        'file_url': uploaded['file_url'],
        'file_type': uploaded['file_type'],
        'file_name': uploaded['file_name'],
        'file_size': uploaded['file_size'],
        'media_duration': uploaded['duration'],
        'thumbnail_url': uploaded['thumbnail_url']
    }, headers=auth(person))

    assert sent.status_code == 201, sent.get_json()

    data = sent.get_json()['data']

    assert data['message_type'] == 'video'
    assert data['media_duration'] == 7
    assert data['thumbnail_url'] == uploaded['thumbnail_url']


def test_a_thumbnail_from_another_host_is_dropped(client):
    person = make_user('sender_two')

    sent = client.post('/api/community/send', json={
        'room': 'global_group',
        'file_url': '/api/community/media/abc123',
        'file_type': 'video/mp4',
        'thumbnail_url': 'https://example.com/tracker.gif'
    }, headers=auth(person))

    assert sent.status_code == 201
    assert sent.get_json()['data']['thumbnail_url'] == ''


def test_a_message_length_past_the_cap_is_refused(client):
    person = make_user('sender_three')

    sent = client.post('/api/community/send', json={
        'room': 'global_group',
        'file_url': '/api/community/media/abc123',
        'file_type': 'video/mp4',
        'media_duration': 4000
    }, headers=auth(person))

    assert sent.status_code == 400
    assert sent.get_json()['code'] == 'duration_too_long'


# ------------------------------------------------------------- the playing

def test_a_voice_note_answers_a_range_so_it_can_be_seeked(client):
    user = make_user('listener')

    body = upload(client, user, OGG, 'voice.ogg').get_json()

    assert body['media_kind'] == 'audio'

    served = client.get(body['file_url'], headers={'Range': 'bytes=0-9'})

    assert served.status_code == 206
    assert served.data == OGG[:10]
    assert served.headers['Content-Range'] == 'bytes 0-9/%d' % len(OGG)
    assert served.headers['Accept-Ranges'] == 'bytes'


def test_a_webm_with_a_picture_track_is_a_video(client):
    user = make_user('listener_three')

    with_video = WEBM + b'V_VP8' + b'\x00' * 32

    body = upload(client, user, with_video, 'clip.webm').get_json()

    assert body['media_kind'] == 'video'


def test_a_phone_recording_and_a_browser_recording_are_both_audio(client):
    user = make_user('listener_two')

    for payload, name in ((WEBM, 'voice.webm'), (MP3, 'voice.mp3'), (OGG, 'voice.ogg')):
        body = upload(client, user, payload, name).get_json()

        assert body['media_kind'] == 'audio', name

        served = client.get(body['file_url'])

        assert served.headers['Content-Disposition'].startswith('inline')
