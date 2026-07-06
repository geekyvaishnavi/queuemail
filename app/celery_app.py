import os

from celery import Celery

# Env-driven so Docker can point at the "redis" service; defaults to localhost
# for running the worker directly on your machine.
BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")

celery = Celery(
    "queuemail",
    broker=BROKER_URL,
    backend=BROKER_URL,
    include=["app.tasks"],
)


celery.conf.beat_schedule = {
    "dispatch-outbox": {
        "task": "app.tasks.dispatch_outbox",
        "schedule": 2.0,
    }
}
