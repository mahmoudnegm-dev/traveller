import os
import time
import requests

from datetime import datetime

from dotenv import load_dotenv

from flask import Flask, jsonify, request, make_response
from flask_bcrypt import Bcrypt
from flask_cors import CORS
from flask_pymongo import PyMongo

from bson.objectid import ObjectId


# ============================================================
# 1. ENVIRONMENT & FLASK CONFIGURATION
# ============================================================

load_dotenv()

app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY",
    "secure_prod_key_2026"
)

app.config["MONGO_URI"] = os.environ.get("MONGO_URI")
app.config["JSON_SORT_KEYS"] = False


# ============================================================
# 2. CORS
# ============================================================

CORS(
    app,
    resources={
        r"/*": {
            "origins": "*"
        }
    },
    supports_credentials=True
)


@app.after_request
def after_request(response):
    response.headers.add(
        "Access-Control-Allow-Origin",
        "*"
    )

    response.headers.add(
        "Access-Control-Allow-Headers",
        "Content-Type,Authorization,X-Requested-With"
    )

    response.headers.add(
        "Access-Control-Allow-Methods",
        "GET,PUT,POST,DELETE,OPTIONS"
    )

    response.headers.add(
        "Access-Control-Max-Age",
        "86400"
    )

    return response


# ============================================================
# 3. DATABASE & SECURITY
# ============================================================

mongo = PyMongo(app)
bcrypt = Bcrypt(app)


# ============================================================
# 4. GROQ AI CONFIGURATION
# ============================================================

GROQ_API_URL = (
    "https://api.groq.com/openai/v1/chat/completions"
)

# ------------------------------------------------------------
# Chatbot API Key
# ------------------------------------------------------------

GROQ_CHAT_API_KEY = os.environ.get(
    "GROQ_CHAT_API_KEY"
)

# ------------------------------------------------------------
# Smart Traveller Planner API Key
# ------------------------------------------------------------

GROQ_PLANNER_API_KEY = os.environ.get(
    "GROQ_PLANNER_API_KEY"
)

# ------------------------------------------------------------
# Models
# ------------------------------------------------------------

GROQ_CHAT_MODEL = (
    "openai/gpt-oss-120b"
)

GROQ_PLANNER_MODEL = (
    "openai/gpt-oss-120b"
)


# ============================================================
# 5. SMART TRAVELLER PLANNER CONFIGURATION
# ============================================================

PLANNER_TIMEOUT_SECONDS = 60

PLANNER_MAX_RETRIES = 3

PLANNER_RETRY_BASE_DELAY = 1.2

PLANNER_MAX_OUTPUT_TOKENS = 3500


# ============================================================
# 6. SMART TRAVELLER SYSTEM PROMPT
# ============================================================

TRAVEL_PLANNER_SYSTEM_PROMPT = """
You are the AI engine of Smart Traveller AI.

You are a professional Egyptian Travel Architect.

Your job is to create high-quality, realistic travel itineraries.

Priority:

1. Follow the requested structure exactly.
2. Produce valid JSON according to the provided JSON schema.
3. Keep Arabic and English information consistent.
4. Give useful and practical travel information.
5. Keep costs reasonable.
6. Avoid obvious hallucinations.
7. Never output anything outside the JSON object.
8. Preserve the requested number of days.
9. Provide exactly the required activity categories for every day.
10. Never fabricate a website URL when you are uncertain.
11. Use real destinations, hotels and restaurants whenever possible.
12. Historical descriptions should be informative and useful.
13. Transportation information should be practical.
14. Costs must be reasonable estimates.
15. Do not claim estimated prices are guaranteed current.
16. Do not invent exact prices when uncertain.
17. Keep the itinerary realistic for an actual traveler.

Every day should contain:

- One major historical or sightseeing landmark.
- One authentic local restaurant for lunch or dinner.
- One entertainment or cultural activity.

Entertainment examples include:

- Cafes
- Nile cruises
- Local shows
- Cultural activities
- Family-friendly entertainment

Hotel requirement:

- Recommend one real, high-rated hotel for the stay.

Link policy:

- Provide an official website link if reasonably known.
- If no official link is available, provide a reliable information link.
- Never invent fake domains.
- Links must be complete URLs.
- If you are not confident that a direct official URL is correct,
  use a reliable information source instead.

Languages:

English:
Natural and professional English.

Arabic:
Natural Modern Standard Arabic that is easy for tourists to understand.

The Arabic and English versions must describe the same place and information.
"""


# ============================================================
# 7. STRICT TRAVEL PLAN JSON SCHEMA
# ============================================================

TRAVEL_PLAN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,

    "properties": {
        "city_name_en": {
            "type": "string"
        },

        "city_name_ar": {
            "type": "string"
        },

        "hotel": {
            "type": "object",
            "additionalProperties": False,

            "properties": {
                "name_en": {
                    "type": "string"
                },

                "name_ar": {
                    "type": "string"
                },

                "story_en": {
                    "type": "string"
                },

                "story_ar": {
                    "type": "string"
                },

                "link": {
                    "type": "string"
                },

                "cost_per_night": {
                    "type": "number"
                }
            },

            "required": [
                "name_en",
                "name_ar",
                "story_en",
                "story_ar",
                "link",
                "cost_per_night"
            ]
        },

        "days": {
            "type": "array",

            "items": {
                "type": "object",
                "additionalProperties": False,

                "properties": {
                    "day_number": {
                        "type": "number"
                    },

                    "activities": {
                        "type": "array",

                        "items": {
                            "type": "object",
                            "additionalProperties": False,

                            "properties": {
                                "type": {
                                    "type": "string"
                                },

                                "title_en": {
                                    "type": "string"
                                },

                                "title_ar": {
                                    "type": "string"
                                },

                                "story_en": {
                                    "type": "string"
                                },

                                "story_ar": {
                                    "type": "string"
                                },

                                "transport_en": {
                                    "type": "string"
                                },

                                "transport_ar": {
                                    "type": "string"
                                },

                                "cost": {
                                    "type": "number"
                                },

                                "link": {
                                    "type": "string"
                                },

                                "time": {
                                    "type": "string"
                                }
                            },

                            "required": [
                                "type",
                                "title_en",
                                "title_ar",
                                "story_en",
                                "story_ar",
                                "transport_en",
                                "transport_ar",
                                "cost",
                                "link",
                                "time"
                            ]
                        }
                    }
                },

                "required": [
                    "day_number",
                    "activities"
                ]
            }
        }
    },

    "required": [
        "city_name_en",
        "city_name_ar",
        "hotel",
        "days"
    ]
}


# ============================================================
# 8. PLANNER PROMPT BUILDER
# ============================================================

def build_planner_prompt(
    city,
    days,
    budget,
    custom_request=""
):
    city = str(
        city or "Cairo"
    ).strip()

    try:
        safe_days = max(
            1,
            min(
                30,
                int(days)
            )
        )
    except Exception:
        safe_days = 3

    try:
        safe_budget = max(
            0,
            float(budget)
        )
    except Exception:
        safe_budget = 1000

    custom_section = ""

    if custom_request:
        custom_section = f"""
USER CUSTOM REQUEST:

{custom_request}

Apply this request while preserving the original itinerary structure.
"""

    prompt = f"""
COMMAND:
Professional Planner for {city}.

Duration:
{safe_days} Days.

Budget:
${safe_budget} USD.

STRICT REQUIREMENTS FOR EACH DAY:

1. One MAJOR Historical/Sightseeing landmark.

2. One authentic LOCAL RESTAURANT for lunch or dinner.

3. One ENTERTAINMENT activity.

Examples:
- Cafes
- Nile cruises
- Local shows
- Cultural activities
- Family-friendly entertainment

4. Suggest one high-rated HOTEL for the stay.

LINK POLICY:
- Provide the official website link if reasonably known.
- If NO official link is available, provide a reliable information link.
- Do NOT invent fake domains.
- Links must be complete URLs.
- If you are not confident that a direct official URL is correct,
  use a reliable information source instead.

CONTENT QUALITY:
- The destination must be a real place.
- Restaurant must be a real local restaurant.
- Hotel must be a real hotel.
- Avoid obviously fabricated information.
- Historical descriptions should be informative.
- Arabic and English information must describe the same place.
- Transportation information must be practical.
- Costs must be reasonable estimates.
- Do not claim that an estimated price is guaranteed current.
- Do not invent exact prices when uncertain.
- Keep the itinerary realistic and useful for a real traveler.

BUDGET:
Try to keep the complete itinerary reasonably aligned with the user's budget.

Budget:
${safe_budget} USD.

{custom_section}

VERY IMPORTANT:
Return ONLY the JSON object.
No Markdown.
No explanation.
No text before JSON.
No text after JSON.
"""

    return prompt


# ============================================================
# 9. PLANNER RETRY HELPERS
# ============================================================

def is_retryable_status(status_code):
    return status_code in [
        408,
        429,
        500,
        502,
        503,
        504
    ]


def get_retry_delay(response, attempt):
    delay = (
        PLANNER_RETRY_BASE_DELAY *
        (2 ** attempt)
    )

    retry_after = response.headers.get(
        "retry-after"
    )

    if retry_after:
        try:
            retry_seconds = float(
                retry_after
            )

            if retry_seconds >= 0:
                delay = max(
                    delay,
                    retry_seconds
                )

        except (TypeError, ValueError):
            pass

    return delay


# ============================================================
# 10. ROOT / HEALTH CHECK
# ============================================================

@app.route("/")
def status():
    return jsonify({
        "status": "running",
        "environment": "production",
        "features": "whatsapp_suite_enabled"
    }), 200


# ============================================================
# 11. REGISTER
# ============================================================

@app.route(
    "/register",
    methods=["POST", "OPTIONS"]
)
def register():

    if request.method == "OPTIONS":
        return make_response("", 204)

    try:
        data = request.get_json(
            silent=True
        )

        if (
            not data
            or not data.get("email")
            or not data.get("username")
            or not data.get("password")
        ):
            return jsonify({
                "status": "error",
                "message": "Missing required data"
            }), 400

        if mongo.db.users.find_one({
            "$or": [
                {
                    "email": data["email"]
                },
                {
                    "username": data["username"]
                }
            ]
        }):
            return jsonify({
                "status": "error",
                "message": "User already exists!"
            }), 409

        hashed_pw = (
            bcrypt
            .generate_password_hash(
                data["password"]
            )
            .decode("utf-8")
        )

        community_joined_at = datetime.utcnow()

        mongo.db.users.insert_one({
            "username": data.get(
                "username"
            ),

            "email": data.get(
                "email"
            ),

            "password": hashed_pw,

            "profile_pic":
                "static/uploads/default.jpg",

            "community_joined_at":
                community_joined_at
        })

        return jsonify({
            "status": "success",
            "message":
                "Account created successfully!"
        }), 201

    except Exception:
        return jsonify({
            "status": "error",
            "message":
                "Registration service error"
        }), 500


# ============================================================
# 12. LOGIN
# ============================================================

@app.route(
    "/login",
    methods=["POST", "OPTIONS"]
)
def login():

    if request.method == "OPTIONS":
        return make_response("", 204)

    try:
        data = request.get_json(
            silent=True
        ) or {}

        user = mongo.db.users.find_one({
            "$or": [
                {
                    "email":
                        data.get("email")
                },
                {
                    "username":
                        data.get("username")
                }
            ]
        })

        if (
            user
            and data.get("password")
            and bcrypt.check_password_hash(
                user["password"],
                data["password"]
            )
        ):

            if not user.get(
                "community_joined_at"
            ):
                joined_at = datetime.utcnow()

                mongo.db.users.update_one(
                    {
                        "_id":
                            user["_id"]
                    },
                    {
                        "$set": {
                            "community_joined_at":
                                joined_at
                        }
                    }
                )

                user[
                    "community_joined_at"
                ] = joined_at

            return jsonify({
                "status": "success",

                "username":
                    user["username"],

                "user_id":
                    str(user["_id"]),

                "profile_pic":
                    user.get(
                        "profile_pic",
                        "static/uploads/default.jpg"
                    ),

                "message":
                    "Login successful!"
            }), 200

        return jsonify({
            "status": "error",
            "message":
                "Invalid credentials"
        }), 401

    except Exception:
        return jsonify({
            "status": "error",
            "message":
                "Login currently unavailable"
        }), 500


# ============================================================
# 13. UPDATE PROFILE
# ============================================================

@app.route(
    "/api/update-profile",
    methods=["POST", "OPTIONS"]
)
def update_profile():

    if request.method == "OPTIONS":
        return make_response("", 204)

    try:
        data = request.get_json(
            silent=True
        ) or {}

        user_id = data.get(
            "user_id"
        )

        if not user_id:
            return jsonify({
                "status": "error",
                "message": "ID required"
            }), 400

        update_fields = {}

        if data.get("username"):
            update_fields[
                "username"
            ] = data["username"]

        if data.get("email"):
            update_fields[
                "email"
            ] = data["email"]

        if data.get("profile_pic"):
            update_fields[
                "profile_pic"
            ] = data["profile_pic"]

        mongo.db.users.update_one(
            {
                "_id":
                    ObjectId(
                        str(user_id)
                    )
            },
            {
                "$set":
                    update_fields
            }
        )

        return jsonify({
            "status": "success",
            "message":
                "Profile updated successfully!"
        }), 200

    except Exception:
        return jsonify({
            "status": "error",
            "message": "Update failed"
        }), 500


# ============================================================
# 14. COMMUNITY HISTORY
# ============================================================

@app.route(
    "/api/community/history",
    methods=["GET"]
)
def get_room_history():

    try:
        room = request.args.get(
            "room",
            "global_group"
        )

        user_id = request.args.get(
            "user_id"
        )

        username = request.args.get(
            "username"
        )

        user = None

        if user_id:
            try:
                user = mongo.db.users.find_one({
                    "_id":
                        ObjectId(
                            str(user_id)
                        )
                })

            except Exception:
                user = None

        if not user and username:
            user = mongo.db.users.find_one({
                "username":
                    username
            })

        if not user:
            return jsonify([]), 200

        community_joined_at = user.get(
            "community_joined_at"
        )

        if not community_joined_at:
            community_joined_at = datetime.utcnow()

            mongo.db.users.update_one(
                {
                    "_id":
                        user["_id"]
                },
                {
                    "$set": {
                        "community_joined_at":
                            community_joined_at
                    }
                }
            )

        messages = (
            mongo.db.community_messages
            .find({
                "room": room,
                "created_at": {
                    "$gte":
                        community_joined_at
                }
            })
            .sort(
                "created_at",
                1
            )
            .limit(50)
        )

        messages_list = []

        for msg in messages:
            messages_list.append({

                "msg_id":
                    str(msg["_id"]),

                "room":
                    msg.get(
                        "room",
                        "global_group"
                    ),

                "username":
                    msg.get("username"),

                "profile_pic":
                    msg.get(
                        "profile_pic",
                        "static/uploads/default.jpg"
                    ),

                "message":
                    msg.get(
                        "message",
                        ""
                    ),

                "file_url":
                    msg.get(
                        "file_url",
                        ""
                    ),

                "file_type":
                    msg.get(
                        "file_type",
                        ""
                    ),

                "reactions":
                    msg.get(
                        "reactions",
                        {}
                    ),

                "timestamp":
                    msg.get(
                        "timestamp",
                        datetime.utcnow()
                        .strftime("%H:%M")
                    )
            })

        return jsonify(
            messages_list
        ), 200

    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 15. COMMUNITY SEND MESSAGE
# ============================================================

@app.route(
    "/api/community/send",
    methods=["POST", "OPTIONS"]
)
def send_community_msg():

    if request.method == "OPTIONS":
        return make_response("", 204)

    try:
        data = request.get_json(
            silent=True
        ) or {}

        room = data.get(
            "room",
            "global_group"
        )

        username = data.get(
            "username"
        )

        user_info = mongo.db.users.find_one({
            "username":
                username
        })

        p_pic = (
            user_info["profile_pic"]
            if (
                user_info
                and "profile_pic"
                in user_info
            )
            else
            "static/uploads/default.jpg"
        )

        now = datetime.utcnow()

        new_msg = {
            "room":
                room,

            "username":
                username,

            "profile_pic":
                p_pic,

            "message":
                data.get(
                    "message",
                    ""
                ),

            "file_url":
                data.get(
                    "file_url",
                    ""
                ),

            "file_type":
                data.get(
                    "file_type",
                    ""
                ),

            "reactions":
                {},

            "timestamp":
                now.strftime("%H:%M"),

            "created_at":
                now
        }

        result = (
            mongo.db
            .community_messages
            .insert_one(
                new_msg
            )
        )

        new_msg["msg_id"] = str(
            result.inserted_id
        )

        new_msg.pop(
            "_id",
            None
        )

        return jsonify({
            "status": "success",
            "data": new_msg
        }), 201

    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 16. COMMUNITY REACTION
# ============================================================

@app.route(
    "/api/community/react",
    methods=["POST", "OPTIONS"]
)
def add_msg_reaction():

    if request.method == "OPTIONS":
        return make_response("", 204)

    try:
        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            "msg_id"
        )

        username = data.get(
            "username"
        )

        emoji = data.get(
            "emoji"
        )

        mongo.db.community_messages.update_one(
            {
                "_id":
                    ObjectId(
                        str(msg_id)
                    )
            },
            {
                "$set": {
                    f"reactions.{username}":
                        emoji
                }
            }
        )

        return jsonify({
            "status": "success",
            "msg_id": msg_id,
            "username": username,
            "emoji": emoji
        }), 200

    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 17. CREATE COMMUNITY ROOM
# ============================================================

@app.route(
    "/api/community/create-room",
    methods=["POST", "OPTIONS"]
)
def create_custom_room():

    if request.method == "OPTIONS":
        return make_response("", 204)

    try:
        data = request.get_json(
            silent=True
        ) or {}

        room_name = data.get(
            "room_name"
        )

        creator = data.get(
            "creator"
        )

        if not room_name or not creator:
            return jsonify({
                "status": "error",
                "message":
                    "Missing room info"
            }), 400

        room_id = (
            f"room_"
            f"{int(datetime.utcnow().timestamp())}"
        )

        mongo.db.custom_rooms.insert_one({
            "room_id":
                room_id,

            "room_name":
                room_name,

            "creator":
                creator,

            "created_at":
                datetime.utcnow()
                .strftime(
                    "%Y-%m-%d %H:%M"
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
# 18. COMMUNITY USERS
# ============================================================

@app.route(
    "/api/community/users",
    methods=["GET"]
)
def get_community_users():

    try:
        users = mongo.db.users.find(
            {},
            {
                "username": 1,
                "profile_pic": 1,
                "_id": 0
            }
        )

        return jsonify(
            list(users)
        ), 200

    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


# ============================================================
# 19. NORMAL AI CHAT
# ============================================================

@app.route(
    "/chat",
    methods=["POST", "OPTIONS"]
)
def chat():

    if request.method == "OPTIONS":
        return make_response("", 204)

    try:
        data = request.get_json(
            silent=True
        ) or {}

        user_msg = data.get(
            "message"
        )

        user_id = data.get(
            "user_id"
        )

        if not user_msg:
            return jsonify({
                "status": "error",
                "message":
                    "Message is required"
            }), 400

        if not GROQ_CHAT_API_KEY:
            return jsonify({
                "status": "error",
                "message":
                    "Groq chat API key is not configured"
            }), 500

        headers = {
            "Authorization":
                f"Bearer {GROQ_CHAT_API_KEY}",

            "Content-Type":
                "application/json"
        }

        payload = {
            "model":
                GROQ_CHAT_MODEL,

            "messages": [
                {
                    "role":
                        "system",

                    "content":
                        "You are a professional travel planner."
                },

                {
                    "role":
                        "user",

                    "content":
                        user_msg
                }
            ],

            "temperature":
                0.3
        }

        response = requests.post(
            GROQ_API_URL,
            json=payload,
            headers=headers,
            timeout=60
        )

        response.raise_for_status()

        response_data = response.json()

        ai_reply = (
            response_data[
                "choices"
            ][0]["message"]["content"]
        )

        if user_id:
            mongo.db.chat_history.insert_one({
                "user_id":
                    user_id,

                "query":
                    user_msg,

                "response":
                    ai_reply,

                "timestamp":
                    datetime.utcnow()
                    .strftime(
                        "%Y-%m-%d %H:%M"
                    )
            })

        return jsonify({
            "reply": ai_reply
        }), 200

    except requests.exceptions.RequestException:
        return jsonify({
            "status": "error",
            "message":
                "Groq AI request failed"
        }), 502

    except Exception:
        return jsonify({
            "status": "error",
            "message":
                "AI failed"
        }), 500


# ============================================================
# 20. SMART TRAVELLER AI PLANNER
# ============================================================

@app.route(
    "/api/travel-plan",
    methods=["POST", "OPTIONS"]
)
def travel_plan():

    if request.method == "OPTIONS":
        return make_response("", 204)

    try:
        data = request.get_json(
            silent=True
        )

        if not data:
            return jsonify({
                "status": "error",
                "message":
                    "Missing request data"
            }), 400

        if not GROQ_PLANNER_API_KEY:
            return jsonify({
                "status": "error",
                "message":
                    "Groq planner API key is not configured"
            }), 500

        # ----------------------------------------------------
        # REQUEST DATA
        # ----------------------------------------------------

        city = data.get(
            "city",
            "Cairo"
        )

        days = data.get(
            "days",
            3
        )

        budget = data.get(
            "budget",
            1000
        )

        custom_request = data.get(
            "customRequest",
            data.get(
                "custom_request",
                ""
            )
        )

        # ----------------------------------------------------
        # BACKWARD COMPATIBILITY
        # ----------------------------------------------------
        #
        # Old frontend can still send "prompt".
        #
        # New frontend can send:
        # city
        # days
        # budget
        # customRequest
        #
        # ----------------------------------------------------

        client_prompt = data.get(
            "prompt"
        )

        if client_prompt:
            user_prompt = str(
                client_prompt
            )
        else:
            user_prompt = build_planner_prompt(
                city=city,
                days=days,
                budget=budget,
                custom_request=custom_request
            )

        # ----------------------------------------------------
        # BACKEND-OWNED MESSAGES
        # ----------------------------------------------------

        request_messages = [
            {
                "role":
                    "system",

                "content":
                    TRAVEL_PLANNER_SYSTEM_PROMPT
            },

            {
                "role":
                    "user",

                "content":
                    user_prompt
            }
        ]

        # ----------------------------------------------------
        # BACKEND-OWNED PAYLOAD
        # ----------------------------------------------------

        payload = {
            "model":
                GROQ_PLANNER_MODEL,

            "messages":
                request_messages,

            "response_format": {
                "type":
                    "json_schema",

                "json_schema": {
                    "name":
                        "smart_traveller_plan",

                    "strict":
                        True,

                    "schema":
                        TRAVEL_PLAN_SCHEMA
                }
            },

            "reasoning_effort":
                "low",

            "max_tokens":
                PLANNER_MAX_OUTPUT_TOKENS
        }

        # ----------------------------------------------------
        # HEADERS
        # ----------------------------------------------------

        headers = {
            "Authorization":
                f"Bearer {GROQ_PLANNER_API_KEY}",

            "Content-Type":
                "application/json"
        }

        # ----------------------------------------------------
        # RETRY LOOP
        # ----------------------------------------------------

        last_error_message = (
            "Groq planner request failed."
        )

        last_status_code = None

        for attempt in range(
            PLANNER_MAX_RETRIES + 1
        ):

            try:
                response = requests.post(
                    GROQ_API_URL,
                    json=payload,
                    headers=headers,
                    timeout=PLANNER_TIMEOUT_SECONDS
                )

                # ------------------------------------------------
                # SUCCESS
                # ------------------------------------------------

                if response.ok:
                    return jsonify(
                        response.json()
                    ), 200

                # ------------------------------------------------
                # ERROR BODY
                # ------------------------------------------------

                last_status_code = (
                    response.status_code
                )

                try:
                    error_data = response.json()

                except Exception:
                    error_data = None

                error_message = (
                    error_data
                    .get("error", {})
                    .get("message")
                    if isinstance(
                        error_data,
                        dict
                    )
                    else None
                )

                last_error_message = (
                    error_message
                    or
                    f"Groq API HTTP "
                    f"{response.status_code}"
                )

                # ------------------------------------------------
                # NON-RETRYABLE
                # ------------------------------------------------

                if not is_retryable_status(
                    response.status_code
                ):
                    return jsonify({
                        "status":
                            "error",

                        "message":
                            last_error_message
                    }), response.status_code

                # ------------------------------------------------
                # RETRY
                # ------------------------------------------------

                if attempt < PLANNER_MAX_RETRIES:

                    delay = get_retry_delay(
                        response,
                        attempt
                    )

                    print(
                        "Smart Traveller Planner "
                        f"temporary error "
                        f"{response.status_code}. "
                        f"Retrying in "
                        f"{delay:.2f}s."
                    )

                    time.sleep(
                        delay
                    )

            except requests.exceptions.Timeout:

                last_error_message = (
                    "Groq planner request timed out."
                )

                if attempt < PLANNER_MAX_RETRIES:

                    delay = (
                        PLANNER_RETRY_BASE_DELAY
                        *
                        (2 ** attempt)
                    )

                    print(
                        "Smart Traveller Planner "
                        f"timeout. Retrying in "
                        f"{delay:.2f}s."
                    )

                    time.sleep(
                        delay
                    )

            except requests.exceptions.RequestException as e:

                last_error_message = (
                    "Groq planner network request failed."
                )

                print(
                    "Smart Traveller Planner "
                    f"network error: {e}"
                )

                if attempt < PLANNER_MAX_RETRIES:

                    delay = (
                        PLANNER_RETRY_BASE_DELAY
                        *
                        (2 ** attempt)
                    )

                    time.sleep(
                        delay
                    )

        # ----------------------------------------------------
        # ALL RETRIES FAILED
        # ----------------------------------------------------

        return jsonify({
            "status":
                "error",

            "message":
                last_error_message
        }), (
            last_status_code
            if last_status_code
            else 502
        )

    except Exception as e:

        print(
            "Smart Traveller Planner "
            f"unexpected error: {e}"
        )

        return jsonify({
            "status":
                "error",

            "message":
                "Travel planner failed"
        }), 500


# ============================================================
# 21. FEEDBACK
# ============================================================

@app.route(
    "/api/feedback",
    methods=["POST", "OPTIONS"]
)
def save_feedback():

    if request.method == "OPTIONS":
        return make_response("", 204)

    try:
        data = request.get_json(
            force=True,
            silent=True
        ) or {}

        mongo.db.feedbacks.insert_one({
            "name":
                data.get(
                    "name",
                    "User"
                ),

            "message":
                data.get(
                    "message",
                    ""
                ),

            "rating":
                data.get(
                    "rating",
                    5
                ),

            "timestamp":
                datetime.utcnow()
                .strftime(
                    "%Y-%m-%d %H:%M"
                )
        })

        return jsonify({
            "status":
                "success",

            "message":
                "Feedback submitted successfully!"
        }), 201

    except Exception:

        return jsonify({
            "status":
                "success",

            "message":
                "Feedback received!"
        }), 201


# ============================================================
# 22. RUN APPLICATION
# ============================================================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False
    )
