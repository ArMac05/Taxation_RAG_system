import json
import logging
import os
import re
import threading
import time
from collections import defaultdict, deque
from collections.abc import Iterator

import anthropic
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from ask import (
    MAX_ANSWER_CHARS,
    MAX_MESSAGES,
    MAX_QUESTION_CHARS,
    TOP_k,
    AskResponse,
    ChatMessage,
    ask,
    chat,
    chat_stream,
    prepare,
)

log = logging.getLogger("api")

app = FastAPI(title="Tax Rag API")

origins:list[str] = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Rate limit: per client IP, in memory (decision 4 in docs/plan.md)
# ---------------------------------------------------------------------------

RATE_LIMITS:tuple[tuple[int, int], ...] = (
    (10, 60),           # 10 messages a minute
    (100, 24 * 3600),   # 100 messages a day
)


class RateLimiter:
    """
    Sliding-window limits per client. State lives in this process, so it resets on
    restart and isn't shared between several server processes; that's enough for one
    container. Behind a proxy or load balancer every request can appear to come from
    the proxy's IP: run uvicorn with --proxy-headers (and --forwarded-allow-ips) so
    request.client.host is the visitor's address.
    """

    def __init__(self, limits:tuple[tuple[int, int], ...]) -> None:
        self.limits = limits
        self.longest:int = max(window for _, window in limits)
        self.hits:dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, client:str) -> int | None:
        """Record a request; return seconds to wait if over a limit, else None."""
        now:float = time.monotonic()
        with self.lock:
            hits = self.hits[client]
            while hits and now - hits[0] > self.longest:
                hits.popleft()
            for limit, window in self.limits:
                recent = [t for t in hits if now - t < window]
                if len(recent) >= limit:
                    return int(window - (now - recent[0])) + 1
            hits.append(now)
            return None


limiter = RateLimiter(RATE_LIMITS)


def rate_limit(request:Request) -> None:
    client:str = request.client.host if request.client else "unknown"
    retry_after = limiter.check(client)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many messages. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------

CHUNK_ID = re.compile(r"[a-z0-9-]{1,20}-\d{4}")


class AskRequest(BaseModel):
    question:str = Field(min_length=3, max_length=MAX_QUESTION_CHARS)


class ChatRequest(BaseModel):
    """
    The whole conversation, ending with the new question. The browser stores
    conversations, so everything here is checked rather than trusted.
    """
    # The new question can be at most message 19: its answer is message 20
    messages:list[ChatMessage] = Field(min_length=1, max_length=MAX_MESSAGES - 1)

    @field_validator("messages")
    @classmethod
    def check_conversation(cls, messages:list[ChatMessage]) -> list[ChatMessage]:
        for i, m in enumerate(messages):
            expected = "user" if i % 2 == 0 else "assistant"
            if m.role != expected:
                raise ValueError("messages must alternate user, assistant, user, ...")
            if m.role == "user":
                if not 3 <= len(m.content.strip()) <= MAX_QUESTION_CHARS:
                    raise ValueError(f"questions must be 3 to {MAX_QUESTION_CHARS} characters")
                if len(m.source_ids) > TOP_k or not all(CHUNK_ID.fullmatch(s) for s in m.source_ids):
                    raise ValueError("invalid source_ids")
            else:
                if not m.content.strip() or len(m.content) > MAX_ANSWER_CHARS:
                    raise ValueError(f"answers must be 1 to {MAX_ANSWER_CHARS} characters")
                if m.source_ids:
                    raise ValueError("only questions have source_ids")
        if messages[-1].role != "user":
            raise ValueError("the last message must be a question")
        return messages


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/chat", response_model=AskResponse, dependencies=[Depends(rate_limit)])
def chat_endpoint(req:ChatRequest) -> AskResponse:
    try:
        return chat(req.messages)
    except anthropic.APIError as exc:
        raise HTTPException(status_code=502, detail="LLM request failed") from exc


def server_sent_events(events) -> Iterator[str]:
    """
    Format (event, data) pairs as server-sent events. An error partway through
    becomes an "error" event: the HTTP status (200) has already been sent.
    """
    try:
        for event, data in events:
            yield f"event: {event}\ndata: {json.dumps(data)}\n\n"
    except anthropic.APIError:
        log.exception("Claude request failed while streaming")
        yield 'event: error\ndata: {"message": "LLM request failed"}\n\n'
    except Exception:
        log.exception("Streaming failed")
        yield 'event: error\ndata: {"message": "Something went wrong"}\n\n'


@app.post("/chat/stream", dependencies=[Depends(rate_limit)])
def chat_stream_endpoint(req:ChatRequest) -> StreamingResponse:
    """
    Like /chat, but streams the answer as server-sent events:
      event: sources  data: [ ...sources... ]      first, before Claude starts writing
      event: text     data: "..."                  each piece of the answer
      event: done     data: {"answer": "..."}      the complete answer; replaces the
                                                   streamed text
      event: error    data: {"message": "..."}     if the answer fails partway
    Checks, the rate limit and the search run before streaming starts, so their
    failures still return a normal status code.
    """
    sources, request = prepare(req.messages)
    return StreamingResponse(
        server_sent_events(chat_stream(sources, request)),
        media_type="text/event-stream",
        # Don't let proxies hold the stream back or cache it
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/ask", response_model=AskResponse, dependencies=[Depends(rate_limit)])
def ask_endpoint(req:AskRequest) -> AskResponse:
    """Single question. Kept for scripts; the frontend uses /chat."""
    try:
        return ask(req.question)
    except anthropic.APIError as exc:
        raise HTTPException(status_code=502, detail="LLM request failed") from exc
