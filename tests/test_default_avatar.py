"""The default avatar: the bytes and the address every account falls back to."""


def test_the_default_avatar_is_served_by_the_api(client):
    response = client.get('/static/uploads/default.jpg')

    assert response.status_code == 200
    assert response.headers['Content-Type'] == 'image/jpeg'
    assert response.headers['Cache-Control'].startswith('public')

    body = response.get_data()
    assert body[:2] == b'\xff\xd8', 'a JPEG starts with SOI'
    assert body[-2:] == b'\xff\xd9', 'and ends with EOI'
    assert len(body) > 2000


def test_the_path_the_api_hands_out_is_the_one_served(client):
    from conftest import main

    assert main.DEFAULT_PROFILE_PIC == 'static/uploads/default.jpg'

    response = client.get('/' + main.DEFAULT_PROFILE_PIC)

    assert response.status_code == 200
    assert response.headers['Content-Type'] == 'image/jpeg'
    assert response.get_data() == main.DEFAULT_AVATAR_JPEG


def test_the_jpeg_extension_alias_works_too(client):
    response = client.get('/static/uploads/default.jpeg')

    assert response.status_code == 200
    assert response.headers['Content-Type'] == 'image/jpeg'
