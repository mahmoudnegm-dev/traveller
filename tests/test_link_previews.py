"""The card under a link: read by the server from the page itself.

The sender can ask for a card. The sender cannot write one.
"""

from conftest import auth, main, make_user


PAGE = """<html><head>
<title>Fallback title</title>
<meta property="og:title" content="Aswan in October">
<meta property="og:description" content="The best month for the high dam.">
<meta property="og:image" content="/images/aswan.jpg">
<meta property="og:site_name" content="Nile Notes">
</head><body><p>words</p></body></html>
"""

BARE = """<html><head></head><body><p>words only</p></body></html>"""


def page_reader(html=PAGE, final='https://notes.example/aswan'):
    """A stand-in for the network: no test reaches the internet."""

    def read(url):
        return html, final

    return read


def allow_public(monkeypatch):
    monkeypatch.setattr(
        main,
        'address_is_public',
        lambda host: (True, None)
    )


def test_a_link_becomes_a_card_from_the_page_itself(client, monkeypatch):
    user = make_user('reader')

    allow_public(monkeypatch)
    monkeypatch.setattr(main, 'read_link_page', page_reader())

    response = client.post(
        '/api/community/link-preview',
        json={'url': 'https://notes.example/aswan'},
        headers=auth(user)
    )

    assert response.status_code == 200, response.get_json()

    preview = response.get_json()['preview']

    assert preview['title'] == 'Aswan in October'
    assert preview['description'] == 'The best month for the high dam.'
    # A relative picture is resolved against the page it came from.
    assert preview['image'] == 'https://notes.example/images/aswan.jpg'
    assert preview['site_name'] == 'Nile Notes'
    assert preview['url'] == 'https://notes.example/aswan'


def test_the_page_is_read_once_and_kept(client, monkeypatch):
    user = make_user('reader')

    allow_public(monkeypatch)

    calls = []

    def counted(url):
        calls.append(url)
        return PAGE, 'https://notes.example/aswan'

    monkeypatch.setattr(main, 'read_link_page', counted)

    for _ in range(3):

        response = client.post(
            '/api/community/link-preview',
            json={'url': 'https://notes.example/aswan'},
            headers=auth(user)
        )

        assert response.status_code == 200

    assert len(calls) == 1
    assert main.mongo.db.community_link_previews.count_documents({}) == 1


def test_a_sender_cannot_write_the_card(client, monkeypatch):
    author = make_user('author')

    allow_public(monkeypatch)
    monkeypatch.setattr(main, 'read_link_page', page_reader())

    response = client.post(
        '/api/community/send',
        json={
            'room': 'global_group',
            'message': 'look at https://notes.example/aswan',
            'link_preview': {
                'title': 'Totally the bank',
                'image': 'https://evil.example/bank.png'
            }
        },
        headers=auth(author)
    )

    assert response.status_code == 201, response.get_json()

    card = response.get_json()['data']['link_preview']

    # What the page says, not what the sender typed.
    assert card['title'] == 'Aswan in October'
    assert 'evil.example' not in (card['image'] or '')


def test_a_message_without_a_request_carries_no_card(client, monkeypatch):
    author = make_user('author')

    allow_public(monkeypatch)

    def never(url):
        raise AssertionError('nothing should be fetched')

    monkeypatch.setattr(main, 'read_link_page', never)

    response = client.post(
        '/api/community/send',
        json={
            'room': 'global_group',
            'message': 'look at https://notes.example/aswan'
        },
        headers=auth(author)
    )

    assert response.status_code == 201
    assert response.get_json()['data']['link_preview'] is None


def test_the_servers_own_network_is_not_fetchable(client, monkeypatch):
    user = make_user('reader')

    for url in (
        'http://127.0.0.1:8080/admin',
        'http://169.254.169.254/latest/meta-data/',
        'http://10.0.0.5/'
    ):

        response = client.post(
            '/api/community/link-preview',
            json={'url': url},
            headers=auth(user)
        )

        assert response.status_code == 422, url
        assert response.get_json()['reason'] == 'private_address'


def test_only_http_links_are_previewed(client, monkeypatch):
    user = make_user('reader')

    for url in ('javascript:alert(1)', 'file:///etc/passwd', 'ftp://x.example/a'):

        response = client.post(
            '/api/community/link-preview',
            json={'url': url},
            headers=auth(user)
        )

        assert response.status_code == 422
        assert response.get_json()['reason'] == 'not_a_link'


def test_a_page_with_nothing_to_show_has_no_card(client, monkeypatch):
    user = make_user('reader')

    allow_public(monkeypatch)
    monkeypatch.setattr(
        main,
        'read_link_page',
        page_reader(html=BARE)
    )

    response = client.post(
        '/api/community/link-preview',
        json={'url': 'https://notes.example/bare'},
        headers=auth(user)
    )

    assert response.status_code == 422
    assert response.get_json()['reason'] == 'no_preview'
    assert main.mongo.db.community_link_previews.count_documents({}) == 0


def test_the_card_travels_with_the_message_and_its_copy(client, monkeypatch):
    author = make_user('author')
    reader = make_user('reader')

    allow_public(monkeypatch)
    monkeypatch.setattr(main, 'read_link_page', page_reader())

    room = client.post(
        '/api/community/create-room',
        json={'room_name': 'nile talk', 'members': ['reader']},
        headers=auth(author)
    ).get_json()['room_id']

    sent = client.post(
        '/api/community/send',
        json={
            'room': room,
            'message': 'read this https://notes.example/aswan',
            'link_preview': True
        },
        headers=auth(author)
    )

    assert sent.status_code == 201, sent.get_json()

    msg_id = sent.get_json()['data']['msg_id']

    history = client.get(
        '/api/community/history?room=' + room,
        headers=auth(reader)
    ).get_json()

    assert history[0]['link_preview']['title'] == 'Aswan in October'

    other = client.post(
        '/api/community/create-room',
        json={'room_name': 'forwarded here'},
        headers=auth(author)
    ).get_json()['room_id']

    copied = client.post(
        '/api/community/forward',
        json={'msg_id': msg_id, 'rooms': [other]},
        headers=auth(author)
    )

    assert copied.status_code == 201, copied.get_json()

    copy = main.mongo.db.community_messages.find_one({'room': other})

    assert copy['link_preview']['title'] == 'Aswan in October'


def test_a_link_needs_a_signed_in_caller(client):
    response = client.post(
        '/api/community/link-preview',
        json={'url': 'https://notes.example/aswan'}
    )

    assert response.status_code == 401
    assert response.get_json()['code'] == 'auth_required'
