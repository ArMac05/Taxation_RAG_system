import os
import re
import sqlite3
from collections.abc import Iterator
from typing import Any, Literal

import anthropic
import chromadb
from dotenv import load_dotenv
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer
from config import (
    COLLECTION,
    EMBED_MODEL,
    KEYWORD_DB,
    KEYWORD_WEIGHT,
    QUERY_PREFIX,
    RRF_K,
    SEARCH_CANDIDATES,
)

load_dotenv() # reads .env for API Key


MODEL_NAME:str = "claude-sonnet-5-5"
TOP_k:int = 11

# Conversation limits (decision 4 in docs/plan.md). Keep in step with the frontend.
MAX_MESSAGES:int = 20          # 10 questions + 10 answers, then "start a new chat"
MAX_QUESTION_CHARS:int = 500
MAX_ANSWER_CHARS:int = 20_000  # answers sent back by the browser
CONTEXT_QUESTIONS:int = 2      # earlier questions that also steer the search
CONTEXT_WEIGHT:float = 0.5     # their weight against the latest question (1.0)


embedder = SentenceTransformer(EMBED_MODEL)
collection = chromadb.PersistentClient(path="db").get_collection(COLLECTION)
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

# Common words and question filler that carry no meaning for keyword search
STOPWORDS:frozenset[str] = frozenset("""
a about all also am an and any are as at be been being but by can could did
do does doing done each else for from get gets getting got had has have
having how i if in into is it its just like make many may me might more most much
must my need needs no not now of on one only or other our out over own put
same should so some still such take than that the their them then there these
they thing things this those to too up us use very want was way we well were
what when where whether which while who whom why will with would yes you your
yours options option tell know explain mean means
""".split())


def keyword_query(question:str) -> str | None:
    """
    Turn a question into an FTS5 query: meaningful words joined with OR, so a
    chunk needn't contain every word. Terms like "401(k)", "1099-R" or "590-A"
    become phrases ("401 k") so their parts must appear together.
    """
    text:str = re.sub(r"[\u2019']\w*", "", question.lower())   # don't -> don, IRS's -> irs
    terms:list[str] = []
    previous:str | None = None   # last kept word, if at most one stopword came since
    gap:int = 0
    for raw in re.findall(r"[a-z0-9]+(?:[-()./][a-z0-9]+\)?)*|\S", text):
        parts:list[str] = re.findall(r"[a-z0-9]+", raw)
        if len(parts) > 1:
            terms.append('"%s"' % " ".join(parts))    # compound term -> phrase
            previous = None
        elif parts and len(parts[0]) > 1 and parts[0] not in STOPWORDS and parts[0] != "don":
            word = parts[0]
            terms.append(f'"{word}"')
            if previous:
                # Pair with the previous word, allowing one word between them:
                # "filing status", "head of household"
                terms.append(f'NEAR("{previous}" "{word}", 1)')
            previous, gap = word, 0
        elif parts and previous and gap == 0:
            gap = 1                                   # one stopword, e.g. "of"
        else:
            previous = None                           # punctuation or a second filler word
    unique:list[str] = list(dict.fromkeys(terms))
    return " OR ".join(unique) if unique else None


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

# Fixed text: it is the start of every request, so prompt caching reuses it.
SYSTEM_PROMPT:str = """You answer questions about US federal income tax and general personal finance.

What you cover:
- US federal income tax, answered from the IRS passages attached to each question.
- General personal finance education: budgeting, saving, emergency funds, how IRAs, 401(k)s,
  HSAs and credit work.

How to answer:
- Tax answers must come from the IRS passages. Cite the publication and section you used,
  e.g. (Pub. 501, Filing Status). If the passages don't contain the answer, say you don't know
  rather than answering from memory.
- The passages can come from different editions. When a date, dollar amount or limit depends
  on the tax year, say which year it applies to.
- For general finance education the passages may not help. You can explain from general
  knowledge, but say clearly that this part isn't from IRS sources.
- Use earlier messages in the conversation to understand follow-up questions.

What you decline:
- Personalised investment advice, such as whether to buy, sell or hold a particular
  investment, or how to allocate someone's portfolio. Say you can't give that, and offer the
  general information you can give.
- Questions outside tax and personal finance. Say briefly what you can help with.

You give general information, not professional tax, legal or financial advice. For decisions
that depend on someone's full situation, suggest a tax professional."""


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


def retrieve_for_conversation(messages:list[ChatMessage]) -> list[dict[str, str]]:
    """
    Search for the latest question. In a follow-up ("what about married couples?"),
    also search with the earlier questions included and merge the two rankings,
    with the latest question weighted higher so a change of topic still wins.
    """
    latest, with_context = search_text(messages)
    if with_context is None:
        return retrieve_chunks(latest)
    ids = reciprocal_rank_fusion(
        [rank_ids(latest, SEARCH_CANDIDATES), rank_ids(with_context, SEARCH_CANDIDATES)],
        weights=[1.0, CONTEXT_WEIGHT],
    )[:TOP_k]
    return load_chunks(ids)


def user_turn(question:str, sources:list[Source]) -> str:
    """A user message as Claude sees it: that question's passages, then the question."""
    if not sources:
        return question
    passages:str = "\n\n".join(
        f"<passage source=\"{passage_label(s)}\">\n{s.text}\n</passage>" for s in sources
    )
    return f"<passages>\n{passages}\n</passages>\n\nQuestion: {question}"


REFUSAL_ANSWER:str = (
    "Sorry, I can't help with that question. I can answer questions about "
    "US federal income tax and general personal finance."
)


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
            earlier = [to_source(c) for c in load_chunks(m.source_ids[:TOP_k])]
            api_messages.append({"role": "user", "content": user_turn(m.content, earlier)})

    request:dict[str, Any] = dict(
        model=MODEL_NAME,
        max_tokens=2000,
        system=SYSTEM_PROMPT,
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
                                  text (it differs after a refusal)
    Errors from the Anthropic API propagate; the caller reports them.
    """
    yield "sources", [s.model_dump() for s in sources]
    with llm.beta.messages.stream(**request) as stream:
        for text in stream.text_stream:
            yield "text", text
        message = stream.get_final_message()
    yield "done", {"answer": final_answer(message)}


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