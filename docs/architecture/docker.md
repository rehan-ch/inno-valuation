# Docker images

Two images, built per environment and run by the host. Phase 8, P8.04.

## Build

```bash
# The backend image is built from the repository root: it carries the method's question set.
docker build -f backend/Dockerfile -t innovaluation-backend .

# The website image carries the API's address, written into its pages and its content policy.
# Deployed, that is the website's own address (see "One address" below).
docker build -t innovaluation-web --build-arg NEXT_PUBLIC_API_BASE_URL=https://app.example.com frontend
```

The website build refuses to start without `NEXT_PUBLIC_API_BASE_URL`. Build one website image per environment (staging, live); the backend image is the same everywhere.

## One address for the website and the API

A deployed site serves both from one host: the proxy in front sends paths under `/api/` to the API and everything else to the website, and `NEXT_PUBLIC_API_BASE_URL` and `FRONTEND_ORIGIN` are both that address (for example `https://app.example.com`). The reason is the session's cookies: deployed, they carry the `__Host-` prefix, so a browser gives them only to the exact host that set them, and the website's pages read the request token (`__Host-csrf_token`) from one of them. With the API on a host of its own (`api.example.com`) the pages could not read it, and every request that changes something would be refused. The website has no paths of its own under `/api/`.

The backend build ends with `python -m app.selfcheck`, run as the container's user: the question set loads with the 12 dimensions in book order, 60 questions, and the bands and levels where the spec puts them, and every version found is listed; every AI touchpoint has its settings, price, prompt and every file the prompt includes; WeasyPrint draws a page with the report's fonts. An image missing any of these fails to build.

## Run

One backend image, three commands:

| Process | Command | Health check |
|---|---|---|
| Database updates, once per release, before the others start | `alembic upgrade head` | none (disable the image's) |
| API | the image's default (uvicorn on `$PORT`, 8000) | built in: `GET /api/v1/health` |
| Background worker | `celery -A app.jobs.celery_app worker --loglevel=info` | `celery -A app.jobs.celery_app inspect ping -d celery@$HOSTNAME` |

The website image runs `node server.js` on `$PORT` (3000); its health check is `GET /health`.

`GET /api/v1/health` answers 200 whenever the API process runs. To ask from outside whether the API has its database and its queue, use `GET /api/v1/health/ready` (503 when either is away); see `hosting.md`, "Watching the site from outside".

Both images run as a non-root user. Deployed, the backend writes report files to the S3 bucket named by `FILE_STORAGE_BUCKET` and nothing to its own disk; without a bucket (local work only) it writes to `/srv/files` (`FILE_STORAGE_DIR`).

## Settings the host provides

Backend (every process):

| Variable | Notes |
|---|---|
| `ENVIRONMENT` | `staging` or `production`. Both refuse a weak `SECRET_KEY`, a `FRONTEND_ORIGIN` that is not https and a missing `FILE_STORAGE_BUCKET`. |
| `DATABASE_URL` | `postgresql+psycopg://...` |
| `REDIS_URL` | Celery broker and result store |
| `SECRET_KEY` | at least 32 random characters |
| `FRONTEND_ORIGIN` | the website's https address, which is also the API's (see "One address" above); the only origin CORS allows |
| `RESEND_API_KEY`, `EMAIL_FROM` | without the key no email is sent, and the API logs an error at start |
| `ANTHROPIC_API_KEY` | without it the AI features are hidden |
| `AI_DAILY_SPEND_LIMIT_USD` | optional, default 100: the platform-wide daily AI spending cap; at it AI requests pause and an error is logged |
| `FILE_STORAGE_BUCKET` | the S3 bucket for report files. The API and the worker both need it; the containers' role gives access (put, get and delete on the bucket's objects), so no AWS key is set. The region is `AWS_DEFAULT_REGION`. |
| `FORWARDED_ALLOW_IPS` | API only, and the API refuses to start deployed without it: the addresses or network of the proxy in front of it (the network the proxy's container is on, or behind an AWS load balancer the VPC's address range), so the sign-in limit sees each visitor's own address. `*` or a network that covers every address is refused: it would let a visitor choose the address they are counted under. |

Already set in the image: `INNO_QUESTION_SET_PATH`, `FILE_STORAGE_DIR`, `PORT`.

## Report files

Report files live in one private S3 bucket (`app/core/storage.py`). Nothing outside the app reads it: a download goes through the API, which checks who is asking first, and the app never hands out an S3 address. The bucket itself must block all public access and encrypt what it holds (S3's default), and should keep earlier versions of a file, so a file deleted by mistake can be brought back.

## The live setup

How the two images run live (one server, the proxy, the database, releases, backups and restore) is in `hosting.md`; the files are in `deploy/`.

## Try the images on this machine

`docker-compose.images.yml` runs both images with their own database and Redis, on ports 8010 (API) and 3010 (website):

```bash
docker build -f backend/Dockerfile -t innovaluation-backend .
docker build -t innovaluation-web --build-arg NEXT_PUBLIC_API_BASE_URL=http://localhost:8010 frontend
docker compose -f docker-compose.images.yml -p innovaluation-images up -d --wait
docker compose -f docker-compose.images.yml -p innovaluation-images down -v   # afterwards
```

It runs as `development` because it is plain http on localhost; the images are the same.
