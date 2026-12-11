# What is built, what is partial, what is missing

Written against the community spec. "Tested" means an automated test covers the
backend behaviour and the screen was checked in a browser.

## Built and tested

Accounts and profiles, community rules gate, follows, posts with photos,
comments, reactions, reposts, saved posts, stories and highlights, private
groups with membership rules, direct and group messaging with reply/forward/pin,
notifications with per-kind preferences, competitions and entries, games (Egypt
quiz, guess the place), leaderboard and points, AI community help with provider
rotation and fallback, personal bots, safety desk (spam detection, security
events, appeals with a human decision), admin dashboard (verification, reports,
accounts, content, comments, points, stories, groups, games, contests, AI,
staff, site settings), data retention, and a manual one-file download of the
whole community from the admin panel.

## Second phase: the chat's own gaps

Built and tested in this pass (each has its own test file):

- Link previews: the card under a link is read by the server from the page's
  own tags, cached for a week, and never written by the sender. A private or
  loopback address is refused before anything is fetched.
  (`tests/test_link_previews.py`)
- Deleting a chat for one account: it leaves that account's list, history and
  badge, and nobody else's copy moves; a new message brings it back.
  (`tests/test_hidden_chats.py`)
- Reporting a whole group, with its name and size on the report an admin reads.
  (`tests/test_group_report.py`)
- A group's picture, stored, sniffed and served like every other upload, and
  shown everywhere the group is listed. (`tests/test_group_photo.py`)
- Delivery ticks: sent, delivered (every other member's app has it) and read,
  from one row per account per room. (`tests/test_delivery_status.py`)
- An old username still lands on the account that had it, and cannot be taken
  by anyone else. (`tests/test_username_alias.py`)
- Six per-group rules (who talks, adds, removes, edits, pins, deletes) and
  moderators who can add and remove members. (`tests/test_group_members_roles.py`)

## Third phase: files, the directory and the banner

Built and tested in this pass, on the same GridFS store, with no new provider
and no new key:

- Video, documents and voice notes: one file is 10 MB and one account holds
  25 MB. The bytes decide the type, and only pictures, PDFs, zips (a `.docx`,
  `.xlsx` or `.pptx`), the older Office container and the audio and video
  containers are accepted. A document is served as a download, never rendered
  in the chat's origin; a picture, a voice note and a video play in place and
  answer byte ranges so they can be seeked. (`tests/test_chat_media.py`)
- The thumbnail and the length come from the page, because the server has no
  converter: the picture is decoded, capped and sniffed, and the length is
  bounded at ten minutes. Neither is taken on the sender's word.
  (`tests/test_chat_media.py`)
- A file too big for one request body goes up in 3 MB pieces through an upload
  session, because Vercel refuses a body past 4.5 MB. A piece can be sent
  again, a gap stops the finish, and the session belongs to the account that
  opened it. (`tests/test_chat_media.py`)
- Searching public groups: every public group's name and description, ignoring
  case, a name match first, paged by offset so a caller can crawl the whole
  result instead of one capped list. (`tests/test_public_group_search.py`)
- A group's announcement: one line above the conversation, changed by whoever
  may pin, and carried on the room page, the chat list, the group response and
  the public directory. It is not a message and not a pin.
  (`tests/test_group_announcement.py`)

Still open on the chat:

- Nothing on the list this phase was given. What is left is frontend work: the
  pages that draw the thumbnail, read the length, upload in pieces and show the
  banner.

## Roles

Three levels, and the top one is a single account:

- `super_admin` (the owner) may do everything an admin may do, plus the actions
  nobody can undo: delete an account, remove a member from the community,
  change who holds a staff role, change the site settings, change the points
  rules, export a copy of the data, and purge empty support threads. It is
  named by `SUPER_ADMIN_USERNAMES` on the deployment (falling back to the name
  built into the code) and carried as `role: super_admin` on the account; a
  one-time backfill writes the role at the first request after a deploy.
- `admin` keeps the daily work: the accounts list, bans, verification and its
  queue, reports, content, comments, safety, groups, hashtags, badges, stories,
  contests and support replies. Every moved route answers `403` with
  `code: super_admin_required` for a plain admin, and the panel does not show
  those tabs to one.
- `moderator` acts on content and holds no panel powers beyond review.

Nobody can grant the owner role from the panel (`403 super_admin_locked`), and
the owner's own role cannot be changed there either.

## Premium tier

The wall is the server's, not the page's. A free account meets it at four
places, and every one of them answers the same thing:
`403 {"code": "premium_required", "feature": "...", "limit": N}`.

| Feature | Free | Premium |
| --- | --- | --- |
| Saved plans | 3 | no cap |
| Days in a plan | 5 | 14 |
| Assistant messages a day | 20 | no cap |
| Stories a day | 1 | 3 |

Two refusals are not upgrade prompts: a Premium account over the 14-day cap
is told `403 {"code": "limit_reached", "feature": "plan_days", "limit": 14}`,
and one that has spent its three stories is told `429 {"code": "daily_limit"}`.
There is nothing above Premium, so neither offers an upgrade.

There is no payment provider yet: an admin grants Premium with a reason and an
optional end date (`POST /api/admin/users/<user_id>/premium`), the grant is
recorded in `premium_grants`, and an expired grant reads as free everywhere
without a scheduled job. Emergency numbers, visa notes and every other piece
of safety information stay free, and no route asks for a tier to show them.

## Partial

- Badges exist as points and levels, not as a badge catalogue with awards.
- Group creation passes staff review: a member's new group waits as `pending`
  until an admin approves it (`POST /api/admin/groups/<room_id>/review`), and
  the decision is audited and the creator notified.
- Real-time is a short poll, not websockets: the chat asks for anything newer
  than the last message every five seconds with one call (two seconds until
  the storage pass; five cuts the call rate by 60 percent and still reads as
  immediate), the feed refreshes every ten seconds, and a tab in the
  background asks for nothing.
  A held request (`/api/community/messages/wait`, nine second hold) is built
  and tested but not the default: on Hobby the held request is billed for
  provisioned memory the whole time it waits, which costs more of the monthly
  allowance than the calls it saves. `CHAT_REALTIME` in `src/chat/ChatApp.jsx`
  switches between the two without touching anything else.
- Mobile layout is verified by hand, not by an automated test.

## Missing

- Hashtags and hashtag search.
- Automatic copies: there are none. The only copy is the one an owner
  downloads by hand, so nothing is kept on the server or off it.
- Push notifications (the app polls and shows in-page notices).

## Known limits of the free tier

- Atlas M0: 512 MB shared with media. A photo is shrunk in the browser to a
  few hundred KB before it is sent, and the server refuses anything over 2 MB,
  so a full cluster is now about 1,700 typical photos rather than about 50 at
  the old 10 MB cap.
- Vercel Hobby: no websockets, function time limits, a million function
  calls a month shared with every other project on the account.
- MonsterASP: static hosting only.


## Added since the first review

- Hashtags: a post keeps up to ten tags, extracted when it is written and again
  when it is edited, in any script. Trending (last 30 days), a tag page, and
  staff can switch a tag off or back on without touching what anybody wrote.
- Badges: a catalogue of eight, each earned by a count (posts, stories,
  comments, contests, wins, quiz answers, game rounds). The day is kept, a badge
  is never taken back when the count falls, the profile shows the earned ones
  with progress on the rest, and the admin panel counts holders per badge.
- Push notifications (Web Push, VAPID): a browser can subscribe, the server
  sends the kinds that concern one person, dead subscriptions are cleaned up,
  and with no keys set the site behaves exactly as before. Needs
  VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY and VAPID_SUBJECT in the environment.

- Storage guard: photos are resized in the browser (longest edge 1600px, JPEG
  quality 0.82) before upload, the server cap is 2 MB with a message that names
  the limit, and the analytics tab shows the owner a warning once the cluster
  passes 70 percent full. The number is returned only to the owner; a plain
  admin does not see it.

## Blocked, waiting on a decision

- Copies of the data. There is no automatic copy and no off-site copy: the
  owner downloads one by hand when he wants one, and nothing is stored. A lost
  cluster is a lost community, and that is his decision to carry.
