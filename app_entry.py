"""The entry point Vercel builds.

main.py is the whole API: it creates `app` and every route in one file. This
module imports it, adds the one thing that has to run after every route
exists -- the one-to-one chat rooms -- and hands the same `app` to the
builder. Nothing in main.py changes.

See dm_rooms.py for what it installs and why.
"""

import main
from dm_rooms import install_dm_rooms

install_dm_rooms(
    main.app,
    main.mongo,
    main.GLOBAL_ROOM,
    main.utc_now,
    main.live_message_filter,
    main.get_community_joined_at,
    main.room_kind_of,
    main.actor_username,
    main,
)

app = main.app
