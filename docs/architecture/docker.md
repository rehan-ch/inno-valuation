# Docker images

Two images, built per environment and run by the host. Phase 8, P8.04.

## Build

```bash
# The backend image is built from the repository root: it carries the method's question set.
docker build -f backend/Dockerfile -t innovaluation-backend .

# The website image carries the API's address, written into its pages and its content policy.
docker build -t innovaluation-web --build-arg NEXT_PUBLIC_API_BASE_URL=https://api.example.com frontend
```

The website build refuses to start without `NEXT_PUBLIC_API_BASE_URL`. Build one website image per environment (staging, live); the backend image is the same everywhere.

The backend build ends with `python -m app.selfcheck`, run as the container's user: the question set loads with the 12 dimensions in book order, 60 questions, and the bands and levels where the spec puts them, and every version found is listed; every AI touchpoint has its settings, price, prompt and every file the prompt includes; WeasyPrint draws a page with the report's fonts. An image missing any of these fails to build.

## Run

One backend image, three commands:

| Process | Command | Health check |
|---|---|---|
| Database updates, once per release, before the others start | `alembic upgrade head` | none (disable the image's) |
| API | the image's default (uvicorn on `$PORT`, 8000) | built in: `GET /api/v1/health` |
| Background worker | `celery -A app.jobs.celery_app worker --loglevel=info` | `celery -A app.jobs.celery_app inspect ping -d celery@$HOSTNAME` |

The website image runs `node server.js` on `$PORT` (3000); its health check is `GET /health`.

Both images run as a non-root user. The backend writes only to `/srv/files` (`FILE_STORAGE_DIR`).

## Settings the host provides

Backend (every process):

| Variable | Notes |
|---|---|
| `ENVIRONMENT` | `staging` or `production`. Both refuse a weak `SECRET_KEY` and a `FRONTEND_ORIGIN` that is not https. |
| `DATABASE_URL` | `postgresql+psycopg://...` |
| `REDIS_URL` | Celery broker and result store |
| `SECRET_KEY` | at least 32 random characters |
| `FRONTEND_ORIGIN` | the website's https address; the only origin CORS allows |
| `RESEND_API_KEY`, `EMAIL_FROM` | without the key no email is sent, and the API logs an error at start |
| `ANTHROPIC_API_KEY` | without it the AI features are hidden |
| `AI_DAILY_SPEND_LIMIT_USD` | optional, default 100: the platform-wide daily AI spending cap; at it AI requests pause and an error is logged |
| `FORWARDED_ALLOW_IPS` | API only: the address of the host's proxy, so the sign-in limit sees each visitor's own address |

Already set in the image: `INNO_QUESTION_SET_PATH`, `FILE_STORAGE_DIR`, `PORT`.

## Still open (with the hosting choice)

- Files: `/srv/files` is a folder inside the container. The API and the worker must share it, and it must outlive a release, so the host needs a shared volume or object storage (the storage interface is `app/core/storage.py`).
- HTTPS, the proxy in front of both images, backups, monitoring: P8.05.
- `FORWARDED_ALLOW_IPS` must name the load balancer's network (for AWS, the VPC's address range). Unset, every visitor shares the proxy's address and the sign-in limit refuses everyone after 30 requests in 15 minutes; `*` would trust whatever address a visitor sends.

## Try the images on this machine

`docker-compose.images.yml` runs both images with their own database and Redis, on ports 8010 (API) and 3010 (website):

```bash
docker build -f backend/Dockerfile -t innovaluation-backend .
docker build -t innovaluation-web --build-arg NEXT_PUBLIC_API_BASE_URL=http://localhost:8010 frontend
docker compose -f docker-compose.images.yml -p innovaluation-images up -d --wait
docker compose -f docker-compose.images.yml -p innovaluation-images down -v   # afterwards
```

It runs as `development` because it is plain http on localhost; the images are the same.
