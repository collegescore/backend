import os
from typing import Any, Dict

import requests
from dotenv import load_dotenv
from fastapi import Depends, Header, HTTPException
from jose import jwt

from app.models.admin_model import AdminModel

load_dotenv()

# This is the "Discovery URL" or "JWKS URL" from your Supabase Dashboard
JWKS_URL = os.getenv("SUPABASE_DISCOVERY_URL")


def get_current_claims(authorization: str = Header(None)) -> Dict[str, Any]:
    """What Supabase says about the signed-in person, e.g. "sub" (ID) and "email"."""
    if JWKS_URL is None:
        print("CRITICAL: SUPABASE_DISCOVERY_URL is not set")
        raise HTTPException(status_code=500, detail="Auth configuration error")

    # Check this before asking Supabase for its keys, so that it costs nothing
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")

    token = authorization.split(" ")[1]

    try:
        # 1. Fetch the keys from Supabase (Discovery URL)
        jwks = requests.get(JWKS_URL, timeout=5).json()

        # 2. Decode using the JWKS
        # The library automatically matches the 'kid' (Key ID) for you
        payload = jwt.decode(
            token,
            jwks,
            algorithms=[
                "ES256"
            ],  # Supabase uses alg ES256 for JWTs in our project settings
            audience="authenticated",
        )
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Auth failed: {str(e)}")

    # Every route relies on the ID
    if not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Auth failed: no user ID")
    return payload


def get_current_user_id(claims: Dict[str, Any] = Depends(get_current_claims)):
    return claims.get("sub")


def get_current_admin_id(user_id: str = Depends(get_current_user_id)) -> str:
    """The signed-in person's ID, if they are an administrator"""
    if not user_id or not AdminModel().is_admin(user_id):
        raise HTTPException(status_code=403, detail="Administrators only")
    return user_id
