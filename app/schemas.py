from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class EmailRequest(BaseModel):
    to_email: EmailStr
    subject: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1)



class EmailOut(BaseModel):
    id: int
    to_email: EmailStr
    subject: str
    status: str
    attempts: int
    error: str | None
    created_at: datetime

    model_config = {"from_attributes": True}



class Recipient(BaseModel):
    to_email: EmailStr
    variables: dict[str, str] = {}


class CampaignRequest(BaseModel):
    subject: str                       
    body: str                         
    recipients: list[Recipient] = Field(..., min_length=1, max_length=10000)
