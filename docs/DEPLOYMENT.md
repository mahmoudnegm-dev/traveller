# Deployment

| Piece | Where | Notes |
| --- | --- | --- |
| Backend | Vercel (Hobby), `traveller-kappa-beige.vercel.app` | `main.py` as one Python function, `vercel.json` |
| Frontend | MonsterASP static, `smart-ai.runasp.net` | the `dist/` folder from the site repo |
| Database | MongoDB Atlas M0 (free, 512 MB) | community data and GridFS media share the free tier |
| Mail | Brevo (transactional) and EmailJS fallback | free tiers |
| AI | free provider tiers with rotation | see `tests/test_ai_rotation.py` |

## Environment variables

| Name | What it does |
| --- | --- |
| `MONGO_URI` | Atlas connection string |
| `SECRET_KEY` | signs session tokens |
| `CRON_SECRET` | when set, the daily backup route only accepts `Authorization: Bearer <value>` |

Secrets live in the hosting dashboard, never in the repository.

## Scheduled backup

`vercel.json` registers one cron, `GET /api/cron/backup` at `0 3 * * *` UTC
(Hobby allows one run a day, anywhere inside the hour).

- With `CRON_SECRET` set, only the bearer Vercel sends gets through.
- Without it, only a request carrying `x-vercel-cron` is accepted; everything
  else is 401 and is written to the audit trail.
- One address gets at most ten calls an hour, then 429.
- One copy per day: a second call the same day answers `skipped`.
- Copies live in the `backups` collection in the same Atlas database. The
  newest 14 are kept. That is not an off-site copy: to get one off the
  database, an admin downloads it from `GET /api/admin/backups/<id>` or the
  Safety tab in the admin panel.

## Front-end releases

Each stage ships as one zip with `MANIFEST.txt` (sha256, bytes, path per file,
one line each), `REMOVE.txt` (files the host must delete) and `PACKAGE.txt`
(stage, build time, counts). Upload the files, then delete everything in
`REMOVE.txt` so no old bundle stays reachable.
