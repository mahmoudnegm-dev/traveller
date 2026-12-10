"""A group's picture: stored, sniffed, served, and changed by its staff."""

import io

from conftest import auth, main, make_user


PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 200

JPG = b'\xff\xd8\xff\xe0' + b'\x00' * 200


def make_group(client, owner, members=('member',)):
    for name in members:
        if main.mongo.db.users.find_one({'username': name}) is None:
            make_user(name)

    response = client.post(
        '/api/community/create-room',
        json={'room_name': 'nile explorers', 'members': list(members)},
        headers=auth(owner)
    )

    assert response.status_code == 201, response.get_json()

    return response.get_json()['room_id']


def upload(client, user, room_id, data=PNG, name='team.png'):
    return client.post(
        '/api/community/room/%s/photo' % room_id,
        data={'file': (io.BytesIO(data), name)},
        headers=auth(user),
        content_type='multipart/form-data'
    )


def test_the_owner_sets_a_group_picture(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    response = upload(client, owner, room_id)

    assert response.status_code == 200, response.get_json()

    photo = response.get_json()['photo']

    assert photo.startswith('/api/community/media/')

    row = main.mongo.db.custom_rooms.find_one({'room_id': room_id})

    assert row['photo_url'] == photo

    # The picture is served as an image, inline, from the same media route as
    # every other upload.
    served = client.get(photo)

    assert served.status_code == 200
    assert served.headers['Content-Type'].startswith('image/')
    assert served.headers['Content-Disposition'].startswith('inline')


def test_the_picture_is_in_every_place_the_group_is_listed(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    photo = upload(client, owner, room_id).get_json()['photo']

    info = client.get(
        '/api/community/room/' + room_id,
        headers=auth(owner)
    ).get_json()

    assert info['photo'] == photo

    rooms = client.get(
        '/api/community/rooms',
        headers=auth(owner)
    ).get_json()

    assert [row['photo'] for row in rooms if row['room_id'] == room_id] == [photo]

    group = client.get(
        '/api/community/groups/%s' % room_id,
        headers=auth(owner)
    ).get_json()

    assert group['data']['photo'] == photo

    # An open group is listed publicly, with its picture.
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room_id},
        {'$set': {'is_public': True}}
    )

    listed = client.get(
        '/api/community/public-groups',
        headers=auth(owner)
    ).get_json()

    assert [row['photo'] for row in listed if row['room_id'] == room_id] == [photo]


def test_a_member_cannot_set_the_picture(client):
    owner = make_user('owner')
    member = make_user('member')

    room_id = make_group(client, owner)

    response = upload(client, member, room_id)

    assert response.status_code == 403
    assert response.get_json()['code'] == 'not_allowed'

    assert main.mongo.db.custom_rooms.find_one(
        {'room_id': room_id}
    ).get('photo_url') in (None, '')


def test_only_a_picture_is_accepted(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    response = upload(
        client,
        owner,
        room_id,
        data=b'<html><body>not a picture</body></html>',
        name='page.html'
    )

    assert response.status_code == 400
    assert response.get_json()['field'] == 'file'


def test_a_new_picture_replaces_the_old_one(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    first = upload(client, owner, room_id).get_json()['photo']

    second = upload(client, owner, room_id, data=JPG, name='team.jpg').get_json()['photo']

    assert first != second

    # The bytes of the old picture are gone, not just the address.
    assert main.mongo.db['fs.files'].count_documents({}) == 1

    assert client.get(first).status_code == 404
    assert client.get(second).status_code == 200


def test_the_picture_can_be_cleared(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    photo = upload(client, owner, room_id).get_json()['photo']

    cleared = client.delete(
        '/api/community/room/%s/photo' % room_id,
        headers=auth(owner)
    )

    assert cleared.status_code == 200
    assert cleared.get_json()['photo'] == ''

    assert main.mongo.db.custom_rooms.find_one(
        {'room_id': room_id}
    )['photo_url'] == ''

    assert main.mongo.db['fs.files'].count_documents({}) == 0

    assert client.get(photo).status_code == 404
