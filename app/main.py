
from fastapi import FastAPI

app = FastAPI(
    title="LocalVoice API",
    description="Voice-first neighbourhood commerce platform",
    version="0.1.0"
)

@app.get("/")
def read_root():
    return {
        "application": "LocalVoice",
        "message": "Welcome to LocalVoice!",
        "status": "running"
    }

@app.get("/health")
def health_check():
    return {"status": "healthy"}
