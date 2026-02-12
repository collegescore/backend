from fastapi import APIRouter, HTTPException, status

router = APIRouter()

@router.post("/emails")
async def add_email(email: str):
    # Add logic to handle adding the email
    return {"message": "Email added successfully"}