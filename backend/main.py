import sys
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(
    title="Chromaflow Audio Engine",
    description="Backend audio analysis service for Chromaflow browser extension",
    version="0.1.0",
)

# Enable CORS for communication with Chromium extensions
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check() -> dict:
    """Health check endpoint to verify backend availability."""
    return {"status": "ok", "service": "chromaflow-backend"}


if __name__ == "__main__":
    import uvicorn

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
