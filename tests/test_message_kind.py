"""A voice note is stored as an audio message, not as text.

The client sends the file and leaves the type out, so the server used to file
every voice note as a text message with a zero duration. The file now decides.
"""

from conftest import auth, main, make_user


def test_the_file_type_decides_when_no_type_is_given():
    assert main.message_kind_of(None, 'audio/webm') == 'audio'
    assert main.message_kind_of('', 'audio/ogg') == 'audio'
    assert main.message_kind_of(None, 'image/png') == 'image'
    assert main.message_kind_of(None, 'video/mp4') == 'video'
    assert main.message_kind_of(None, '') == 'text'
    assert main.message_kind_of(None, None) == 'text'
    assert main.message_kind_of(None, 'application/pdf') == 'text'


def test_a_stated_type_is_kept():
    assert main.message_kind_of('location', 'audio/webm') == 'location'


def test_a_voice_note_sent_to_a_room_is_stored_as_audio(client):
    person = make_user('voice_sender')
    sent = client.post('/api/community/send', json={
        'room': 'global_group',
        'username': 'voice_sender',
        'file_url': '/api/community/media/abc123',
        'file_type': 'audio/webm',
        'file_name': 'voice-1.webm',
        'file_size': 16050,
    }, headers=auth(person))

    assert sent.status_code == 201, sent.get_json()
    data = sent.get_json()['data']
    assert data['file_type'] == 'audio/webm'
    assert data['message_type'] == 'audio'

    row = main.mongo.db.community_messages.find_one({'file_name': 'voice-1.webm'})
    assert row is not None
    assert row['message_type'] == 'audio'


def test_the_length_of_a_voice_note_is_kept(client):
    person = make_user('voice_sender_two')
    sent = client.post('/api/community/send', json={
        'room': 'global_group',
        'username': 'voice_sender_two',
        'file_url': '/api/community/media/def456',
        'file_type': 'audio',
        'file_name': 'voice-2.webm',
        'file_size': 9000,
        'voice_duration': 4,
    }, headers=auth(person))

    assert sent.status_code == 201, sent.get_json()
    data = sent.get_json()['data']
    assert data['message_type'] == 'audio'
    assert data['voice_duration'] == 4
