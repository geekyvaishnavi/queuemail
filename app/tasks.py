import os
from datetime import datetime, timezone

from app.celery_app import celery
from app.database import SessionLocal
from app import models
from sqlalchemy import select


import smtplib
from email.message import EmailMessage
from app.config import settings

# Load-test flag: when FAKE_SEND=1, skip the real SMTP call so a benchmark can
# measure the queue/worker/DB pipeline without a live provider. Off by default.
FAKE_SEND = os.getenv("FAKE_SEND") == "1"


@celery.task(bind=True, max_retries=3, rate_limit="600/m")
def send_email(self, email_id: int):
    db = SessionLocal()
    try:
        email = db.get(models.Email, email_id)
        if email is None:
            return
        if email.status == "sent":
            return email_id          
        email.status = "sending"
        email.attempts += 1
        db.commit()
        try:
            msg = EmailMessage()
            msg["From"] = settings.smtp_from
            msg["To"] = email.to_email
            msg["Subject"] = email.subject
            msg.set_content(email.body)

            if not FAKE_SEND:
                with smtplib.SMTP(settings.smtp_host, settings.smtp_port) as server:
                    server.starttls()
                    server.login(settings.smtp_user, settings.smtp_password)
                    server.send_message(msg)
            print(f"Sending to {email.to_email}: {email.subject}")
            email.status = "sent"
            email.error = None         
            email.sent_at = datetime.now(timezone.utc) 
            db.commit()
            return email_id
        except Exception as exc:
            email.error = str(exc)
            if self.request.retries >= self.max_retries:
                email.status = "failed"      
                db.commit()
                return email_id
            db.commit()
            raise self.retry(exc=exc, countdown=2 ** self.request.retries)


    finally:
        db.close()

@celery.task
def dispatch_outbox():
    """Poll the DB for emails not yet handed to the queue, and queue them.
    Runs on a schedule; guarantees no email is lost between save and send."""
    db = SessionLocal()
    try:
        pending = db.scalars(
            select(models.Email)
            .where(models.Email.dispatched == False)  
            .where(models.Email.status == "queued")
            .limit(100)
        ).all()
        for email in pending:
            send_email.delay(email.id)
            email.dispatched = True     
        db.commit()
        return len(pending)
    finally:
        db.close()
