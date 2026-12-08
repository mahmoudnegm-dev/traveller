import io
import ast

PATH = '/tmp/traveller/main.py'
text = io.open(PATH, encoding='utf-8', newline='').read()


def patch(old, new, label):
    global text
    assert text.count(old) == 1, (label, text.count(old))
    text = text.replace(old, new)


# the chat room list tells the owner their group is still waiting
patch(
    '                "is_group": bool(room.get("is_group")),\r\n'
    '                "created_at": serialize_datetime(\r\n',
    '                "is_group": bool(room.get("is_group")),\r\n'
    '                "status": group_status(room),\r\n'
    '                "created_at": serialize_datetime(\r\n',
    'rooms list',
)

# an open group that has not been approved is not on the public shelf
patch(
    '            mongo.db.custom_rooms.find({\r\n'
    '                "is_public": True,\r\n'
    '                "closed": {"$ne": True}\r\n'
    '            }).limit(100)\r\n',
    '            mongo.db.custom_rooms.find({\r\n'
    '                "is_public": True,\r\n'
    '                "closed": {"$ne": True},\r\n'
    '                "status": {\r\n'
    '                    "$nin": [\r\n'
    '                        GROUP_STATUS_PENDING,\r\n'
    '                        GROUP_STATUS_REJECTED\r\n'
    '                    ]\r\n'
    '                }\r\n'
    '            }).limit(100)\r\n',
    'public groups',
)

io.open(PATH, 'w', encoding='utf-8', newline='').write(text)
ast.parse(io.open(PATH, encoding='utf-8').read())
print('second group patch applied')
