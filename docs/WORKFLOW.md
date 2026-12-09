# How this was built (spec sections 20 and 21)

## The phases, in the order the spec asks for

| Spec phase | What it became | Where to check it |
| --- | --- | --- |
| 1. Existing project audit | the AI assistant, tourism dataset, planner and their routes were read first and left alone | `docs/API.md` (AI and chat routes), `tests/test_ai.py` |
| 2. Architecture and hosting decision | Flask + MongoDB on Vercel, static site on MonsterASP, all free tiers | `docs/DEPLOYMENT.md` |
| 3. Database and authentication | the community's own collections, the site's existing session token reused | `docs/DATABASE.md`, `tests/test_security.py`, `tests/test_logout.py` |
| 4. Profiles and social relationships | profiles, follows, travel buddies, blocks | `tests/test_profile.py`, `tests/test_friends.py`, `tests/test_chat_rules_blocks.py` |
| 5. Posts, feeds, comments, reactions | the feed, comments, reactions, reposts, saved posts | `tests/test_forum.py`, `tests/test_social.py`, `tests/test_reactions.py`, `tests/test_reposts.py` |
| 6. Stories and media | stories, highlights, uploads, GridFS delivery | `tests/test_upload_kinds.py`, `tests/test_account_uploads.py`, `tests/test_performance.py` |
| 7. Groups and communities | private and public groups, membership rules, closing a group | `tests/test_groups.py`, `tests/test_room_kinds.py` |
| 8. Messaging and notifications | direct and group chat, support threads, notifications with preferences | `tests/test_chat_whatsapp.py`, `tests/test_notifications.py`, `tests/test_support_rooms.py` |
| 9. Competitions, games and rewards | contests and entries, games, quiz, points, leaderboard | `tests/test_contests.py`, `tests/test_games.py`, `tests/test_quiz.py`, `tests/test_leaderboard.py` |
| 10. AI assistant and bots | the community assistant with provider rotation, personal bots | `tests/test_community_ai.py`, `tests/test_ai_rotation.py` |
| 11. Admin dashboard and moderation | the admin desk, safety queues, appeals, verification | `tests/test_admin_desk.py`, `tests/test_safety.py`, `tests/test_admin_dashboard.py` |
| 12. Security and performance testing | the security suite, the hardening suite, the performance suite | `tests/test_security.py`, `tests/test_hardening.py`, `tests/test_performance.py` |
| 13. Deployment and final integration | the stage packages, the daily backup, the live checks | `docs/DEPLOYMENT.md`, `docs/TESTING.md` |

## Git

Work is committed in focused commits with a sentence that says what changed and
why, on top of a green test run. 116 commits so far. New work starts on a
feature branch and is merged into `main` once the suite passes; `main` is the
branch Vercel deploys.

## Secrets and production configuration

- Secrets live in the hosting dashboard, never in the repository. `.env` is in
  `.gitignore` and is not tracked.
- `vercel.json` carries routes and headers only: no cron, no schedule.
- Every tracked text file is scanned for a Mongo URI with credentials, a Google
  API key, an OpenAI key, a Brevo key or a private key: 76 files, no real hit.
  The three matches are the placeholder `mongodb+srv://...` in a usage string and
  a fake URI inside the test that guards this rule.
- `tests/test_workflow.py` keeps that true: it fails if a secret-shaped string,
  a tracked `.env`, or a secret in `vercel.json` appears.

## Section 21: continuing without blocking

- Nothing paid was bought, no plan was upgraded, no credits were used.
- When a key or a service was missing, everything that did not need it was built
  first (the AI layer has a fallback chain and a written test for a spent quota).
- Passwords and codes are never asked for in chat; sign-in happens in the browser
  with the user's own saved login.
- Nothing is called working before it is tested: `docs/TESTING.md` lists what a
  green suite does not prove, and live checks are recorded separately.
