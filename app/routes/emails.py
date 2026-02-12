from fastapi import APIRouter, HTTPException, status

from backend.app.services.email_service import EmailService

router = APIRouter()

@router.post("/emails")
async def add_email(email: str):
    # Add logic to handle adding the email
    try:
        result = EmailService.add_email(email)
        #return service susccess message
        return result
    
    except ValueError as e:
        #return service or model error message
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )

    

   