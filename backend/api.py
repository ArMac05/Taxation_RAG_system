import os

import anthropic
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from ask import AskResponse, ask

app = FastAPI(title="Tax Rag API")

origins:list[str] = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)

class AskRequest(BaseModel):
    question:str = Field(min_length=3, max_length=500)

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

@app.post("/ask", response_model=AskResponse)
def ask_endpoint(req:AskRequest) -> AskResponse:
    try:
        return ask(req.question)
    except anthropic.APIError as exc:
        raise HTTPException(status_code=502, detail="LLM request failed") from exc

