from pydantic import BaseModel


class EmailPayload(BaseModel):
    email: str
