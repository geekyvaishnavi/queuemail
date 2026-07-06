from fastapi import FastAPI, HTTPException, status, Depends, Header
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from jinja2.sandbox import SandboxedEnvironment

from app.database import get_db
from app import models          # MUST import so Email registers on Base
from app.schemas import EmailRequest, EmailOut, CampaignRequest




app = FastAPI()
_jinja = SandboxedEnvironment()



@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/emails", status_code=status.HTTP_201_CREATED)
def create_email(
    payload: EmailRequest,
    db: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None),
):
    # If we've already seen this key, return the original no duplicate send.
    if idempotency_key:
        existing = db.scalar(
            select(models.Email).where(
                models.Email.idempotency_key == idempotency_key
            )
        )
        if existing:
            return {"id": existing.id, "status": existing.status, "replayed": True}

    email = models.Email(
        to_email=payload.to_email,
        subject=payload.subject,
        body=payload.body,
        idempotency_key=idempotency_key,
    )
    db.add(email)
    try:
        db.commit()
    except IntegrityError:
        # Two requests with the same key raced; the other one won. Return it.
        db.rollback()
        existing = db.scalar(
            select(models.Email).where(
                models.Email.idempotency_key == idempotency_key
            )
        )
        return {"id": existing.id, "status": existing.status, "replayed": True}

    db.refresh(email)
    # send_email.delay(email.id)
    return {"id": email.id, "status": email.status}



@app.get("/emails/{email_id}", response_model=EmailOut)
def get_email(email_id: int, db: Session = Depends(get_db)):
    email = db.get(models.Email, email_id)
    if email is None:
        raise HTTPException(status_code=404, detail="Email not found")
    return email


@app.get("/emails", response_model=list[EmailOut])
def list_emails(
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    stmt = select(models.Email)
    if status is not None:
        stmt = stmt.where(models.Email.status == status)
    stmt = stmt.limit(limit).offset(offset)
    return db.scalars(stmt).all()


@app.post("/campaigns", status_code=status.HTTP_201_CREATED)
def create_campaign(payload: CampaignRequest, db: Session = Depends(get_db)):
    subject_tpl = _jinja.from_string(payload.subject)
    body_tpl = _jinja.from_string(payload.body)

    for r in payload.recipients:
        db.add(models.Email(
            to_email=r.to_email,
            subject=subject_tpl.render(**r.variables),
            body=body_tpl.render(**r.variables),
        ))
    db.commit()
    return {"queued": len(payload.recipients)}
