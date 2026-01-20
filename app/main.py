from fastapi import FastAPI, HTTPException
from app.db import get_supabase
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Initialize FastAPI
app = FastAPI()

# Initialize Supabase
supabase = get_supabase();
# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:300",  #local dev frontend port for Create React
        # Add production origin here
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def home():
    # return the message expected by tests
    return {"message": "Hello from FastAPI backend!"}

@app.get("/colleges")
async def get_colleges():
    try:
        response = supabase.table("colleges").select("*").eq("name", "University of Washington-Seattle Campus").execute()
        return {"data": response.data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))