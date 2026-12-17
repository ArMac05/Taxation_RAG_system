import os
import anthropic
import chromadb
from dotenv import load_dotenv
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer
from config import EMBED_MODEL, QUERY_PREFIX

load_dotenv() # reads .env for API Key


MODEL_NAME:str = "claude-sonnet-5-5" 
TOP_k:int = 11


embedder = SentenceTransformer(EMBED_MODEL)
collection = chromadb.PersistentClient(path="db").get_collection("book")
llm = anthropic.Anthropic(
    default_headers={
        "anthropic-workspace-id": os.environ["ANTHROPIC_WORKSPACE_ID"]
    }
) # reads API_Anthropic key and workspace from environment


class Source(BaseModel):
    section:str
    text:str

class AskResponse(BaseModel):
    answer:str
    sources:list[Source]


def retrieve(question:str, k:int=TOP_k) -> list[tuple[str, str]]:
    """
        Return the top-k (section, text) pairs for a question.
    """

    q_emb:list[list[float]] = embedder.encode([QUERY_PREFIX + question]).tolist()
    res = collection.query(query_embeddings=[list(map(float, q)) for q in q_emb], n_results=k)
    docs:list[str] = res["documents"][0] # type: ignore[index]
    metas = res["metadatas"][0] # type: ignore[index]
    return [(str(m["section"]), d) for d, m in zip(docs, metas)] 

def ask(question:str) -> AskResponse:
    passages = retrieve(question)
    context:str = "\n\n".join(f"[{sec}]\n{text}" for sec, text in passages)
    prompt:str =f"""Answer the question only using the context below.
    Cite the section names you used. If the answer isn't in the context, say you don't know.

    Context:
    {context}

    Question: {question}"""

    msg = llm.messages.create(
        model=MODEL_NAME,
        max_tokens=2000,
        messages=[{"role": "user", "content": prompt}]
    )

    answer:str = "\n".join(block.text for block in msg.content if block.type == "text")
    return AskResponse(
        answer=answer,
        sources=[Source(section=s, text=t) for s, t in passages]
    )

def main() -> None:
    while True:
        q:str = input("\nQuestion (or 'quit'): ").strip()
        if q.lower() in {"quit", "exit", ""}:
            break
        print("\n" + ask(q).answer)


if __name__ == "__main__":
    main()