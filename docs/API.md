# API routes

Every route below is registered in `main.py`, generated from the source.

Routes: 225

## Roles and refusals

An `/api/admin/...` route needs an admin: `role: admin` or a name in
`ADMIN_USERNAMES`. The routes below need the platform owner (`super_admin`,
named by `SUPER_ADMIN_USERNAMES` or carried as `role: super_admin` on the
account). A plain admin calling one gets:

```json
{"status": "error", "message": "Only the platform owner can do that.", "code": "super_admin_required"}
```

| Route | Methods |
| --- | --- |
| `/api/admin/backup/export` | GET |
| `/api/admin/settings` | GET,POST |
| `/api/admin/staff/<username>/role` | POST |
| `/api/admin/support/threads/cleanup` | POST |
| `/api/admin/users/<username>/delete` | POST |
| `/api/admin/users/<username>/remove-from-community` | POST |
| `/api/admin/xp` | GET,POST |

The staff role route refuses the owner role itself with
`403 {"code": "super_admin_locked"}`, so the owner tier is never handed out
from the panel, and it refuses any change to the owner's own role.
`GET /api/admin/verification/<username>` answers `"owner": true|false` for the
account making the call, which is how the panel decides whether to show the
owner-only tabs.

## Pages and services

| Route | Methods | Handler |
| --- | --- | --- |
| `/` | GET | `status` |
| `/chat` | POST,OPTIONS | `chat` |
| `/login` | POST,OPTIONS | `login` |
| `/register` | POST,OPTIONS | `register` |
| `/static/uploads/default.jpeg` | GET | `default_avatar` |
| `/static/uploads/default.jpg` | GET | `default_avatar` |
| `/svc/auth/forgot-password` | POST,OPTIONS | `forgot_password` |
| `/svc/auth/reset-password` | POST,OPTIONS | `reset_password` |
| `/svc/logout` | POST,OPTIONS | `logout` |
| `/svc/me` | GET,OPTIONS | `who_am_i` |

## Other API

| Route | Methods | Handler |
| --- | --- | --- |
| `/api/account` | DELETE,POST,OPTIONS | `delete_my_account` |
| `/api/feedback` | POST,OPTIONS | `save_feedback` |
| `/api/premium` | GET,OPTIONS | `premium_status` |
| `/api/profile` | GET,OPTIONS | `my_profile` |
| `/api/profile/<username>` | GET,OPTIONS | `member_profile` |
| `/api/update-profile` | POST,OPTIONS | `update_profile` |

## Admin

| Route | Methods | Handler |
| --- | --- | --- |
| `/api/admin/accounts` | GET | `admin_accounts` |
| `/api/admin/ai` | GET,POST,OPTIONS | `admin_ai` |
| `/api/admin/analytics` | GET | `admin_analytics` |
| `/api/admin/announcements` | POST,OPTIONS | `admin_announcement` |
| `/api/admin/appeals` | GET | `admin_appeals` |
| `/api/admin/appeals/<appeal_id>/resolve` | POST,OPTIONS | `admin_resolve_appeal` |
| `/api/admin/audit` | GET | `admin_audit_list` |
| `/api/admin/backup/export` | GET | `admin_backup_export` |
| `/api/admin/chat-reports` | GET | `admin_chat_reports` |
| `/api/admin/chat-reports/<report_id>/resolve` | POST | `admin_resolve_chat_report` |
| `/api/admin/comments` | GET | `admin_comments` |
| `/api/admin/comments/<comment_id>/delete` | POST | `admin_delete_comment` |
| `/api/admin/contests` | GET,POST,OPTIONS | `admin_contests` |
| `/api/admin/contests/<contest_id>/close` | POST | `admin_close_contest` |
| `/api/admin/feedback` | GET | `admin_feedback_list` |
| `/api/admin/feedback/<feedback_id>` | DELETE | `admin_delete_feedback` |
| `/api/admin/games` | GET | `admin_games` |
| `/api/admin/games/<game>/questions` | POST,OPTIONS | `admin_game_add_question` |
| `/api/admin/games/<game>/questions/<int:position>/remove` | POST,OPTIONS | `admin_game_remove_question` |
| `/api/admin/games/<game>/reset` | POST,OPTIONS | `admin_game_reset` |
| `/api/admin/games/rules` | POST,OPTIONS | `admin_game_rules` |
| `/api/admin/groups` | GET | `admin_groups` |
| `/api/admin/groups/<room_id>/closed` | POST,OPTIONS | `admin_group_closed` |
| `/api/admin/groups/<room_id>/hidden` | POST,OPTIONS | `admin_group_hidden` |
| `/api/admin/groups/<room_id>/moderator` | POST,DELETE,OPTIONS | `admin_group_moderator` |
| `/api/admin/posts` | GET | `admin_posts` |
| `/api/admin/posts/<post_id>/delete` | POST | `admin_delete_post` |
| `/api/admin/posts/<post_id>/hide` | POST | `admin_hide_post` |
| `/api/admin/reports` | GET | `admin_report_list` |
| `/api/admin/reports/<report_id>/resolve` | POST | `admin_resolve_report` |
| `/api/admin/safety/events` | GET | `admin_security_events` |
| `/api/admin/safety/spam` | GET | `admin_spam_flags` |
| `/api/admin/safety/spam/<flag_id>/resolve` | POST,OPTIONS | `admin_resolve_spam` |
| `/api/admin/settings` | GET,POST,OPTIONS | `admin_site_settings` |
| `/api/admin/staff` | GET | `admin_staff_list` |
| `/api/admin/staff/<username>/role` | POST | `admin_staff_set_role` |
| `/api/admin/storage` | GET | `admin_storage` |
| `/api/admin/stories` | GET | `admin_stories` |
| `/api/admin/support/reply` | POST | `admin_support_reply` |
| `/api/admin/support/threads` | GET | `admin_support_threads` |
| `/api/admin/support/threads/cleanup` | POST,OPTIONS | `admin_support_threads_cleanup` |
| `/api/admin/users/<user_id>/premium` | POST | `admin_grant_premium` |
| `/api/admin/users/<user_id>/premium/revoke` | POST | `admin_revoke_premium` |
| `/api/admin/users/<user_id>/unverify` | POST | `admin_unverify_user` |
| `/api/admin/users/<user_id>/verification` | GET | `admin_verification_history` |
| `/api/admin/users/<user_id>/verify` | POST | `admin_verify_user` |
| `/api/admin/users/<username>/ban` | POST | `admin_ban_user` |
| `/api/admin/users/<username>/delete` | POST | `admin_delete_account` |
| `/api/admin/users/<username>/remove-from-community` | POST | `admin_remove_from_community` |
| `/api/admin/users/<username>/unban` | POST | `admin_unban_user` |
| `/api/admin/verification-requests` | GET | `admin_verification_requests` |
| `/api/admin/verification/<request_id>/approve` | POST | `admin_approve_verification_request` |
| `/api/admin/verification/<request_id>/reject` | POST | `admin_reject_verification_request` |
| `/api/admin/verification/<username>` | GET | `admin_verification_state` |
| `/api/admin/verification/<username>/grant` | POST | `admin_grant_by_username` |
| `/api/admin/verification/<username>/log` | GET | `admin_verification_log` |
| `/api/admin/verification/<username>/revoke` | POST | `admin_revoke_by_username` |
| `/api/admin/xp` | GET,POST,OPTIONS | `admin_xp` |

## AI and chat

| Route | Methods | Handler |
| --- | --- | --- |
| `/api/ai/chat` | POST,OPTIONS | `ai_chat` |
| `/api/ai/places` | POST,OPTIONS | `ai_places` |
| `/api/plans` | GET,POST,OPTIONS | `saved_plans` |
| `/api/plans/<plan_id>` | GET,PUT,PATCH,DELETE,OPTIONS | `saved_plan` |

## Community

| Route | Methods | Handler |
| --- | --- | --- |
| `/api/community/accept-rules` | POST | `community_accept_rules` |
| `/api/community/ai/assist` | POST,OPTIONS | `community_ai_assist` |
| `/api/community/ai/summarize` | POST,OPTIONS | `community_ai_summarize` |
| `/api/community/appeals` | GET,POST,OPTIONS | `community_appeals` |
| `/api/community/appeals/ban` | POST,OPTIONS | `community_appeal_ban` |
| `/api/community/badges/<username>` | GET | `community_badges` |
| `/api/community/block/<username>` | POST,DELETE,OPTIONS | `community_block` |
| `/api/community/blocks` | GET | `community_blocks` |
| `/api/community/bots` | GET,POST,OPTIONS | `community_bots` |
| `/api/community/bots/<bot_id>` | GET,PUT,DELETE,OPTIONS | `community_bot` |
| `/api/community/bots/<bot_id>/chat` | POST,OPTIONS | `community_bot_chat` |
| `/api/community/buddies` | GET,POST,OPTIONS | `community_buddies` |
| `/api/community/buddies/<buddy_id>` | GET,DELETE,OPTIONS | `one_buddy_request` |
| `/api/community/buddies/<buddy_id>/interest` | POST,OPTIONS | `buddy_interest` |
| `/api/community/buddies/<buddy_id>/interests` | GET,OPTIONS | `buddy_interest_list` |
| `/api/community/buddies/<buddy_id>/interests/<username>` | POST,OPTIONS | `buddy_interest_decision` |
| `/api/community/buddies/mine` | GET | `my_buddy_requests` |
| `/api/community/challenges` | GET,OPTIONS | `community_challenges` |
| `/api/community/chat-flags` | GET | `get_chat_flags` |
| `/api/community/chat-flags` | POST,OPTIONS | `set_chat_flag` |
| `/api/community/contests` | GET | `community_contests` |
| `/api/community/contests/<contest_id>` | GET | `community_contest` |
| `/api/community/contests/<contest_id>/enter` | POST | `community_enter_contest` |
| `/api/community/contests/<contest_id>/entries/<entry_id>/vote` | POST,DELETE,OPTIONS | `community_vote_contest_entry` |
| `/api/community/create-room` | POST,OPTIONS | `create_custom_room` |
| `/api/community/cups` | GET,OPTIONS | `my_cups` |
| `/api/community/cups/<username>` | GET,OPTIONS | `member_cups` |
| `/api/community/delete` | DELETE,POST,OPTIONS | `delete_message` |
| `/api/community/discover` | GET | `community_discover` |
| `/api/community/edit` | PUT,POST,OPTIONS | `edit_message` |
| `/api/community/feed` | GET,OPTIONS | `community_feed` |
| `/api/community/follow/<username>` | POST,DELETE,OPTIONS | `follow_member` |
| `/api/community/follows/<username>` | GET,OPTIONS | `member_follows` |
| `/api/community/forward` | POST,OPTIONS | `forward_message` |
| `/api/community/friends` | GET,OPTIONS | `list_friends` |
| `/api/community/friends/request` | POST,OPTIONS | `ask_to_be_friends` |
| `/api/community/friends/respond` | POST,OPTIONS | `answer_a_friend_request` |
| `/api/community/games` | GET,OPTIONS | `list_games` |
| `/api/community/games/<game>` | GET,OPTIONS | `get_game_round` |
| `/api/community/games/<game>/answer` | POST,OPTIONS | `answer_game_round` |
| `/api/community/groups` | GET,POST,OPTIONS | `community_groups` |
| `/api/community/groups/<room_id>` | GET,PATCH,DELETE,OPTIONS | `community_group` |
| `/api/community/groups/<room_id>/invite` | POST,OPTIONS | `community_group_invite` |
| `/api/community/groups/<room_id>/join` | POST,DELETE,OPTIONS | `community_group_join` |
| `/api/community/groups/<room_id>/posts` | GET,OPTIONS | `community_group_posts` |
| `/api/community/groups/<room_id>/requests` | GET,OPTIONS | `community_group_requests` |
| `/api/community/groups/<room_id>/requests/<username>` | POST,OPTIONS | `community_group_request_decision` |
| `/api/community/groups/invites/<invite_id>/respond` | POST,OPTIONS | `community_group_invite_respond` |
| `/api/community/hashtags` | GET,OPTIONS | `community_hashtags` |
| `/api/community/hashtags/<tag>` | GET,OPTIONS | `community_hashtag_posts` |
| `/api/community/hidden-chats` | GET | `hidden_chats` |
| `/api/community/highlights` | POST,OPTIONS | `community_create_highlight` |
| `/api/community/highlights/<highlight_id>` | DELETE | `community_delete_highlight` |
| `/api/community/highlights/<username>` | GET | `community_highlights` |
| `/api/community/history` | GET | `get_room_history` |
| `/api/community/join-room` | POST,OPTIONS | `join_custom_room` |
| `/api/community/leaderboard` | GET,OPTIONS | `community_leaderboard` |
| `/api/community/link-preview` | POST,OPTIONS | `link_preview_route` |
| `/api/community/media/<file_id>` | GET | `get_community_media` |
| `/api/community/message/<msg_id>` | DELETE,POST,OPTIONS | `destroy_message` |
| `/api/community/message/<msg_id>/reads` | GET | `message_reads` |
| `/api/community/messages/new` | GET | `get_new_messages` |
| `/api/community/messages/wait` | GET | `wait_for_messages` |
| `/api/community/mute/<username>` | POST,DELETE,OPTIONS | `community_mute` |
| `/api/community/mutes` | GET | `community_mutes` |
| `/api/community/notifications` | GET,OPTIONS | `my_notifications` |
| `/api/community/notifications/prefs` | GET,POST,OPTIONS | `notification_prefs_route` |
| `/api/community/notifications/read` | POST,OPTIONS | `read_notifications` |
| `/api/community/pin` | POST,OPTIONS | `pin_message` |
| `/api/community/pinned` | GET | `pinned_messages` |
| `/api/community/poll/create` | POST,OPTIONS | `create_poll` |
| `/api/community/poll/vote` | POST,OPTIONS | `vote_poll` |
| `/api/community/polls/<post_id>` | GET,OPTIONS | `poll_read` |
| `/api/community/polls/<post_id>/vote` | POST,OPTIONS | `poll_vote` |
| `/api/community/posts` | GET,POST,OPTIONS | `forum_posts` |
| `/api/community/posts/<post_id>` | GET,PUT,DELETE,OPTIONS | `forum_post` |
| `/api/community/posts/<post_id>/comments` | GET,POST,OPTIONS | `forum_comments` |
| `/api/community/posts/<post_id>/comments/<comment_id>` | DELETE,OPTIONS | `forum_delete_comment` |
| `/api/community/posts/<post_id>/react` | POST,OPTIONS | `forum_react` |
| `/api/community/posts/<post_id>/repost` | POST,OPTIONS | `repost_post` |
| `/api/community/posts/<post_id>/save` | POST,DELETE,OPTIONS | `forum_save_post` |
| `/api/community/presence` | GET | `get_presence` |
| `/api/community/presence` | POST,OPTIONS | `update_presence` |
| `/api/community/privacy` | GET,PUT,OPTIONS | `community_privacy` |
| `/api/community/public-groups` | GET | `public_groups` |
| `/api/community/public-groups/search` | GET,OPTIONS | `search_public_groups` |
| `/api/community/push/key` | GET | `push_key` |
| `/api/community/push/subscribe` | POST,DELETE,OPTIONS | `push_subscribe` |
| `/api/community/push/test` | POST,OPTIONS | `push_test` |
| `/api/community/quiz` | GET,OPTIONS | `today_quiz` |
| `/api/community/quiz/answer` | POST,OPTIONS | `answer_today_quiz` |
| `/api/community/react` | POST,OPTIONS | `add_msg_reaction` |
| `/api/community/read` | POST,OPTIONS | `mark_message_read` |
| `/api/community/reply` | POST,OPTIONS | `reply_to_message` |
| `/api/community/report-chat` | POST,OPTIONS | `report_chat` |
| `/api/community/reports` | POST,OPTIONS | `community_report` |
| `/api/community/request-verification` | POST,OPTIONS | `request_verification` |
| `/api/community/room/<room_id>` | GET | `room_info` |
| `/api/community/room/<room_id>/announcement` | GET,POST,DELETE,OPTIONS | `room_announcement_route` |
| `/api/community/room/<room_id>/disappearing` | POST,OPTIONS | `set_disappearing` |
| `/api/community/room/<room_id>/hide` | POST,DELETE,OPTIONS | `hide_room` |
| `/api/community/room/<room_id>/info` | POST,OPTIONS | `set_room_info` |
| `/api/community/room/<room_id>/join` | POST,OPTIONS | `join_public_group` |
| `/api/community/room/<room_id>/leave` | POST,OPTIONS | `leave_room` |
| `/api/community/room/<room_id>/members` | POST,OPTIONS | `room_members` |
| `/api/community/room/<room_id>/moderators` | GET,POST,OPTIONS | `room_moderators` |
| `/api/community/room/<room_id>/permissions` | GET,POST,OPTIONS | `room_permissions` |
| `/api/community/room/<room_id>/photo` | POST,DELETE,OPTIONS | `room_photo` |
| `/api/community/room/<room_id>/public` | POST,OPTIONS | `set_room_public` |
| `/api/community/rooms` | GET | `get_custom_rooms` |
| `/api/community/rules-state` | GET | `community_rules_state` |
| `/api/community/search` | GET | `search_messages` |
| `/api/community/send` | POST,OPTIONS | `send_community_msg` |
| `/api/community/share-destination` | POST,OPTIONS | `share_destination` |
| `/api/community/share-location` | POST,OPTIONS | `share_location` |
| `/api/community/share-trip-plan` | POST,OPTIONS | `share_trip_plan` |
| `/api/community/star` | POST,OPTIONS | `star_message` |
| `/api/community/starred` | GET | `starred_messages` |
| `/api/community/stories` | GET,OPTIONS | `community_stories` |
| `/api/community/stories/<story_id>/like` | POST,OPTIONS | `community_story_like` |
| `/api/community/stories/<story_id>/view` | POST,OPTIONS | `community_story_view` |
| `/api/community/stories/<story_id>/viewers` | GET,OPTIONS | `community_story_viewers` |
| `/api/community/support-open` | POST,OPTIONS | `support_open` |
| `/api/community/system-message` | POST,OPTIONS | `create_system_message` |
| `/api/community/typing` | GET | `get_typing_users` |
| `/api/community/typing` | POST,OPTIONS | `update_typing` |
| `/api/community/unread` | GET | `get_unread_counts` |
| `/api/community/upload` | POST,OPTIONS | `upload_community_file` |
| `/api/community/upload/quota` | GET,OPTIONS | `chat_upload_quota` |
| `/api/community/upload/session` | POST,OPTIONS | `start_upload_session` |
| `/api/community/upload/session/<upload_id>` | DELETE,OPTIONS | `abort_upload_session` |
| `/api/community/upload/session/<upload_id>/chunk/<int:index>` | POST,PUT,OPTIONS | `upload_session_chunk` |
| `/api/community/upload/session/<upload_id>/finish` | POST,OPTIONS | `finish_upload_session` |
| `/api/community/username-available` | GET | `username_available` |
| `/api/community/users` | GET | `get_community_users` |
| `/api/community/users/<username>` | GET | `community_member_profile` |
| `/api/community/verify-email` | POST,OPTIONS | `verify_email_code` |
| `/api/community/verify-email/resend` | POST,OPTIONS | `verify_email_resend` |
| `/api/community/verify-email/status` | GET,OPTIONS | `verify_email_status` |

## Chat: what the second phase added

Every route here is signed in, answers per caller, and refuses a caller who is
not in the room. A refusal carries a `code` the page can act on without
reading the message.

### Link previews

`POST /api/community/link-preview` with `{"url": "https://..."}` answers
`{"status": "success", "preview": {...}}`, or `422` with `code: "no_preview"`
and a `reason` (`not_a_link`, `private_address`, `unreachable`, `not_a_page`,
`too_many_redirects`, `no_preview`).

```json
{"status": "success", "preview": {
  "url": "https://example.com/aswan",
  "title": "Aswan in October",
  "description": "The best month for the high dam.",
  "image": "https://example.com/images/aswan.jpg",
  "site_name": "Nile Notes",
  "type": "article",
  "icon": "https://example.com/favicon.ico"
}}
```

The page is read by the server from its own `og:` tags, `twitter:` tags,
`<title>`, `description` and icon. The body is cut at 512 KB, a request gives
up after 4 seconds, and every hop of a redirect is checked. A link to a
private, loopback or link-local address is refused before anything is fetched.
A card is kept for a week, so a busy link is read once.

`POST /api/community/send` takes `"link_preview": true` (or `"preview": true`)
and attaches the card of the first link in the message. A card sent in the body
is ignored: only the page decides what its card says. Every message row carries
`link_preview` (`null` when there is none), and a forwarded copy carries the
same card.

### Deleting a chat for one account

`POST /api/community/room/<room_id>/hide` clears the chat for the caller:
it leaves `/api/community/rooms`, its words leave
`/api/community/history`, and it stops counting in `/api/community/unread`.
`DELETE` on the same route brings it back with its words.

`GET /api/community/hidden-chats` lists what the caller cleared.
`/api/community/rooms?include_hidden=1` lists them beside the rest, with
`"hidden": true` on the row.

A new message in a cleared chat brings the chat back into the list by itself,
and what was said before the clear stays cleared.

### Reporting a group

`POST /api/community/report-chat` takes `target_type: "group"` with the room
id as `target_id`. A member may report a group; an outsider gets `403
not_a_member`, the owner gets `400`, and a second open report from the same
person answers `already_reported: true`. The row carries `room_name` and
`member_count` beside the reason, so the admin queue shows what was reported.

### A group's picture

`POST /api/community/room/<room_id>/photo` with a multipart `file` sets the
picture and answers `{"status": "success", "photo": "/api/community/media/..."}`.
`DELETE` clears it. Only the owner, a moderator or an admin may change it.

The picture is sniffed from its bytes, so only JPEG, PNG, GIF and WEBP are
accepted, up to the same cap as every other upload. It is served by
`/api/community/media/<file_id>` inline. The address appears as `photo` in
`/api/community/rooms`, `/api/community/room/<room_id>`,
`/api/community/groups/<room_id>`, `/api/community/public-groups` and
`/api/community/hidden-chats`. Setting a new picture deletes the old bytes.

### An old username

Renaming through `/api/update-profile` keeps the old name on the account, and
the old name still resolves: `GET /api/profile/<old_name>` and
`GET /api/community/users/<old_name>` answer with the current profile plus
`"redirected_from": "<the name that was asked for>"`. `GET /api/profile` lists
the account's own `former_usernames`.

A name that somebody used to have cannot be taken by anyone else: sign-up and
rename both answer `409` with `code: "username_retired"`.
`GET /api/community/username-available?username=<name>` needs no session and
answers `{"available": true|false, "reason": null|"taken"|"retired"|"reserved"|"invalid"}`
without naming who holds it.

### Delivery: sent, delivered, read

Every message row carries:

| Field | Meaning |
| --- | --- |
| `status` | `sent`, `delivered` (every other member's app has it) or `read` (every other member opened it) |
| `delivered_count` | how many of the other members have it |
| `read_count` | how many of the other members opened it |
| `member_count` | how many people the ticks are counted against |

The counts are from the reader's own side: a sender sees how many of the
others have the message, and a recipient sees the same for the others. The open
room has no member list, so its rows answer `status: "sent"` and
`member_count: 0`.

A message becomes delivered when the other app catches up with the room, which
is what `/api/community/messages/new`, `/api/community/messages/wait`,
`/api/community/history` and `/api/community/read` record.

`GET /api/community/message/<msg_id>/reads` adds `delivered_by`,
`delivered_count`, `pending_delivery` and `state` to the read receipts it
already returned.

### Who may do what in a group

A group carries six rules, each `all` (every member) or `staff` (its owner, its
moderators and the site admins):

| Key | Default | What it decides |
| --- | --- | --- |
| `send_messages` | `all` | who may talk |
| `add_members` | `staff` | who may add somebody |
| `remove_members` | `staff` | who may take somebody out |
| `edit_group` | `staff` | name, description, picture, disappearing messages, opening the group |
| `pin_messages` | `staff` | who may pin |
| `delete_messages` | `staff` | who may take down somebody else's message |

`GET /api/community/room/<room_id>/permissions` answers the rules and a `you`
object with `can_send`, `can_add_members`, `can_remove_members`,
`can_edit_group`, `can_pin`, `can_delete_messages`, `is_owner`,
`is_moderator` and `is_staff`. `POST` on the same route changes any of the six;
only the owner (or a site admin) may.

`GET /api/community/room/<room_id>/moderators` lists them.
`POST` with `{"username": "...", "role": "moderator"|"member"}` names one or
takes the role back; only the owner (or a site admin) may. The person hears
about it once, in the bell.

`POST /api/community/room/<room_id>/members` with
`{"action": "add"|"remove", "username": "..."}` now answers to the group's
staff instead of its creator alone. A moderator cannot take out another
moderator or the owner, cannot remove themselves through this route (that is
`/leave`), and a full group answers `group_full`. A refusal is one of
`not_allowed`, `is_creator`, `is_moderator`, `not_a_member`, `use_leave`,
`already_member`, `no_such_user`.

Every group response carries `permissions` and `you` as well, so a page can
decide what to show without a second call.

### Files: video, documents and voice notes

One file is 10 MB and one account holds 25 MB in total. The bytes decide what
a file is, and only these are accepted: JPEG, PNG, GIF, WEBP, PDF, ZIP (which
is what a `.docx`, `.xlsx` or `.pptx` is), the older Office container, and the
audio and video containers below. A file that sniffs as anything else is
refused with `400 code: "unsupported_file_type"`.

| What | Types | Served |
| --- | --- | --- |
| picture | `image/jpeg`, `image/png`, `image/gif`, `image/webp` | inline |
| voice note | `audio/webm`, `audio/ogg`, `audio/wav`, `audio/mpeg`, `audio/mp4` | inline |
| video | `video/mp4`, `video/webm`, `video/quicktime` | inline |
| document | `application/pdf`, `application/zip`, `application/vnd.ms-office` | attachment |

`POST /api/community/upload` takes the file as `file`, and two optional fields
the page produces:

- `thumbnail` - a data URL (`data:image/jpeg;base64,...`). It is decoded,
  capped at 512 KB and sniffed; anything that is not a picture is
  `400 code: "thumbnail_invalid"`. The answer carries `thumbnail_url`.
- `duration` - seconds, as the page measured them. A number past the cap (600
  seconds, ten minutes) is `400 code: "duration_too_long"`; anything that is
  not a number is `400 code: "duration_invalid"`. A picture or a document
  keeps `0`.

The answer is:

```json
{"status": "success", "file_id": "...", "file_url": "/api/community/media/...",
 "file_name": "holiday.mp4", "file_type": "video/mp4", "media_kind": "video",
 "file_size": 2200000, "thumbnail_url": "/api/community/media/...",
 "duration": 12.5,
 "quota": {"used": 2200000, "limit": 26214400, "left": 24014400}}
```

`GET /api/community/upload/quota` answers the same `used`, `limit`, `left`
plus `file_limit` and `chunk_size`, so a page can refuse a file before sending
it. A file that does not fit answers `413 code: "quota_exceeded"`.

`/api/community/media/<file_id>` answers a byte range (`Range: bytes=0-1023`,
`206` with `Content-Range`), so a video or a voice note can be seeked.

### A file too big for one request body

Vercel refuses a body past 4.5 MB, so anything bigger is sent in 3 MB pieces:

1. `POST /api/community/upload/session` with `{"size": 9000000, "file_name":
   "clip.mp4"}` answers `{"upload_id", "chunk_size", "chunks", "size",
   "expires_at"}`. A size past the cap is `413 code: "file_too_large"`, one
   past what the account has left is `413 code: "quota_exceeded"`.
2. `PUT /api/community/upload/session/<upload_id>/chunk/<index>` with the raw
   bytes as the body (`application/octet-stream`). A piece may be sent again:
   the same index replaces the earlier one, so a dropped connection costs one
   piece. A piece past `chunk_size` is `413 code: "chunk_too_large"`.
3. `POST /api/community/upload/session/<upload_id>/finish`, optionally with
   `{"thumbnail": ..., "duration": ...}`. The pieces are joined, checked as one
   file and stored; the answer is the same shape as a one-shot upload. A gap
   is `400 code: "missing_chunks"` with `missing` listing the indexes.
4. `DELETE /api/community/upload/session/<upload_id>` gives up and takes the
   pieces with it.

A session belongs to the account that opened it, and closes after six hours.
Another account's id is `404 code: "no_such_upload"`.

A message that carries a file takes `media_duration` (or `duration`) and
`thumbnail_url` as well; a duration past the cap is `400
code: "duration_too_long"`, and a `thumbnail_url` that is not this app's own
media route is dropped rather than stored. Every message row carries
`media_duration` and `thumbnail_url`.

### Finding a public group

`GET /api/community/public-groups/search?q=aswan&limit=20&offset=0` reads
every public group's name and description, ignoring case, and answers:

```json
{"status": "success", "query": "aswan", "total": 7, "offset": 0, "limit": 20,
 "count": 2, "has_more": true, "next_offset": 2, "groups": [...]}
```

A name match sorts before a description match, then the group with more
members. An empty `q` is the whole public directory. `limit` is capped at 50.
A crawl is `offset` = `next_offset` until `has_more` is false; groups that
appear mid-crawl can shift a page, so a crawler keeps the `room_id`s it has
already seen.

### The banner above a group

An announcement is not a message and not a pin: it is one line that sits above
the conversation, so it can be changed without touching the history.

- `GET /api/community/room/<room_id>/announcement` - any member. Answers
  `{"announcement": {"text", "by", "at"} | null, "can_announce": bool}`.
- `POST` the same route with `{"text": "Trip moved to Friday."}` - the same
  right as pinning (`pin_messages`), 500 characters. An empty `text` clears it.
- `DELETE` the same route - clears it.

`announcement` also rides on `GET /api/community/room/<room_id>`,
`GET /api/community/rooms`, `GET /api/community/groups/<room_id>` and the
public group list and search, so a page that already has the group has the
banner.

## Copies of the data

There is no scheduled copy and nothing is stored on the server. `GET
/api/admin/backup/export` builds one gzipped file from the current rows and
streams it to whoever pressed the download button; the file is never written
to the database, so there is nothing to keep, count or delete.

## Premium

The server is the paywall. The page reads `code` and explains it; it never
decides who is Premium. One refusal shape, for every gated feature:

```json
{"status": "error", "code": "premium_required", "feature": "saved_plans", "limit": 3, "message": "This is part of Premium."}
```

`403`. The four features and their two sets of numbers:

| `feature` | Free | Premium | Where it is counted |
| --- | --- | --- | --- |
| `saved_plans` | 3 plans | no cap | rows in `community_plans` for the caller, `POST /api/plans` |
| `plan_days` | 5 days | 14 days | `request.days` on `POST /api/plans` and `PUT /api/plans/<plan_id>` |
| `assistant_messages` | 20 a day | no cap | `premium_usage`, counted on `POST /api/ai/chat` |
| `stories` | 1 a day | 3 a day | `premium_usage`, counted on `POST /api/community/posts` with `kind: "story"` |

Two refusals are not upgrade prompts, because there is nothing above them:

- `403 {"code": "limit_reached", "feature": "plan_days", "limit": 14}` - a
  Premium account asking for a longer trip than the plan builds.
- `429 {"code": "daily_limit", "feature": "stories", "limit": 3}` - a Premium
  account that has spent today's stories.

`POST /api/ai/chat` stays open to a visitor with no account; the daily count
belongs to the account when a token is present.

Emergency numbers, visa notes and every other piece of safety information stay
free: nothing on those routes asks for a tier.

`GET /api/premium` answers the caller's own tier, the limits that apply and
what has been used today, so the profile page and the planner can show the
line before someone hits it.

The grant is an admin surface, because there is no payment provider yet:

- `POST /api/admin/users/<user_id>/premium` with
  `{"reason": "...", "days": 30}`. `reason` is required and kept; `days` is
  optional, and leaving it out grants Premium with no end date. Writes
  `users.tier`, `tier_since`, `tier_source: "manual"`, `tier_ends_at`, and one
  `premium_grants` row naming the admin, the reason and the end date.
- `POST /api/admin/users/<user_id>/premium/revoke` with `{"reason": "..."}`,
  which sets the account back to `free` and records the revocation the same
  way.

An expired `tier_ends_at` reads as `free` everywhere the tier is checked, so a
grant that ran out needs no cron to stop working.
