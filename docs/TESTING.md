# Testing

Run everything:

    python3 -m pytest tests -q

The suite takes about two and a half minutes on one core (559 tests, 53 files).
Everything runs against `mongomock`, so no live database is touched.

## Section 19, bullet by bullet

| Spec bullet | Where it is tested |
| --- | --- |
| Registration | `security`, `profile`, `routes_smoke` |
| Login | `security`, `logout`, `routes_smoke` |
| Logout | `logout` |
| Email verification | `email_verification`, `verification`, `verification_reject` |
| Password reset | `recovery`, `security` |
| Unauthorized access | `security`, `hardening` |
| Role permissions | `security`, `admin_verification`, `admin_desk`, `admin_dashboard` |
| Follow and unfollow | `social`, `profile`, `reactions` |
| Posts | `forum`, `social`, `moderation`, `hardening` |
| Comments | `forum`, `moderation`, `notifications`, `social` |
| Reactions | `reactions`, `forum`, `social` |
| Reposts | `reposts` |
| Stories | `forum`, `admin_dashboard`, `retention` |
| Profiles | `profile`, `profile_fields`, `profile_card`, `profile_country_bio`, `default_avatar` |
| Feed pagination | `pagination`, `performance` |
| Groups | `groups`, `room_kinds`, `admin_dashboard`, `retention` |
| Membership | `groups`, `room_kinds`, `admin_dashboard` |
| Messaging | `chat_whatsapp`, `chat_groups_support`, `chat_rules_blocks`, `support_rooms` |
| Notifications | `notifications`, `retention`, `performance` |
| Competitions | `contests` |
| Games | `games`, `quiz`, `leaderboard` |
| Leaderboards | `leaderboard`, `games`, `quiz` |
| Tourism questions (AI) | `ai`, `ai_rotation`, `community_ai` |
| Bot creation | `community_ai`, `ai_rotation`, `moderation` |
| AI recommendations | `ai`, `community_ai` |
| Rate limits | `ai_rotation`, `security`, `hardening`, `performance` |
| Provider failures | `ai_rotation` (quota spent on a key, every key spent, a cut or malformed answer) |
| Safe fallback | `ai_rotation`, `ai` |
| Unauthorized API requests | `security`, `hardening` |
| Privilege escalation | `security`, `admin_verification`, `admin_delete_account` |
| Invalid uploads | `upload_kinds`, `account_uploads`, `security` |
| Spam | `moderation`, `safety`, `feedback_moderation` |
| Injection attempts | `security`, `hardening` |
| Privacy restrictions | `security`, `account_deletion`, `profile_card` |
| Cross-user data access | `security`, `chat_rules_blocks`, `hardening` |
| Feed loading | `performance` |
| Database query performance | `performance`, `admin_desk` (groups tab reads counts in one pass) |
| Pagination | `pagination`, `performance` |
| Media delivery | `performance`, `account_uploads`, `upload_kinds` |
| Concurrent requests | `performance` (eight readers at once) |
| Real-time messaging | `chat_whatsapp` (the app polls; the tests cover the read path it polls) |
| Mobile responsiveness | visual check only: the layout is verified in a browser at phone width, not by a unit test |

## What a green suite does not prove

- `mongomock` is not MongoDB. Operator shapes and index behaviour are checked in
  the code and in production, not by these tests.
- Timing assertions are smoke checks on a local machine, not load tests. A slow
  Atlas query would not show up here.
- Live checks are done separately against `traveller-kappa-beige.vercel.app` and
  `smart-ai.runasp.net`.
