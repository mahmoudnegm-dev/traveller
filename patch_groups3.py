import io
import ast

MAIN = '/tmp/traveller/main.py'
GROUPS_TEST = '/tmp/traveller/tests/test_groups.py'


def load(path):
    return io.open(path, encoding='utf-8', newline='').read()


def save(path, text):
    io.open(path, 'w', encoding='utf-8', newline='').write(text)


def make_patch(path, old, new, label):
    text = load(path)
    assert text.count(old) == 1, (label, text.count(old))
    save(path, text.replace(old, new))


# the second join route: the public shelf door
make_patch(
    MAIN,
    '        members.append(username)\r\n',
    '        if group_status(row) != GROUP_STATUS_APPROVED:\r\n'
    '\r\n'
    '            return jsonify({\r\n'
    '                "status": "error",\r\n'
    '                "message": "This group is waiting for review.",\r\n'
    '                "code": "group_pending"\r\n'
    '            }), 403\r\n'
    '\r\n'
    '        members.append(username)\r\n',
    'public join',
)

ast.parse(load(MAIN))

# the groups tests are about what happens once a group is live, so the helper
# walks it through review the way staff would
make_patch(
    GROUPS_TEST,
    "def create_group(client, user, name='Nile sailors', description='', privacy=None):\n"
    '    body = {"room_name": name, "description": description}\n'
    '    if privacy:\n'
    '        body["privacy"] = privacy\n'
    '    return client.post(\'/api/community/groups\', json=body, headers=auth(user))\n',
    "def review_group(client, room_id, decision='approve'):\n"
    '    """Staff decide. A member\'s group is not live until they do."""\n'
    "    staff = make_user('staffer', role='admin')\n"
    '    return client.post(\'/api/admin/groups/\' + room_id + \'/review\',\n'
    '                       json={"decision": decision}, headers=auth(staff))\n'
    '\n'
    '\n'
    "def create_group(client, user, name='Nile sailors', description='', privacy=None):\n"
    '    body = {"room_name": name, "description": description}\n'
    '    if privacy:\n'
    '        body["privacy"] = privacy\n'
    '    response = client.post(\'/api/community/groups\', json=body, headers=auth(user))\n'
    '    # A member\'s new group waits for staff review; these tests are about a\n'
    '    # group that is already live, so approve it here.\n'
    '    if response.status_code == 201 and not user.get(\'role\'):\n'
    '        review_group(client, response.get_json()[\'data\'][\'room_id\'])\n'
    '    return response\n',
    'test helper',
)

print('join guard + test helper patched')
