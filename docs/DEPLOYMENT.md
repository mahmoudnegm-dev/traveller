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

Secrets live in the hosting dashboard, never in the repository.

## No scheduled jobs

Nothing runs on a timer. `vercel.json` registers no cron, and the app carries
no route a scheduler could call. A copy of the data is only ever built when an
owner presses the download button in the admin panel (Safety tab), and that
file goes straight to the browser: it is never stored on the server.

## Front-end releases

Each stage ships as one zip with `MANIFEST.txt` (sha256, bytes, path per file,
one line each), `REMOVE.txt` (files the host must delete) and `PACKAGE.txt`
(stage, build time, counts). Upload the files, then delete everything in
`REMOVE.txt` so no old bundle stays reachable.
