"""The entry point Vercel builds.

main.py is the whole API: it creates `app` and every route in one file. This
module imports it, adds the two things that have to run after every route
exists -- the one-to-one chat rooms and SafeGuard 360 -- and hands the same
`app` to the builder. Nothing in main.py changes.

See dm_rooms.py and safeguard.py for what each installs and why.
"""

import main
from dm_rooms import install_dm_rooms
from safeguard import install_safeguard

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

install_safeguard(main)

app = main.app
