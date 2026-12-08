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

## Partial

- Super admin is not a separate role; admins and moderators are the two levels.
- Badges exist as points and levels, not as a badge catalogue with awards.
- Group creation has no approval queue; a moderator can close a group instead.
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
