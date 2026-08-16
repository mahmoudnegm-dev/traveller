import os
from flask import Flask, jsonify, request, make_response, Response
from flask_bcrypt import Bcrypt
from flask_cors import CORS
from flask_pymongo import PyMongo
from bson.objectid import ObjectId
from bson import json_util
from gridfs import GridFS
from datetime import datetime, timedelta
import json
import requests
from dotenv import load_dotenv


# ============================================================
# 1. ENVIRONMENT / APP CONFIG
# ============================================================

load_dotenv()

app = Flask(__name__)

app.config['SECRET_KEY'] = os.environ.get(
    'SECRET_KEY',
    'secure_prod_key_2026'
)

app.config['MONGO_URI'] = os.environ.get('MONGO_URI')

app.config['JSON_SORT_KEYS'] = False


# ============================================================
# 2. CORS
# ============================================================

CORS(
    app,
    resources={r"/*": {"origins": "*"}},
    supports_credentials=True
)


@app.after_request
def after_request(response):
    response.headers.add(
        'Access-Control-Allow-Origin',
        '*'
    )

    response.headers.add(
        'Access-Control-Allow-Headers',
        'Content-Type,Authorization,X-Requested-With'
    )

    response.headers.add(
        'Access-Control-Allow-Methods',
        'GET,PUT,POST,DELETE,OPTIONS'
    )

    response.headers.add(
        'Access-Control-Max-Age',
        '86400'
    )

    return response


# ============================================================
# 3. DATABASE
# ============================================================

mongo = PyMongo(app)

bcrypt = Bcrypt(app)

# MongoDB GridFS
# Used for community files / images / voice notes
try:
    fs = GridFS(mongo.db)
except Exception:
    fs = None


# ============================================================
# 4. AI CONFIGURATION
# ============================================================

GROQ_API_URL = (
    "https://api.groq.com/openai/v1/chat/completions"
)

GROQ_API_KEY = os.environ.get(
    "GROQ_API_KEY",
    "gsk_xxxx"
)


# ============================================================
# 5. CONSTANTS / HELPERS
# ============================================================

DEFAULT_PROFILE_PIC = "static/uploads/default.jpg"

GLOBAL_ROOM = "global_group"

MAX_HISTORY_LIMIT = 100

MAX_SEARCH_LIMIT = 100


def utc_now():
    """
    Centralized UTC datetime helper.
    """
    return datetime.utcnow()


def iso_utc(dt=None):
    """
    Convert datetime to frontend-friendly ISO string.
    """
    if dt is None:
        dt = utc_now()

    return dt.strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def safe_object_id(value):
    """
    Safely convert a value into ObjectId.
    """
    try:
        return ObjectId(str(value))
    except Exception:
        return None


def normalize_limit(value, default=50, maximum=MAX_HISTORY_LIMIT):
    """
    Safely normalize pagination limits.
    """
    try:
        value = int(value)
    except Exception:
        value = default

    if value < 1:
        value = default

    if value > maximum:
        value = maximum

    return value


def get_user_by_username(username):
    """
    Get user by username.
    """
    if not username:
        return None

    return mongo.db.users.find_one({
        "username": username
    })


def get_user_by_id(user_id):
    """
    Get user by MongoDB ID.
    """
    object_id = safe_object_id(user_id)

    if not object_id:
        return None

    return mongo.db.users.find_one({
        "_id": object_id
    })


def get_profile_pic(username):
    """
    Get user's current profile picture.
    """
    user = get_user_by_username(username)

    if user:
        return user.get(
            'profile_pic',
            DEFAULT_PROFILE_PIC
        )

    return DEFAULT_PROFILE_PIC


def get_community_joined_at(username):
    """
    Returns the exact community registration timestamp.

    New users receive community_joined_at during registration.

    Old accounts that don't have the field are treated as
    existing community members so their old history is preserved.
    """
    user = get_user_by_username(username)

    if not user:
        return None

    return user.get('community_joined_at')


def serialize_datetime(value):
    """
    Convert Mongo datetime/string safely for JSON.
    """
    if isinstance(value, datetime):
        return iso_utc(value)

    if value is None:
        return None

    return str(value)


def build_message_response(msg):
    """
    Normalize old and new community messages.

    This keeps compatibility with existing frontend code while
    exposing the new message capabilities.
    """

    created_at = msg.get('created_at')

    if isinstance(created_at, datetime):
        created_at_value = iso_utc(created_at)
    elif created_at:
        created_at_value = str(created_at)
    else:
        created_at_value = None

    reactions = msg.get(
        'reactions',
        {}
    )

    if not isinstance(reactions, dict):
        reactions = {}

    reaction_counts = {}

    for emoji in reactions.values():
        if emoji:
            reaction_counts[emoji] = (
                reaction_counts.get(emoji, 0) + 1
            )

    read_by = msg.get(
        'read_by',
        []
    )

    if not isinstance(read_by, list):
        read_by = []

    poll = msg.get('poll')

    if poll and isinstance(poll, dict):
        options = poll.get(
            'options',
            []
        )

        normalized_options = []

        for option in options:
            if isinstance(option, dict):
                normalized_options.append({
                    "id": option.get("id"),
                    "text": option.get("text", ""),
                    "votes": option.get("votes", 0)
                })
            else:
                normalized_options.append({
                    "id": str(option),
                    "text": str(option),
                    "votes": 0
                })

        poll = {
            "question": poll.get(
                "question",
                ""
            ),
            "options": normalized_options,
            "multiple": bool(
                poll.get("multiple", False)
            ),
            "total_votes": poll.get(
                "total_votes",
                sum(
                    int(option.get("votes", 0))
                    for option in normalized_options
                )
            )
        }

    return {
        "msg_id": str(msg.get('_id')),
        "room": msg.get(
            'room',
            GLOBAL_ROOM
        ),

        "username": msg.get(
            'username'
        ),

        "profile_pic": msg.get(
            'profile_pic',
            DEFAULT_PROFILE_PIC
        ),

        "message": msg.get(
            'message',
            ''
        ),

        "file_url": msg.get(
            'file_url',
            ''
        ),

        "file_type": msg.get(
            'file_type',
            ''
        ),

        "file_name": msg.get(
            'file_name',
            ''
        ),

        "file_size": msg.get(
            'file_size',
            0
        ),

        "message_type": msg.get(
            'message_type',
            'text'
        ),

        "voice_duration": msg.get(
            'voice_duration',
            0
        ),

        "reply_to": msg.get(
            'reply_to'
        ),

        "edited": bool(
            msg.get(
                'edited',
                False
            )
        ),

        "deleted": bool(
            msg.get(
                'deleted',
                False
            )
        ),

        "location": msg.get(
            'location'
        ),

        "destination": msg.get(
            'destination'
        ),

        "trip_plan": msg.get(
            'trip_plan'
        ),

        "system_event": msg.get(
            'system_event'
        ),

        "reactions": reactions,

        "reaction_counts": reaction_counts,

        "read_by": read_by,

        "poll": poll,

        "timestamp": msg.get(
            'timestamp',
            ''
        ),

        "created_at": created_at_value
    }


def parse_iso_datetime(value):
    """
    Parse common ISO datetime formats.
    """
    if not value:
        return None

    try:
        value = value.replace(
            'Z',
            ''
        )

        return datetime.fromisoformat(value)

    except Exception:
        return None


def create_indexes():
    """
    Create useful MongoDB indexes.

    Safe to run repeatedly.
    """
    try:
        mongo.db.users.create_index(
            "username",
            unique=True
        )

        mongo.db.users.create_index(
            "email",
            unique=True
        )

        mongo.db.community_messages.create_index(
            [
                ("room", 1),
                ("created_at", 1)
            ]
        )

        mongo.db.community_messages.create_index(
            [
                ("room", 1),
                ("timestamp", 1)
            ]
        )

        mongo.db.community_messages.create_index(
            [
                ("room", 1),
                ("username", 1)
            ]
        )

        mongo.db.community_messages.create_index(
            [
                ("message", "text")
            ]
        )

        mongo.db.custom_rooms.create_index(
            "room_id",
            unique=True
        )

        mongo.db.community_presence.create_index(
            "username",
            unique=True
        )

        mongo.db.community_typing.create_index(
            [
                ("room", 1),
                ("username", 1)
            ],
            unique=True
        )

    except Exception:
        # Never prevent the application from starting
        # because an index already exists or MongoDB temporarily
        # refuses index creation.
        pass


# Try creating indexes without breaking startup.
try:
    create_indexes()
except Exception:
    pass


# ============================================================
# 6. STATUS
# ============================================================

@app.route('/')
def status():
    return jsonify({
        "status": "running",
        "environment": "production",
        "features": "whatsapp_suite_enabled",
        "community": {
            "persistent_private_chat": True,
            "responsive_chat_support": True,
            "reactions": True,
            "reply": True,
            "edit": True,
            "delete": True,
            "typing": True,
            "presence": True,
            "read_receipts": True,
            "unread_counts": True,
            "polls": True,
            "search": True,
            "gridfs_media": True,
            "pin_messages": False
        }
    }), 200


# ============================================================
# 7. REGISTER
# ============================================================

@app.route(
    '/register',
    methods=['POST', 'OPTIONS']
)
def register():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        )

        if (
            not data
            or not data.get('email')
            or not data.get('username')
            or not data.get('password')
        ):
            return jsonify({
                "status": "error",
                "message": "Missing required data"
            }), 400

        if mongo.db.users.find_one({
            "$or": [
                {
                    "email": data['email']
                },
                {
                    "username": data['username']
                }
            ]
        }):
            return jsonify({
                "status": "error",
                "message": "User already exists!"
            }), 409

        now = utc_now()

        hashed_pw = bcrypt.generate_password_hash(
            data['password']
        ).decode('utf-8')

        user_doc = {
            "username": data.get(
                'username'
            ),

            "email": data.get(
                'email'
            ),

            "password": hashed_pw,

            "profile_pic": DEFAULT_PROFILE_PIC,

            # NEW:
            # Exact moment the user joined the community.
            "community_joined_at": now,

            # NEW:
            # Presence metadata.
            "last_seen": now,

            "online": False,

            "created_at": now
        }

        mongo.db.users.insert_one(
            user_doc
        )

        return jsonify({
            "status": "success",
            "message": "Account created successfully!"
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": "Registration service error"
        }), 500


# ============================================================
# 8. LOGIN
# ============================================================

@app.route(
    '/login',
    methods=['POST', 'OPTIONS']
)
def login():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        )

        user = mongo.db.users.find_one({
            "$or": [
                {
                    "email": data.get(
                        'email'
                    )
                },
                {
                    "username": data.get(
                        'username'
                    )
                }
            ]
        })

        if user and bcrypt.check_password_hash(
            user['password'],
            data['password']
        ):

            now = utc_now()

            mongo.db.users.update_one(
                {
                    "_id": user['_id']
                },
                {
                    "$set": {
                        "online": True,
                        "last_seen": now
                    }
                }
            )

            return jsonify({
                "status": "success",

                "username": user['username'],

                "user_id": str(
                    user['_id']
                ),

                "profile_pic": user.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                ),

                # Added without removing anything.
                "community_joined_at": (
                    iso_utc(
                        user.get(
                            'community_joined_at'
                        )
                    )
                    if user.get(
                        'community_joined_at'
                    )
                    else None
                ),

                "message": "Login successful!"
            }), 200

        return jsonify({
            "status": "error",
            "message": "Invalid credentials"
        }), 401

    except Exception:

        return jsonify({
            "status": "error",
            "message": "Login currently unavailable"
        }), 500


# ============================================================
# 9. UPDATE PROFILE
# ============================================================

@app.route(
    '/api/update-profile',
    methods=['POST', 'OPTIONS']
)
def update_profile():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        )

        user_id = data.get(
            'user_id'
        )

        if not user_id:
            return jsonify({
                "status": "error",
                "message": "ID required"
            }), 400

        update_fields = {}

        if data.get('username'):
            update_fields['username'] = (
                data['username']
            )

        if data.get('email'):
            update_fields['email'] = (
                data['email']
            )

        if data.get('profile_pic'):
            update_fields['profile_pic'] = (
                data['profile_pic']
            )

        if update_fields:

            mongo.db.users.update_one(
                {
                    "_id": ObjectId(
                        str(user_id)
                    )
                },
                {
                    "$set": update_fields
                }
            )

        return jsonify({
            "status": "success",
            "message": "Profile updated successfully!"
        }), 200

    except Exception:

        return jsonify({
            "status": "error",
            "message": "Update failed"
        }), 500


# ============================================================
# 10. COMMUNITY HISTORY
# ============================================================

@app.route(
    '/api/community/history',
    methods=['GET']
)
def get_room_history():

    try:

        room = request.args.get(
            'room',
            GLOBAL_ROOM
        )

        username = request.args.get(
            'username'
        )

        user_id = request.args.get(
            'user_id'
        )

        limit = normalize_limit(
            request.args.get(
                'limit',
                50
            )
        )

        after = parse_iso_datetime(
            request.args.get(
                'after'
            )
        )

        before = parse_iso_datetime(
            request.args.get(
                'before'
            )
        )

        query = {
            "room": room
        }

        # ----------------------------------------------------
        # GLOBAL GROUP CUTOFF
        # ----------------------------------------------------
        #
        # Only NEW registered users are filtered from the exact
        # moment they joined the community.
        #
        # Existing accounts without the field continue to see
        # their previous history.
        #
        if room == GLOBAL_ROOM and username:

            joined_at = (
                get_community_joined_at(
                    username
                )
            )

            if joined_at:

                query["$or"] = [
                    {
                        "created_at": {
                            "$gte": joined_at
                        }
                    },

                    # Compatibility for very old records.
                    {
                        "created_at": {
                            "$exists": False
                        }
                    }
                ]

        # ----------------------------------------------------
        # INCREMENTAL MESSAGES
        # ----------------------------------------------------

        if after:

            query.setdefault(
                "$and",
                []
            ).append({
                "created_at": {
                    "$gt": after
                }
            })

        # ----------------------------------------------------
        # BEFORE PAGINATION
        # ----------------------------------------------------

        if before:

            query.setdefault(
                "$and",
                []
            ).append({
                "created_at": {
                    "$lt": before
                }
            })

        # ----------------------------------------------------
        # NEW DATA SORTING
        # ----------------------------------------------------

        messages = list(
            mongo.db.community_messages.find(
                query
            ).sort(
                [
                    (
                        "created_at",
                        1
                    ),
                    (
                        "timestamp",
                        1
                    ),
                    (
                        "_id",
                        1
                    )
                ]
            ).limit(
                limit
            )
        )

        messages_list = [
            build_message_response(
                msg
            )
            for msg in messages
        ]

        return jsonify(
            messages_list
        ), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 11. SEND COMMUNITY MESSAGE
# ============================================================

@app.route(
    '/api/community/send',
    methods=['POST', 'OPTIONS']
)
def send_community_msg():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room = data.get(
            'room',
            GLOBAL_ROOM
        )

        username = data.get(
            'username'
        )

        if not username:

            return jsonify({
                "status": "error",
                "message": "Username is required"
            }), 400

        user_info = get_user_by_username(
            username
        )

        p_pic = (
            user_info.get(
                'profile_pic',
                DEFAULT_PROFILE_PIC
            )
            if user_info
            else DEFAULT_PROFILE_PIC
        )

        now = utc_now()

        message_type = data.get(
            'message_type',
            'text'
        )

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": p_pic,

            "message": data.get(
                'message',
                ''
            ),

            "file_url": data.get(
                'file_url',
                ''
            ),

            "file_type": data.get(
                'file_type',
                ''
            ),

            "file_name": data.get(
                'file_name',
                ''
            ),

            "file_size": data.get(
                'file_size',
                0
            ),

            "message_type": message_type,

            "voice_duration": data.get(
                'voice_duration',
                0
            ),

            "reply_to": data.get(
                'reply_to'
            ),

            "location": data.get(
                'location'
            ),

            "destination": data.get(
                'destination'
            ),

            "trip_plan": data.get(
                'trip_plan'
            ),

            "system_event": data.get(
                'system_event'
            ),

            "poll": data.get(
                'poll'
            ),

            "reactions": {},

            "read_by": [
                username
            ],

            "edited": False,

            "deleted": False,

            # Keep the old timestamp field.
            "timestamp": now.strftime(
                '%H:%M'
            ),

            # New accurate sorting field.
            "created_at": now
        }

        result = (
            mongo.db.community_messages
            .insert_one(
                new_msg
            )
        )

        new_msg['_id'] = (
            result.inserted_id
        )

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 12. INCREMENTAL NEW MESSAGES
# ============================================================

@app.route(
    '/api/community/messages/new',
    methods=['GET']
)
def get_new_messages():

    try:

        room = request.args.get(
            'room',
            GLOBAL_ROOM
        )

        username = request.args.get(
            'username'
        )

        after = parse_iso_datetime(
            request.args.get(
                'after'
            )
        )

        if not after:

            return jsonify({
                "status": "error",
                "message": "after timestamp is required"
            }), 400

        query = {
            "room": room,
            "created_at": {
                "$gt": after
            }
        }

        if room == GLOBAL_ROOM and username:

            joined_at = (
                get_community_joined_at(
                    username
                )
            )

            if joined_at:

                query["created_at"]["$gte"] = (
                    max(
                        after,
                        joined_at
                    )
                )

        messages = (
            mongo.db.community_messages
            .find(query)
            .sort(
                "created_at",
                1
            )
            .limit(
                MAX_HISTORY_LIMIT
            )
        )

        return jsonify([
            build_message_response(
                msg
            )
            for msg in messages
        ]), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 13. REACTIONS
# ============================================================

@app.route(
    '/api/community/react',
    methods=['POST', 'OPTIONS']
)
def add_msg_reaction():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            'msg_id'
        )

        username = data.get(
            'username'
        )

        emoji = data.get(
            'emoji'
        )

        object_id = safe_object_id(
            msg_id
        )

        if not object_id:
            return jsonify({
                "status": "error",
                "message": "Invalid message ID"
            }), 400

        if not username or not emoji:

            return jsonify({
                "status": "error",
                "message": "Username and emoji are required"
            }), 400

        message = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        if not message:

            return jsonify({
                "status": "error",
                "message": "Message not found"
            }), 404

        current_reactions = message.get(
            'reactions',
            {}
        )

        if current_reactions.get(
            username
        ) == emoji:

            # Clicking the same reaction again removes it.
            mongo.db.community_messages.update_one(
                {
                    "_id": object_id
                },
                {
                    "$unset": {
                        f"reactions.{username}": ""
                    }
                }
            )

            action = "removed"

        else:

            # One active reaction per user,
            # but unlimited different emoji across users.
            mongo.db.community_messages.update_one(
                {
                    "_id": object_id
                },
                {
                    "$set": {
                        f"reactions.{username}": emoji
                    }
                }
            )

            action = "added"

        updated = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        return jsonify({
            "status": "success",
            "action": action,
            "data": build_message_response(
                updated
            )
        }), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 14. REPLY TO MESSAGE
# ============================================================

@app.route(
    '/api/community/reply',
    methods=['POST', 'OPTIONS']
)
def reply_to_message():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        data['reply_to'] = {
            "msg_id": data.get(
                'reply_to_id'
            ),
            "username": data.get(
                'reply_to_username',
                ''
            ),
            "message": data.get(
                'reply_to_message',
                ''
            ),
            "timestamp": data.get(
                'reply_to_timestamp',
                ''
            )
        }

        # Reuse the main send implementation.
        room = data.get(
            'room',
            GLOBAL_ROOM
        )

        username = data.get(
            'username'
        )

        if not username:

            return jsonify({
                "status": "error",
                "message": "Username is required"
            }), 400

        user_info = get_user_by_username(
            username
        )

        now = utc_now()

        new_msg = {
            "room": room,
            "username": username,
            "profile_pic": (
                user_info.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                )
                if user_info
                else DEFAULT_PROFILE_PIC
            ),
            "message": data.get(
                'message',
                ''
            ),
            "file_url": data.get(
                'file_url',
                ''
            ),
            "file_type": data.get(
                'file_type',
                ''
            ),
            "file_name": data.get(
                'file_name',
                ''
            ),
            "file_size": data.get(
                'file_size',
                0
            ),
            "message_type": data.get(
                'message_type',
                'text'
            ),
            "voice_duration": data.get(
                'voice_duration',
                0
            ),
            "reply_to": data.get(
                'reply_to'
            ),
            "reactions": {},
            "read_by": [
                username
            ],
            "edited": False,
            "deleted": False,
            "timestamp": now.strftime(
                '%H:%M'
            ),
            "created_at": now
        }

        result = (
            mongo.db.community_messages
            .insert_one(
                new_msg
            )
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 15. EDIT MESSAGE
# ============================================================

@app.route(
    '/api/community/edit',
    methods=['PUT', 'POST', 'OPTIONS']
)
def edit_message():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            'msg_id'
        )

        username = data.get(
            'username'
        )

        new_message = data.get(
            'message'
        )

        object_id = safe_object_id(
            msg_id
        )

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid message ID"
            }), 400

        if not username:

            return jsonify({
                "status": "error",
                "message": "Username is required"
            }), 400

        message = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        if not message:

            return jsonify({
                "status": "error",
                "message": "Message not found"
            }), 404

        if message.get(
            'username'
        ) != username:

            return jsonify({
                "status": "error",
                "message": "You can only edit your own messages"
            }), 403

        mongo.db.community_messages.update_one(
            {
                "_id": object_id
            },
            {
                "$set": {
                    "message": (
                        new_message
                        if new_message is not None
                        else ''
                    ),
                    "edited": True,
                    "edited_at": utc_now()
                }
            }
        )

        updated = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        return jsonify({
            "status": "success",
            "data": build_message_response(
                updated
            )
        }), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 16. DELETE MESSAGE
# ============================================================

@app.route(
    '/api/community/delete',
    methods=['DELETE', 'POST', 'OPTIONS']
)
def delete_message():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            'msg_id'
        )

        username = data.get(
            'username'
        )

        object_id = safe_object_id(
            msg_id
        )

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid message ID"
            }), 400

        message = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        if not message:

            return jsonify({
                "status": "error",
                "message": "Message not found"
            }), 404

        if message.get(
            'username'
        ) != username:

            return jsonify({
                "status": "error",
                "message": "You can only delete your own messages"
            }), 403

        # Soft delete:
        # We keep the message in MongoDB so conversation history
        # remains consistent.
        mongo.db.community_messages.update_one(
            {
                "_id": object_id
            },
            {
                "$set": {
                    "deleted": True,
                    "deleted_at": utc_now(),
                    "message": "This message was deleted.",
                    "file_url": "",
                    "file_type": "",
                    "file_name": ""
                }
            }
        )

        updated = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        return jsonify({
            "status": "success",
            "data": build_message_response(
                updated
            )
        }), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 17. MARK MESSAGE / ROOM AS READ
# ============================================================

@app.route(
    '/api/community/read',
    methods=['POST', 'OPTIONS']
)
def mark_message_read():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            'msg_id'
        )

        username = data.get(
            'username'
        )

        room = data.get(
            'room'
        )

        if not username:

            return jsonify({
                "status": "error",
                "message": "Username is required"
            }), 400

        if msg_id:

            object_id = safe_object_id(
                msg_id
            )

            if object_id:

                mongo.db.community_messages.update_one(
                    {
                        "_id": object_id
                    },
                    {
                        "$addToSet": {
                            "read_by": username
                        }
                    }
                )

        if room:

            # Mark all messages currently in the room as read
            # by this user.
            mongo.db.community_messages.update_many(
                {
                    "room": room,
                    "username": {
                        "$ne": username
                    }
                },
                {
                    "$addToSet": {
                        "read_by": username
                    }
                }
            )

        return jsonify({
            "status": "success",
            "message": "Messages marked as read"
        }), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 18. UNREAD COUNTS
# ============================================================

@app.route(
    '/api/community/unread',
    methods=['GET']
)
def get_unread_counts():

    try:

        username = request.args.get(
            'username'
        )

        if not username:

            return jsonify({
                "status": "error",
                "message": "Username is required"
            }), 400

        pipeline = [

            {
                "$match": {
                    "username": {
                        "$ne": username
                    }
                }
            },

            {
                "$match": {
                    "$or": [
                        {
                            "read_by": {
                                "$exists": False
                            }
                        },
                        {
                            "read_by": {
                                "$nin": [
                                    username
                                ]
                            }
                        }
                    ]
                }
            },

            {
                "$group": {
                    "_id": "$room",
                    "count": {
                        "$sum": 1
                    }
                }
            }

        ]

        result = mongo.db.community_messages.aggregate(
            pipeline
        )

        counts = {}

        for row in result:

            counts[row['_id']] = (
                row['count']
            )

        return jsonify({
            "status": "success",
            "counts": counts,
            "total": sum(
                counts.values()
            )
        }), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 19. TYPING INDICATOR
# ============================================================

@app.route(
    '/api/community/typing',
    methods=['POST', 'OPTIONS']
)
def update_typing():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room = data.get(
            'room',
            GLOBAL_ROOM
        )

        username = data.get(
            'username'
        )

        is_typing = bool(
            data.get(
                'is_typing',
                False
            )
        )

        if not username:

            return jsonify({
                "status": "error",
                "message": "Username is required"
            }), 400

        now = utc_now()

        if is_typing:

            mongo.db.community_typing.update_one(
                {
                    "room": room,
                    "username": username
                },
                {
                    "$set": {
                        "room": room,
                        "username": username,
                        "is_typing": True,
                        "updated_at": now
                    }
                },
                upsert=True
            )

        else:

            mongo.db.community_typing.delete_one(
                {
                    "room": room,
                    "username": username
                }
            )

        return jsonify({
            "status": "success"
        }), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


@app.route(
    '/api/community/typing',
    methods=['GET']
)
def get_typing_users():

    try:

        room = request.args.get(
            'room',
            GLOBAL_ROOM
        )

        username = request.args.get(
            'username'
        )

        cutoff = utc_now() - timedelta(
            seconds=8
        )

        query = {
            "room": room,
            "is_typing": True,
            "updated_at": {
                "$gte": cutoff
            }
        }

        if username:

            query["username"] = {
                "$ne": username
            }

        users = mongo.db.community_typing.find(
            query,
            {
                "_id": 0,
                "username": 1,
                "updated_at": 1
            }
        )

        return jsonify([
            {
                "username": user.get(
                    "username"
                ),
                "updated_at": serialize_datetime(
                    user.get(
                        "updated_at"
                    )
                )
            }
            for user in users
        ]), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 20. ONLINE / LAST SEEN
# ============================================================

@app.route(
    '/api/community/presence',
    methods=['POST', 'OPTIONS']
)
def update_presence():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        username = data.get(
            'username'
        )

        online = bool(
            data.get(
                'online',
                True
            )
        )

        if not username:

            return jsonify({
                "status": "error",
                "message": "Username is required"
            }), 400

        now = utc_now()

        mongo.db.users.update_one(
            {
                "username": username
            },
            {
                "$set": {
                    "online": online,
                    "last_seen": now
                }
            }
        )

        mongo.db.community_presence.update_one(
            {
                "username": username
            },
            {
                "$set": {
                    "username": username,
                    "online": online,
                    "last_seen": now
                }
            },
            upsert=True
        )

        return jsonify({
            "status": "success",
            "online": online,
            "last_seen": iso_utc(now)
        }), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


@app.route(
    '/api/community/presence',
    methods=['GET']
)
def get_presence():

    try:

        username = request.args.get(
            'username'
        )

        query = {}

        if username:

            query["username"] = {
                "$ne": username
            }

        users = mongo.db.users.find(
            query,
            {
                "_id": 0,
                "username": 1,
                "profile_pic": 1,
                "online": 1,
                "last_seen": 1
            }
        )

        now = utc_now()

        result = []

        for user in users:

            last_seen = user.get(
                'last_seen'
            )

            # Consider a user inactive if their last
            # heartbeat is older than 30 seconds.
            calculated_online = bool(
                user.get(
                    'online',
                    False
                )
                and isinstance(
                    last_seen,
                    datetime
                )
                and (
                    now - last_seen
                ).total_seconds() <= 30
            )

            result.append({
                "username": user.get(
                    "username"
                ),
                "profile_pic": user.get(
                    "profile_pic",
                    DEFAULT_PROFILE_PIC
                ),
                "online": calculated_online,
                "last_seen": serialize_datetime(
                    last_seen
                )
            })

        return jsonify(
            result
        ), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 21. SEARCH MESSAGES
# ============================================================

@app.route(
    '/api/community/search',
    methods=['GET']
)
def search_messages():

    try:

        room = request.args.get(
            'room',
            GLOBAL_ROOM
        )

        query_text = request.args.get(
            'q',
            ''
        ).strip()

        username = request.args.get(
            'username'
        )

        limit = normalize_limit(
            request.args.get(
                'limit',
                50
            ),
            default=50,
            maximum=MAX_SEARCH_LIMIT
        )

        if not query_text:

            return jsonify([]), 200

        query = {
            "room": room,
            "message": {
                "$regex": query_text,
                "$options": "i"
            },
            "deleted": {
                "$ne": True
            }
        }

        if room == GLOBAL_ROOM and username:

            joined_at = (
                get_community_joined_at(
                    username
                )
            )

            if joined_at:

                query["created_at"] = {
                    "$gte": joined_at
                }

        messages = (
            mongo.db.community_messages
            .find(query)
            .sort(
                "created_at",
                -1
            )
            .limit(
                limit
            )
        )

        return jsonify([
            build_message_response(
                msg
            )
            for msg in messages
        ]), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 22. POLLS
# ============================================================

@app.route(
    '/api/community/poll/create',
    methods=['POST', 'OPTIONS']
)
def create_poll():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room = data.get(
            'room',
            GLOBAL_ROOM
        )

        username = data.get(
            'username'
        )

        question = (
            data.get(
                'question',
                ''
            ).strip()
        )

        options = data.get(
            'options',
            []
        )

        multiple = bool(
            data.get(
                'multiple',
                False
            )
        )

        if not username or not question:

            return jsonify({
                "status": "error",
                "message": "Username and question are required"
            }), 400

        if not isinstance(
            options,
            list
        ) or len(options) < 2:

            return jsonify({
                "status": "error",
                "message": "At least two poll options are required"
            }), 400

        normalized_options = []

        for index, option in enumerate(
            options
        ):

            if isinstance(
                option,
                dict
            ):

                option_text = str(
                    option.get(
                        "text",
                        ""
                    )
                ).strip()

            else:

                option_text = str(
                    option
                ).strip()

            if not option_text:
                continue

            normalized_options.append({
                "id": f"option_{index + 1}",
                "text": option_text,
                "votes": 0
            })

        if len(
            normalized_options
        ) < 2:

            return jsonify({
                "status": "error",
                "message": "At least two valid options are required"
            }), 400

        now = utc_now()

        user_info = get_user_by_username(
            username
        )

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": (
                user_info.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                )
                if user_info
                else DEFAULT_PROFILE_PIC
            ),

            "message": question,

            "message_type": "poll",

            "poll": {
                "question": question,
                "options": normalized_options,
                "multiple": multiple,
                "total_votes": 0
            },

            "reactions": {},

            "read_by": [
                username
            ],

            "timestamp": now.strftime(
                '%H:%M'
            ),

            "created_at": now
        }

        result = mongo.db.community_messages.insert_one(
            new_msg
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


@app.route(
    '/api/community/poll/vote',
    methods=['POST', 'OPTIONS']
)
def vote_poll():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            'msg_id'
        )

        username = data.get(
            'username'
        )

        option_ids = data.get(
            'option_ids'
        )

        if not isinstance(
            option_ids,
            list
        ):

            option_ids = [
                data.get(
                    'option_id'
                )
            ]

        option_ids = [
            str(option_id)
            for option_id in option_ids
            if option_id
        ]

        object_id = safe_object_id(
            msg_id
        )

        if not object_id or not username:

            return jsonify({
                "status": "error",
                "message": "Invalid poll data"
            }), 400

        message = mongo.db.community_messages.find_one(
            {
                "_id": object_id,
                "message_type": "poll"
            }
        )

        if not message:

            return jsonify({
                "status": "error",
                "message": "Poll not found"
            }), 404

        poll = message.get(
            'poll',
            {}
        )

        multiple = bool(
            poll.get(
                'multiple',
                False
            )
        )

        if not multiple and len(
            option_ids
        ) > 1:

            option_ids = option_ids[:1]

        valid_ids = {
            str(
                option.get(
                    "id"
                )
            )
            for option in poll.get(
                "options",
                []
            )
        }

        option_ids = [
            option_id
            for option_id in option_ids
            if option_id in valid_ids
        ]

        if not option_ids:

            return jsonify({
                "status": "error",
                "message": "No valid poll option selected"
            }), 400

        poll_votes = message.get(
            'poll_votes',
            {}
        )

        # Remove previous vote from the user's old options.
        previous = poll_votes.get(
            username,
            []
        )

        if not isinstance(
            previous,
            list
        ):
            previous = [
                previous
            ]

        for old_option in previous:

            mongo.db.community_messages.update_one(
                {
                    "_id": object_id,
                    "poll.options.id": old_option
                },
                {
                    "$inc": {
                        "poll.options.$.votes": -1,
                        "poll.total_votes": -1
                    }
                }
            )

        # Save the new vote.
        mongo.db.community_messages.update_one(
            {
                "_id": object_id
            },
            {
                "$set": {
                    f"poll_votes.{username}": option_ids
                }
            }
        )

        for option_id in option_ids:

            mongo.db.community_messages.update_one(
                {
                    "_id": object_id,
                    "poll.options.id": option_id
                },
                {
                    "$inc": {
                        "poll.options.$.votes": 1,
                        "poll.total_votes": 1
                    }
                }
            )

        updated = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        return jsonify({
            "status": "success",
            "data": build_message_response(
                updated
            )
        }), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 23. COMMUNITY USERS
# ============================================================

@app.route(
    '/api/community/users',
    methods=['GET']
)
def get_community_users():

    try:

        users = mongo.db.users.find(
            {},
            {
                "username": 1,
                "profile_pic": 1,
                "online": 1,
                "last_seen": 1,
                "_id": 0
            }
        )

        now = utc_now()

        result = []

        for user in users:

            last_seen = user.get(
                'last_seen'
            )

            is_online = bool(
                user.get(
                    'online',
                    False
                )
                and isinstance(
                    last_seen,
                    datetime
                )
                and (
                    now - last_seen
                ).total_seconds() <= 30
            )

            result.append({
                "username": user.get(
                    "username"
                ),

                "profile_pic": user.get(
                    "profile_pic",
                    DEFAULT_PROFILE_PIC
                ),

                "online": is_online,

                "last_seen": serialize_datetime(
                    last_seen
                )
            })

        return jsonify(
            result
        ), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 24. CUSTOM ROOMS
# ============================================================

@app.route(
    '/api/community/create-room',
    methods=['POST', 'OPTIONS']
)
def create_custom_room():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room_name = data.get(
            'room_name'
        )

        creator = data.get(
            'creator'
        )

        if not room_name or not creator:

            return jsonify({
                "status": "error",
                "message": "Missing room info"
            }), 400

        room_id = (
            f"room_{int(
                utc_now().timestamp()
            )}"
        )

        now = utc_now()

        mongo.db.custom_rooms.insert_one({

            "room_id": room_id,

            "room_name": room_name,

            "creator": creator,

            "members": [
                creator
            ],

            "created_at": now,

            # Keep old field for compatibility.
            "created_at_text": now.strftime(
                '%Y-%m-%d %H:%M'
            )
        })

        return jsonify({
            "status": "success",
            "room_id": room_id,
            "room_name": room_name
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 25. JOIN CUSTOM ROOM
# ============================================================

@app.route(
    '/api/community/join-room',
    methods=['POST', 'OPTIONS']
)
def join_custom_room():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room_id = data.get(
            'room_id'
        )

        username = data.get(
            'username'
        )

        if not room_id or not username:

            return jsonify({
                "status": "error",
                "message": "Room and username are required"
            }), 400

        result = mongo.db.custom_rooms.update_one(
            {
                "room_id": room_id
            },
            {
                "$addToSet": {
                    "members": username
                }
            }
        )

        if result.matched_count == 0:

            return jsonify({
                "status": "error",
                "message": "Room not found"
            }), 404

        return jsonify({
            "status": "success",
            "message": "Joined room successfully"
        }), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 26. LIST CUSTOM ROOMS
# ============================================================

@app.route(
    '/api/community/rooms',
    methods=['GET']
)
def get_custom_rooms():

    try:

        username = request.args.get(
            'username'
        )

        query = {}

        if username:

            query = {
                "$or": [
                    {
                        "members": username
                    },
                    {
                        "creator": username
                    }
                ]
            }

        rooms = mongo.db.custom_rooms.find(
            query,
            {
                "_id": 0
            }
        ).sort(
            "created_at",
            -1
        )

        result = []

        for room in rooms:

            result.append({
                "room_id": room.get(
                    "room_id"
                ),
                "room_name": room.get(
                    "room_name"
                ),
                "creator": room.get(
                    "creator"
                ),
                "members": room.get(
                    "members",
                    []
                ),
                "created_at": serialize_datetime(
                    room.get(
                        "created_at"
                    )
                )
            })

        return jsonify(
            result
        ), 200

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 27. COMMUNITY MEDIA UPLOAD - GRIDFS
# ============================================================

@app.route(
    '/api/community/upload',
    methods=['POST', 'OPTIONS']
)
def upload_community_file():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        if fs is None:

            return jsonify({
                "status": "error",
                "message": "GridFS is not available"
            }), 500

        file = request.files.get(
            'file'
        )

        username = request.form.get(
            'username',
            ''
        )

        file_type = request.form.get(
            'file_type',
            ''
        )

        if not file:

            return jsonify({
                "status": "error",
                "message": "No file uploaded"
            }), 400

        filename = (
            file.filename
            or 'community_file'
        )

        content_type = (
            file.content_type
            or 'application/octet-stream'
        )

        file_id = fs.put(
            file,
            filename=filename,
            content_type=content_type,
            metadata={
                "username": username,
                "file_type": file_type,
                "uploaded_at": utc_now()
            }
        )

        return jsonify({
            "status": "success",
            "file_id": str(
                file_id
            ),
            "file_url": (
                f"/api/community/media/"
                f"{file_id}"
            ),
            "file_name": filename,
            "file_type": content_type
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 28. SERVE GRIDFS MEDIA
# ============================================================

@app.route(
    '/api/community/media/<file_id>',
    methods=['GET']
)
def get_community_media(
    file_id
):

    try:

        if fs is None:

            return jsonify({
                "status": "error",
                "message": "GridFS is not available"
            }), 500

        object_id = safe_object_id(
            file_id
        )

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid file ID"
            }), 400

        grid_file = fs.get(
            object_id
        )

        return Response(
            grid_file.read(),
            mimetype=(
                grid_file.content_type
                or 'application/octet-stream'
            ),
            headers={
                "Content-Disposition": (
                    f'inline; filename="'
                    f'{grid_file.filename}"'
                ),
                "Cache-Control": (
                    "public, max-age=31536000"
                )
            }
        )

    except Exception:

        return jsonify({
            "status": "error",
            "message": "Media not found"
        }), 404


# ============================================================
# 29. SYSTEM MESSAGE
# ============================================================

@app.route(
    '/api/community/system-message',
    methods=['POST', 'OPTIONS']
)
def create_system_message():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room = data.get(
            'room',
            GLOBAL_ROOM
        )

        username = data.get(
            'username',
            'System'
        )

        message = data.get(
            'message',
            ''
        )

        event = data.get(
            'event'
        )

        if not message:

            return jsonify({
                "status": "error",
                "message": "System message is required"
            }), 400

        now = utc_now()

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": DEFAULT_PROFILE_PIC,

            "message": message,

            "message_type": "system",

            "system_event": event,

            "reactions": {},

            "read_by": [],

            "timestamp": now.strftime(
                '%H:%M'
            ),

            "created_at": now
        }

        result = mongo.db.community_messages.insert_one(
            new_msg
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 30. SHARE LOCATION
# ============================================================

@app.route(
    '/api/community/share-location',
    methods=['POST', 'OPTIONS']
)
def share_location():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        username = data.get(
            'username'
        )

        room = data.get(
            'room',
            GLOBAL_ROOM
        )

        location = data.get(
            'location'
        )

        if not username or not location:

            return jsonify({
                "status": "error",
                "message": "Username, room and location are required"
            }), 400

        user_info = get_user_by_username(
            username
        )

        now = utc_now()

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": (
                user_info.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                )
                if user_info
                else DEFAULT_PROFILE_PIC
            ),

            "message": data.get(
                'message',
                '📍 Shared a location'
            ),

            "message_type": "location",

            "location": location,

            "reactions": {},

            "read_by": [
                username
            ],

            "timestamp": now.strftime(
                '%H:%M'
            ),

            "created_at": now
        }

        result = mongo.db.community_messages.insert_one(
            new_msg
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 31. SHARE DESTINATION
# ============================================================

@app.route(
    '/api/community/share-destination',
    methods=['POST', 'OPTIONS']
)
def share_destination():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        username = data.get(
            'username'
        )

        room = data.get(
            'room',
            GLOBAL_ROOM
        )

        destination = data.get(
            'destination'
        )

        if not username or not destination:

            return jsonify({
                "status": "error",
                "message": "Username, room and destination are required"
            }), 400

        user_info = get_user_by_username(
            username
        )

        now = utc_now()

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": (
                user_info.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                )
                if user_info
                else DEFAULT_PROFILE_PIC
            ),

            "message": data.get(
                'message',
                '🗺️ Shared a destination'
            ),

            "message_type": "destination",

            "destination": destination,

            "reactions": {},

            "read_by": [
                username
            ],

            "timestamp": now.strftime(
                '%H:%M'
            ),

            "created_at": now
        }

        result = mongo.db.community_messages.insert_one(
            new_msg
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 32. SHARE TRIP PLAN
# ============================================================

@app.route(
    '/api/community/share-trip-plan',
    methods=['POST', 'OPTIONS']
)
def share_trip_plan():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        username = data.get(
            'username'
        )

        room = data.get(
            'room',
            GLOBAL_ROOM
        )

        trip_plan = data.get(
            'trip_plan'
        )

        if not username or not trip_plan:

            return jsonify({
                "status": "error",
                "message": "Username, room and trip plan are required"
            }), 400

        user_info = get_user_by_username(
            username
        )

        now = utc_now()

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": (
                user_info.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                )
                if user_info
                else DEFAULT_PROFILE_PIC
            ),

            "message": data.get(
                'message',
                '✈️ Shared a travel plan'
            ),

            "message_type": "trip_plan",

            "trip_plan": trip_plan,

            "reactions": {},

            "read_by": [
                username
            ],

            "timestamp": now.strftime(
                '%H:%M'
            ),

            "created_at": now
        }

        result = mongo.db.community_messages.insert_one(
            new_msg
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 33. AI CHAT
# ============================================================

@app.route(
    '/chat',
    methods=['POST', 'OPTIONS']
)
def chat():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        )

        user_msg = data.get(
            "message"
        )

        user_id = data.get(
            "user_id"
        )

        headers = {
            "Authorization": (
                f"Bearer {GROQ_API_KEY}"
            ),
            "Content-Type": (
                "application/json"
            )
        }

        payload = {

            "model": (
                "llama-3.3-70b-versatile"
            ),

            "messages": [

                {
                    "role": "system",
                    "content": (
                        "You are a professional "
                        "travel planner. "
                        "Output a valid JSON "
                        "object strictly."
                    )
                },

                {
                    "role": "user",
                    "content": user_msg
                }

            ],

            "response_format": {
                "type": "json_object"
            },

            "temperature": 0.3
        }

        response = requests.post(
            GROQ_API_URL,
            json=payload,
            headers=headers,
            timeout=20
        )

        ai_reply = (
            response
            .json()
            ['choices']
            [0]
            ['message']
            ['content']
        )

        if user_id:

            mongo.db.chat_history.insert_one({

                "user_id": user_id,

                "query": user_msg,

                "response": ai_reply,

                "timestamp": (
                    utc_now()
                    .strftime(
                        '%Y-%m-%d %H:%M'
                    )
                )

            })

        return jsonify({
            "reply": ai_reply
        })

    except Exception:

        return jsonify({
            "status": "error",
            "message": "AI failed"
        }), 500


# ============================================================
# 34. FEEDBACK
# ============================================================

@app.route(
    '/api/feedback',
    methods=['POST', 'OPTIONS']
)
def save_feedback():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            force=True,
            silent=True
        )

        mongo.db.feedbacks.insert_one({

            "name": data.get(
                'name',
                'User'
            ),

            "message": data.get(
                'message',
                ''
            ),

            "rating": data.get(
                'rating',
                5
            ),

            "timestamp": (
                utc_now()
                .strftime(
                    '%Y-%m-%d %H:%M'
                )
            )

        })

        return jsonify({
            "status": "success",
            "message": "Feedback submitted successfully!"
        }), 201

    except Exception:

        return jsonify({
            "status": "success",
            "message": "Feedback received!"
        }), 201


# ============================================================
# 35. START APP
# ============================================================

if __name__ == '__main__':

    app.run(
        host='0.0.0.0',
        port=5000,
        debug=False
    )
