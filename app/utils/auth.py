import os
from typing import Optional
from fastapi import Header, HTTPException
from jose import jwt

# Get this from your Supabase Project Settings > API
SUPABASE_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET")

def get_current_user_id(authorization: Optional[str] = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid token")
    
    token = authorization.split(" ")[1]
    try:
        # Decode the token using the secret Supabase gave you
        payload = jwt.decode(
            token, 
            SUPABASE_JWT_SECRET, 
            algorithms=["HS256"], 
            options={"verify_aud": False}
        )
        return payload.get("sub") # 'sub' is the Supabase User UUID
    except Exception:
        raise HTTPException(status_code=401, detail="Could not validate credentials")