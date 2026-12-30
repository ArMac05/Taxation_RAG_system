import json
import logging
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator
from typing import Any, Literal

import anthropic
import chromadb
from dotenv import load_dotenv
from pydantic import BaseModel
from config import (
    COLLECTION,
    KEYWORD_DB,
    KEYWORD_WEIGHT,
    MAX_SECTION_PASSAGES,
    QUERY_PREFIX,
    RRF_K,
    SEARCH_CANDIDATES,
    SECTION_TITLE_MATCH,
    MODEL_NAME
)
from embed import Embedder
from keywords import keyword_query
from prompts import REFUSAL_ANSWER, SEARCH_QUERY_PROMPT, SYSTEM_PROMPT

load_dotenv() # reads .env for API Key

TOP_k:int = 15
MAX_SOURCES:int = TOP_k + MAX_SECTION_PASSAGES   # a whole section can be added (see add_section)

# Writes search queries from the user's question (see write_search_queries)
QUERY_MODEL:str = "claude-haiku-5-5"
QUERY_TIMEOUT_S:float = 6.0    # then search with the user's own words only
MAX_QUERIES:int = 4

log = logging.getLogger("ask")

# How much Claude thinks before answering: low, medium or high. Lower starts sooner.
# Medium scored the same as high on unseen questions and starts about 3 seconds sooner;
# low gave a confident wrong answer (step 14 in docs/plan.md).
ANSWER_EFFORT:str = os.getenv("ANSWER_EFFORT", "medium")
# Claude's thinking counts towards this too, so it's well above a normal answer's length
MAX_OUTPUT_TOKENS:int = 5000

# Conversation limits (decision 4 in docs/plan.md). Keep in step with the frontend.
MAX_MESSAGES:int = 20          # 10 questions + 10 answers, then "start a new chat"
MAX_QUESTION_CHARS:int = 500
MAX_ANSWER_CHARS:int = 20_000  # answers sent back by the browser
CONTEXT_QUESTIONS:int = 2      # earlier questions that also steer the search
CONTEXT_WEIGHT:float = 0.5     # their weight against the latest question (1.0)


def writable_database(folder:str = "db") -> str:
    """
    ChromaDB won't open a database it can't write to, even just to search it. On AWS
    Lambda only the temporary folder can be written to, so use a copy there.
    """
    if os.access(folder, os.W_OK) or not os.path.exists(folder):
        return folder
    copy:str = os.path.join(tempfile.mkdtemp(), "db")
    # copyfile leaves out the permissions, which could make the copy read-only too
    shutil.copytree(folder, copy, copy_function=shutil.copyfile)
    os.chmod(copy, 0o700)
    for parent, folders, _ in os.walk(copy):
        for name in folders:
            os.chmod(os.path.join(parent, name), 0o700)
    return copy


embedder = Embedder()
collection = chromadb.PersistentClient(path=writable_database()).get_collection(COLLECTION)
llm = anthropic.Anthropic(
    default_headers={
        "anthropic-workspace-id": os.environ["ANTHROPIC_WORKSPACE_ID"]
    }
) # reads API_Anthropic key and workspace from environment


class Source(BaseModel):
    id:str                  # chunk ID, sent back with follow-ups, e.g. "p501-0042"
    text:str
    pub_id:str              # e.g. "p501"
    pub_name:str            # e.g. "Pub. 501", "Form 1040 Instructions"
    pub_title:str           # e.g. "Publication 501 (2025), Dependents, Standard Deduction, ..."
    edition:str             # e.g. "2025" or "Rev. December 2025"
    section_path:list[str]  # e.g. ["Part One. The Income Tax Return", "1. Filing Information"]
    heading:str             # nearest heading above the passage
    url:str                 # irs.gov page, with the section's anchor when known
    also_in:list[str]       # other publications with the same passage, e.g. ["Pub. 17"]

class AskResponse(BaseModel):
    answer:str
    sources:list[Source]


SearchMode = Literal["hybrid", "vector", "keyword"]


def keyword_search(question:str, n:int = SEARCH_CANDIDATES) -> list[str]:
    """Chunk IDs ranked by BM25 keyword relevance."""
    query = keyword_query(question)
    if query is None:
        return []
    with sqlite3.connect(f"file:{KEYWORD_DB}?mode=ro", uri=True) as db:
        rows = db.execute(
            # bm25() weights per column (id, text, toc_path); lower is better
            "SELECT id FROM chunks WHERE chunks MATCH ? "
            "ORDER BY bm25(chunks, 0.0, 1.0, 0.5) LIMIT ?",
            (query, n),
        ).fetchall()
    return [r[0] for r in rows]


def vector_search(question:str, n:int = SEARCH_CANDIDATES) -> list[str]:
    """Chunk IDs ranked by embedding similarity."""
    q_emb:list[list[float]] = embedder.encode([QUERY_PREFIX + question]).tolist()
    res = collection.query(
        query_embeddings=[list(map(float, q)) for q in q_emb],
        n_results=n,
        include=[],
    )
    return res["ids"][0]


def reciprocal_rank_fusion(rankings:list[list[str]], weights:list[float],
                           k:int = RRF_K) -> list[str]:
    """
    Merge ranked lists: each list gives a chunk weight/(k + rank), and the
    scores are summed. Uses ranks only, so BM25 and cosine scores never need
    comparing.
    """
    scores:dict[str, float] = {}
    for ranking, weight in zip(rankings, weights):
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + weight / (k + rank)
    return sorted(scores, key=lambda cid: scores[cid], reverse=True)


def retrieve_chunks(question:str, k:int=TOP_k,
                    mode:SearchMode = "hybrid") -> list[dict[str, str]]:
    """
        Return the top-k chunks for a question, each with its text, id and
        stored metadata (section, pub_id, toc_path, also_in, url...).
        mode: "hybrid" (keyword + vector, the default), "vector" or "keyword".
    """
    return load_chunks(rank_ids(question, k, mode))


def rank_ids(question:str, k:int=TOP_k, mode:SearchMode = "hybrid") -> list[str]:
    """Chunk IDs for a question, best first."""
    if mode == "vector":
        return vector_search(question, k)
    if mode == "keyword":
        return keyword_search(question, k)
    return reciprocal_rank_fusion(
        [keyword_search(question), vector_search(question)],
        weights=[KEYWORD_WEIGHT, 1.0],
    )[:k]


def load_chunks(ids:list[str]) -> list[dict[str, str]]:
    """Chunks by ID, in the given order, with their text and metadata. Unknown IDs are skipped."""
    if not ids:
        return []
    res = collection.get(ids=ids, include=["documents", "metadatas"])
    by_id = {
        cid: {**{key: str(v) for key, v in (m or {}).items()}, "id": cid, "text": str(d)}
        for cid, d, m in zip(res["ids"], res["documents"], res["metadatas"])  # type: ignore[arg-type]
    }
    return [by_id[cid] for cid in ids if cid in by_id]


def retrieve(question:str, k:int=TOP_k, mode:SearchMode = "hybrid") -> list[tuple[str, str]]:
    """
        Return the top-k (section, text) pairs for a question.
    """
    return [(c["section"], c["text"]) for c in retrieve_chunks(question, k, mode)]

def pub_name(pub_id:str) -> str:
    """Short citation name: "p590-a" -> "Pub. 590-A", "i1040" -> "Form 1040 Instructions"."""
    if pub_id.startswith("i"):
        return f"Form {pub_id[1:].upper()} Instructions"
    if pub_id.startswith("p"):
        return f"Pub. {pub_id[1:].upper()}"
    return pub_id.upper()


def to_source(chunk:dict[str, str]) -> Source:
    """Build an API source from a retrieved chunk and its stored metadata."""
    pub_id:str = chunk.get("pub_id", "")
    return Source(
        id=chunk["id"],
        text=chunk["text"],
        pub_id=pub_id,
        pub_name=pub_name(pub_id),
        pub_title=chunk.get("pub_title", ""),
        edition=chunk.get("edition", ""),
        section_path=[p for p in chunk.get("toc_path", "").split(" > ") if p],
        heading=chunk.get("heading", ""),
        url=chunk.get("url", ""),
        also_in=[pub_name(p) for p in chunk.get("also_in", "").split(", ") if p],
    )


def passage_label(source:Source) -> str:
    """How a passage is introduced to Claude, e.g.
    "Pub. 501 (2025 edition) — Filing Status > Head of Household"."""
    edition:str = f" ({source.edition} edition)" if source.edition else ""
    where:str = " > ".join(source.section_path) or source.heading
    return f"{source.pub_name}{edition}" + (f" — {where}" if where else "")


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------

class ChatMessage(BaseModel):
    role:Literal["user", "assistant"]
    content:str
    # User messages only: the chunk IDs retrieved for this question in an earlier turn,
    # so the same passages are sent again and the request prefix stays cacheable.
    source_ids:list[str] = []


def search_text(messages:list[ChatMessage]) -> tuple[str, str | None]:
    """
    (latest question, latest question plus the previous CONTEXT_QUESTIONS questions).
    The second is None for the first question in a conversation.
    """
    questions:list[str] = [m.content for m in messages if m.role == "user"]
    latest:str = questions[-1]
    earlier:list[str] = questions[-1 - CONTEXT_QUESTIONS:-1]
    return latest, (" ".join(earlier + [latest]) if earlier else None)


def write_search_queries(messages:list[ChatMessage]) -> list[str]:
    """
    Search queries for the latest question, written by a small model. People ask "what if
    I'm 66?"; the publications say "enhanced deduction for seniors". No search setting
    bridges that gap, but a rewritten query does.
    Returns [] if the question needs no search or the call fails: search then uses only
    the user's own words.
    """
    questions:list[str] = [m.content for m in messages if m.role == "user"][-1 - CONTEXT_QUESTIONS:]
    numbered:str = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))
    try:
        msg = llm.with_options(timeout=QUERY_TIMEOUT_S, max_retries=0).messages.create(
            model=QUERY_MODEL,
            max_tokens=2000,
            system=SEARCH_QUERY_PROMPT,
            messages=[{"role": "user", "content": f"<questions>\n{numbered}\n</questions>"}],
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": {
                    "type": "object",
                    "properties": {"queries": {"type": "array", "items": {"type": "string"}}},
                    "required": ["queries"],
                    "additionalProperties": False,
                }},
            },
        )
        text:str = next(b.text for b in msg.content if b.type == "text")
        queries = [q.strip()[:200] for q in json.loads(text)["queries"] if q.strip()]
        return list(dict.fromkeys(queries))[:MAX_QUERIES]
    except (anthropic.APIError, StopIteration, ValueError, KeyError, TypeError) as exc:
        # Say why: the fallback hides the failure, so this line is the only sign of it
        log.warning("Search queries not written; using the question as asked. %s: %s", type(exc).__name__, exc)
        return []


def add_section(chunks:list[dict[str, str]], queries:list[str]) -> list[dict[str, str]]:
    """
    If a result opens a section whose title clearly matches one of the queries, add the
    rest of that section after it, in page order (parts that search found by itself keep
    their place). An opening such as "You may be able to
    deduct car loan interest" leaves the conditions for later, and those passages rarely
    name the topic themselves, so search can't find them. Adds at most one section.
    """
    openers = [c for c in chunks if c.get("section_rest")]
    if not openers:
        return chunks
    vectors:list[list[float]] = embedder.encode(
        [c["section_title"] for c in openers] + queries).tolist()
    titles, wanted = vectors[:len(openers)], vectors[len(openers):]
    # The model's vectors have length 1, so this is their cosine similarity
    scores:list[float] = [
        max(sum(a * b for a, b in zip(title, query)) for query in wanted) for title in titles
    ]
    best:int = scores.index(max(scores))
    if scores[best] < SECTION_TITLE_MATCH:
        return chunks
    opener = openers[best]
    present:set[str] = {c["id"] for c in chunks}
    rest = load_chunks([i for i in opener["section_rest"].split(",") if i not in present])
    after:int = chunks.index(opener) + 1
    return chunks[:after] + rest + chunks[after:]


def retrieve_for_conversation(messages:list[ChatMessage]) -> list[dict[str, str]]:
    """
    Search for the latest question in several ways and merge the rankings:
      - the user's own words, and for a follow-up also with the earlier questions
        included (weighted lower, so a change of topic still wins)
      - queries written by a small model in the publications' wording
    Then add the rest of a section if its opening was found (see add_section).
    """
    latest, with_context = search_text(messages)
    own_words = rank_ids(latest, SEARCH_CANDIDATES)
    if with_context is not None:
        own_words = reciprocal_rank_fusion(
            [own_words, rank_ids(with_context, SEARCH_CANDIDATES)],
            weights=[1.0, CONTEXT_WEIGHT],
        )
    queries:list[str] = write_search_queries(messages)
    if not queries:
        return add_section(load_chunks(own_words[:TOP_k]), [latest])
    written = [rank_ids(q, SEARCH_CANDIDATES) for q in queries]
    # Together the written queries count as much as the user's own words. With full
    # weight each, they pushed out good results the user's words had found.
    merged = reciprocal_rank_fusion(
        [own_words] + written,
        weights=[1.0] + [1.0 / len(written)] * len(written),
    )
    return add_section(load_chunks(merged[:TOP_k]), [latest] + queries)


def user_turn(question:str, sources:list[Source]) -> str:
    """A user message as Claude sees it: that question's passages, then the question."""
    if not sources:
        return question
    passages:str = "\n\n".join(
        f"<passage source=\"{passage_label(s)}\">\n{s.text}\n</passage>" for s in sources
    )
    return f"<passages>\n{passages}\n</passages>\n\nQuestion: {question}"


def prepare(messages:list[ChatMessage]) -> tuple[list[Source], dict[str, Any]]:
    """
    Search for the latest question and build the Claude request.

    Each question keeps its own passages: earlier questions are rebuilt from their
    source_ids, so every request starts with the same text as the previous one and
    prompt caching makes follow-ups cheaper.
    Returns (sources for the latest question, arguments for messages.create/stream).
    """
    sources:list[Source] = [to_source(c) for c in retrieve_for_conversation(messages)]

    api_messages:list[dict[str, str]] = []
    for i, m in enumerate(messages):
        if m.role == "assistant":
            api_messages.append({"role": "assistant", "content": m.content})
        elif i == len(messages) - 1:
            api_messages.append({"role": "user", "content": user_turn(m.content, sources)})
        else:
            earlier = [to_source(c) for c in load_chunks(m.source_ids[:MAX_SOURCES])]
            api_messages.append({"role": "user", "content": user_turn(m.content, earlier)})

    request:dict[str, Any] = dict(
        model=MODEL_NAME,
        max_tokens=MAX_OUTPUT_TOKENS,
        system=SYSTEM_PROMPT,
        output_config={"effort": ANSWER_EFFORT},
        messages=api_messages,
        cache_control={"type": "ephemeral"},   # cache the conversation so far
        # If a safety classifier declines, retry on Anthropic's recommended fallback model
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    return sources, request


def final_answer(message:Any) -> str:
    """
    The answer text of a finished message. If every model declined, any partial
    text is discarded. After a fallback partway through, the answer continues in a
    new text block, so the blocks are joined as they arrived.
    """
    if message.stop_reason == "refusal":
        return REFUSAL_ANSWER
    return "".join(block.text for block in message.content if block.type == "text")


def chat(messages:list[ChatMessage]) -> AskResponse:
    """
    Answer the last message of a conversation. The conversation must alternate
    user/assistant and end with a user message (checked by the API).
    """
    sources, request = prepare(messages)
    msg = llm.beta.messages.create(**request)
    return AskResponse(answer=final_answer(msg), sources=sources)


def chat_stream(sources:list[Source], request:dict[str, Any]) -> Iterator[tuple[str, Any]]:
    """
    Stream an answer prepared by prepare(), as (event, data) pairs:
      ("sources", [...])          first, before Claude starts writing
      ("text", "...")             each piece of the answer as it's written
      ("done", {"answer": ...})   the complete answer, which replaces the streamed
                                  text (it differs after a refusal), plus the
                                  served model, stop_reason and token usage
    Errors from the Anthropic API propagate; the caller reports them.
    """
    yield "sources", [s.model_dump() for s in sources]
    with llm.beta.messages.stream(**request) as stream:
        for text in stream.text_stream:
            yield "text", text
        message = stream.get_final_message()
    yield "done", {
        "answer": final_answer(message),
        # For measurement (eval_answers.py); the frontend ignores these
        "model": message.model,
        "stop_reason": message.stop_reason,
        "usage": message.usage.model_dump(mode="json"),
    }   


def ask(question:str) -> AskResponse:
    """Answer a single question (a one-message conversation)."""
    return chat([ChatMessage(role="user", content=question)])


def main() -> None:
    while True:
        q:str = input("\nQuestion (or 'quit'): ").strip()
        if q.lower() in {"quit", "exit", ""}:
            break
        print("\n" + ask(q).answer)


if __name__ == "__main__":
    main()