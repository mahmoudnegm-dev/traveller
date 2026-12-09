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
staff, site settings), data retention, daily backup with admin download.

## Roles

Three levels, and the top one is a single account:

- `super_admin` (the owner) may do everything an admin may do, plus the actions
  nobody can undo: delete an account, remove a member from the community,
  change who holds a staff role, change the site settings, change the points
  rules, export or download a backup, and purge empty support threads. It is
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

## Partial

- Badges exist as points and levels, not as a badge catalogue with awards.
- Group creation passes staff review: a member's new group waits as `pending`
  until an admin approves it (`POST /api/admin/groups/<room_id>/review`), and
  the decision is audited and the creator notified.
- Real-time is polling, not websockets (a Hobby-plan constraint).
- Mobile layout is verified by hand, not by an automated test.

## Missing

- Hashtags and hashtag search.
- Off-site backup storage: copies live in the same Atlas database and leave it
  only when an admin downloads one.
- Push notifications (the app polls and shows in-page notices).

## Known limits of the free tier

- Atlas M0: 512 MB shared with media; the current data is about 46 KB and media
  about 100 bytes.
- Vercel Hobby: one cron run a day, no websockets, function time limits.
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

## Blocked, waiting on a decision

- Off-site backup. The daily copy lives in the same Atlas cluster as the data,
  so a lost cluster loses the copies with it. An off-site destination needs a
  paid or third-party account, which is the owner's call.
