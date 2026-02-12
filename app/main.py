from fastapi import FastAPI, HTTPException
from app.db import get_supabase
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from app.routes import reviews, emails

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
        # Add production origin here
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routes
app.include_router(reviews.router, prefix="/v0", tags=["Reviews"])
app.include_router(emails.router, prefix="/v0", tags=["Emails"])


@app.get("/")
def home():
    # return the message expected by tests
    return {"message": "Hello from FastAPI backend!"}


@app.get("/colleges")
async def get_colleges():
    try:
        response = (
            supabase.table("colleges")
            .select("*")
            .eq("name", "University of Washington-Seattle Campus")
            .execute()
        )
        return {"data": response.data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
