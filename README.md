# QueueMail

A small but production-shaped email delivery service. Submit an email — or a
personalized bulk campaign — over a REST API, and a background worker sends it
reliably: with retries, dead-lettering, idempotency, and durable queueing that
survives crashes.

Built to demonstrate the engineering *around* sending email — the part that's
actually hard — not just the SMTP call.

## Architecture

```mermaid
flowchart LR
    Client -->|POST /emails, /campaigns| API[FastAPI]
    API -->|write row| DB[(Postgres)]
    Beat[Celery Beat<br/>outbox dispatcher] -->|poll un-dispatched| DB
    Beat -->|enqueue| Redis[(Redis broker)]
    Redis -->|deliver task| Worker[Celery Worker]
    Worker -->|SMTP| Provider[SMTP<br/>Mailtrap / Gmail]
    Worker -->|update status| DB
    Flower[Flower dashboard] -.->|monitors| Redis
```

The API never talks to the queue directly. It only writes to the database; a
scheduled dispatcher moves work onto the queue. This is the **transactional
outbox pattern** — see [Design decisions](#design-decisions).

## Quick start

```bash
git clone <repo> && cd queuemail
cp .env.example .env        # then fill in your Mailtrap (or Gmail) SMTP creds
docker compose up --build
```

Postgres, Redis, database migrations, the API, the worker, and Flower all come
up together.

- API + interactive docs: http://localhost:8000/docs
- Flower (queue dashboard): http://localhost:5555

### Send one email

```bash
curl -X POST localhost:8000/emails -H 'Content-Type: application/json' \
  -d '{"to_email":"you@example.com","subject":"hello","body":"first email"}'
```

Pass an `Idempotency-Key` header to make the request safe to retry — the same
key always returns the original email instead of sending a duplicate.

### Send a personalized bulk campaign

```bash
curl -X POST localhost:8000/campaigns -H 'Content-Type: application/json' -d '{
  "subject": "Hi {{ name }}",
  "body": "Your plan is {{ plan }}.",
  "recipients": [
    {"to_email":"asha@example.com","variables":{"name":"Asha","plan":"Pro"}},
    {"to_email":"ben@example.com","variables":{"name":"Ben","plan":"Free"}}
  ]
}'
```

One template fans out into N personalized emails, each sent through the same
reliable pipeline.

## API

| Method | Path | Purpose |
|--------|------|---------|
| `GET`  | `/health` | Liveness check |
| `POST` | `/emails` | Queue a single email (optional `Idempotency-Key` header) |
| `GET`  | `/emails/{id}` | Fetch one email and its status |
| `GET`  | `/emails?status=&limit=&offset=` | List / filter emails |
| `POST` | `/campaigns` | Queue a templated bulk send |

Full interactive documentation is auto-generated at `/docs`.

## Design decisions

**Why a queue instead of sending in the request?**
SMTP is slow and unreliable. Sending inline would make the API slow and couple
its uptime to the mail provider's. Queueing keeps the API fast and lets sending
retry independently.

**Transactional outbox — why the API doesn't enqueue directly.**
Writing to the DB and publishing to Redis are two separate systems. If the
process crashed *between* "row saved" and "job queued", the email would be
silently lost. Instead, the API only writes the row; a scheduled dispatcher
(`dispatch_outbox`) polls for un-dispatched rows and enqueues them. Because the
email and its dispatch state live in the same database, they can't diverge —
**no email is lost**, even if the app crashes right after saving.

**Idempotency keys — no duplicate sends.**
`POST /emails` accepts an `Idempotency-Key` header. A repeated request with the
same key returns the original email, enforced by a unique DB constraint (so it
holds even under a race). The worker also skips any email already marked `sent`,
guarding against double-delivery on retry.

**Retries with exponential backoff + dead-lettering.**
Failed sends retry up to 3 times with 1s / 2s / 4s backoff, so a struggling SMTP
server isn't hammered. After the final failure the email is marked `failed`
rather than lost — a dead-letter state you can inspect and re-drive.

**Sandboxed template rendering — SSTI protection.**
Campaign templates are user-supplied and rendered with Jinja. Plain Jinja would
allow server-side template injection (arbitrary code execution). Rendering runs
in a `SandboxedEnvironment`, which blocks access to Python internals.

**Rate limiting — protecting the provider.**
The send task is rate-limited because real providers (Gmail, SES) throttle
senders. The limit is a per-provider config knob, not a hard rule.

**Postgres + Alembic — why not SQLite.**
The API and worker run as separate containers, so they need a shared,
network-accessible source of truth — SQLite's single-file model can't do that
across containers. Alembic gives versioned, reversible schema migrations instead
of recreating the database on every change.

## Observability

- **Flower** (`:5555`) — live queue depth, task success/failure/retry rates.
- **Swagger UI** (`/docs`) — interactive API; no separate frontend needed.
- Every email's lifecycle (`queued → sending → sent` / `failed`, plus attempts
  and last error) is queryable via `GET /emails`.

## Configuration

Copy `.env.example` to `.env` and set your SMTP credentials. Key variables:

| Variable | Purpose |
|----------|---------|
| `SMTP_HOST` / `SMTP_PORT` | Mail server (Mailtrap sandbox by default) |
| `SMTP_USER` / `SMTP_PASSWORD` | SMTP auth |
| `SMTP_FROM` | From address |
| `DATABASE_URL` | Postgres connection (set automatically in Docker) |
| `CELERY_BROKER_URL` | Redis connection (set automatically in Docker) |

## Tech stack

FastAPI · Celery · Redis · Postgres · SQLAlchemy 2.0 · Alembic · Pydantic v2 ·
Jinja2 · Flower · Docker Compose

## Local development (without Docker)

Requires local Postgres and Redis. Then, in separate terminals:

```bash
alembic upgrade head                          # apply migrations
uvicorn app.main:app --reload                 # API
celery -A app.celery_app worker -B -l info    # worker + outbox scheduler
celery -A app.celery_app flower               # dashboard (optional)
```

## Notes & next steps

- **Beat runs embedded in the worker** (`-B`). For horizontal scaling, run Beat
  as its own process so multiple workers don't each dispatch the outbox.
- Swap the Mailtrap sandbox for real delivery (e.g. Gmail with an App Password)
  by changing the `SMTP_*` values in `.env`.
