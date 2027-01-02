from fastapi import FastAPI, HTTPException
from app.db import get_supabase
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from app.routes import (
    admin,
    college_access,
    colleges,
    cron,
    emails,
    reviews,
    saved_colleges,
)

# Load environment variables
load_dotenv()

# Initialize FastAPI
app = FastAPI()

# Initialize Supabase
supabase = get_supabase()
# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",  # local dev frontend port for Create React
        "https://collegeally.org",  # production domain
        "https://www.collegeally.org",  # the www version
        "https://collegescore.org",  # legacy domain during redirect transition
        "https://www.collegescore.org",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routes
app.include_router(reviews.router, prefix="/v0", tags=["Reviews"])
app.include_router(emails.router, prefix="/v0", tags=["Emails"])
app.include_router(colleges.router, prefix="/v0", tags=["Colleges"])
app.include_router(admin.router, prefix="/v0", tags=["Admin"])
app.include_router(college_access.router, prefix="/v0", tags=["College access"])
app.include_router(saved_colleges.router, prefix="/v0", tags=["Saved colleges"])
app.include_router(cron.router, prefix="/v0")


@app.get("/")
def home():
    # return the message expected by tests
    return {"message": "Hello from FastAPI backend!"}
