import os
import re
import sqlite3
from typing import Literal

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


embedder = SentenceTransformer(EMBED_MODEL)
collection = chromadb.PersistentClient(path="db").get_collection(COLLECTION)
llm = anthropic.Anthropic(
    default_headers={
        "anthropic-workspace-id": os.environ["ANTHROPIC_WORKSPACE_ID"]
    }
) # reads API_Anthropic key and workspace from environment


class Source(BaseModel):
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
    if mode == "vector":
        ids = vector_search(question, k)
    elif mode == "keyword":
        ids = keyword_search(question, k)
    else:
        ids = reciprocal_rank_fusion(
            [keyword_search(question), vector_search(question)],
            weights=[KEYWORD_WEIGHT, 1.0],
        )[:k]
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


def ask(question:str) -> AskResponse:
    sources:list[Source] = [to_source(c) for c in retrieve_chunks(question)]
    context:str = "\n\n".join(
        f"<passage source=\"{passage_label(s)}\">\n{s.text}\n</passage>" for s in sources
    )
    prompt:str = f"""Answer the question using only the IRS passages below.

- Cite the publication and section you used, e.g. (Pub. 501, Filing Status).
- The passages can come from different editions. When a date, dollar amount or
  limit depends on the tax year, say which year it applies to.
- If the passages don't contain the answer, say you don't know.

<passages>
{context}
</passages>

Question: {question}"""

    msg = llm.messages.create(
        model=MODEL_NAME,
        max_tokens=2000,
        messages=[{"role": "user", "content": prompt}]
    )

    answer:str = "\n".join(block.text for block in msg.content if block.type == "text")
    return AskResponse(
        answer=answer,
        sources=sources
    )

def main() -> None:
    while True:
        q:str = input("\nQuestion (or 'quit'): ").strip()
        if q.lower() in {"quit", "exit", ""}:
            break
        print("\n" + ask(q).answer)


if __name__ == "__main__":
    main()