# Database

MongoDB (Atlas M0). The tourism dataset stays in its own store; the community keeps its own collections.

## Collections the code names

- `admin_audit`
- `ai_usage`
- `chat_history`
- `community_ai_usage`
- `community_appeals`
- `community_blocks`
- `community_bot_threads`
- `community_bots`
- `community_chat_flags`
- `community_chat_reports`
- `community_contest_entries`
- `community_contests`
- `community_follows`
- `community_friends`
- `community_game_questions`
- `community_game_rounds`
- `community_highlights`
- `community_messages`
- `community_notifications`
- `community_plans`
- `community_poll_votes`
- `community_post_comments`
- `community_posts`
- `community_presence`
- `community_quiz_answers`
- `community_reports`
- `community_saved_posts`
- `community_security_events`
- `community_spam_flags`
- `community_starred_messages`
- `community_typing`
- `community_upload_chunks`
- `community_upload_sessions`
- `premium_grants`
- `premium_usage`
- `custom_rooms`
- `feedbacks`
- `fs.files`
- `moderation_log`
- `password_resets`
- `settings`
- `users`
- `verification_grants`
- `verification_requests`

Count: 44 named collections, plus the GridFS buckets `fs.files` and `fs.chunks`.

## Indexes

42 `create_index` calls in `main.py`, made at startup.

| Index call |
| --- |
| `"username",` |
| `"email",` |
| `[` |
| `[` |
| `[` |
| `[` |
| `[("username", 1), ("msg_id", 1)],` |
| `"room_id",` |
| `"username",` |
| `"token_hash",` |
| `"expires_at",` |
| `[` |
| `[` |
| `"username"` |
| `"repost_key",` |
| `[("created_at", -1)]` |
| `[("contest_id", 1), ("username", 1)],` |
| `[("username", 1), ("game", 1), ("day", 1)],` |
| `[("game", 1), ("day", 1)]` |
| `[` |
| `"username"` |
| `[` |
| `"following"` |
| `[` |
| `"username"` |
| `[` |
| `[` |
| `[` |
| `"metadata.username"` |
| `"updated_at",` |
| `[("status", 1), ("created_at", -1)]` |
| `[("username", 1), ("created_at", -1)]` |
| `[("status", 1), ("created_at", -1)]` |
| `[("created_at", -1)]` |
| `[("target_id", 1)]` |
| `[("status", 1), ("created_at", -1)]` |
| `"created_at",` |
| `"created_at",` |
| `"expires_at",` |

## Retention

- Notifications: one year, by a TTL index.
- Security events: 180 days.
- Highlights and stories: `expires_at`.
- Copies of the data: none are kept. The download in the admin panel builds
  one file from the current rows and hands it to the browser; nothing is
  written to the database. The `backups` and `cron_calls` collections the old
  daily cron used are no longer written, and whatever it left behind is
  cleared once at the first request after the deploy that removed it.

## Consistency

Atlas M0 is a single-node replica set, so multi-document transactions are not available. Writes that must not half-happen use single-document atomic updates instead.
