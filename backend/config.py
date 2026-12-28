EMBED_MODEL:str = "sentence-transformers/all-MiniLM-L6-v2"
EMBED_REVISION:str = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"   # an exact version, so it can't change
QUERY_PREFIX:str = " "

# Ingestion
DATA_DIR:str = "data"            # every .epub at the top level is ingested
COLLECTION:str = "book"

# Chunk sizes are counted with the embedding model's own tokenizer.
# all-MiniLM-L6-v2 reads at most 256 tokens (including 2 special tokens)
# and silently drops the rest, so chunks must stay below that.
CHUNK_TOKENS:int = 200           # target size of a chunk
CHUNK_OVERLAP_TOKENS:int = 25    # carried over when a section is split by size

# Deduplication: chunks this similar (cosine, 0-1) to a chunk in another
# publication are copies; only one is kept. Pub 17 and other general guides
# reuse whole passages from the specialist publications.
DEDUP_SIMILARITY:float = 0.95
# General guides that compile other publications. When a passage appears in one
# of these and in a specialist publication, the specialist's copy is kept.
DIGEST_PUBS:tuple[str, ...] = ("p17", "p3", "p554")

# Hybrid search: keyword search (SQLite FTS5, BM25 ranking) + vector search,
# merged with reciprocal rank fusion
KEYWORD_DB:str = "db/keyword.sqlite"
SEARCH_CANDIDATES:int = 30       # results taken from each search before merging
RRF_K:int = 60                   # standard RRF constant; higher flattens rank differences
KEYWORD_WEIGHT:float = 0.2       # keyword search's weight in the merge (vector search = 1.0); tuned on eval.json + exact-term questions
MODEL_NAME:str = "claude-sonnet-5-5"    # anthropic model for API calls

# Whole sections: the opening of a section often leaves the conditions for later. When
# search finds the opening and the section's title clearly matches the question, the
# rest of the section is added to the results.
MAX_SECTION_PASSAGES:int = 15    # longer sections are never added whole
SECTION_TITLE_MATCH:float = 0.6  # similarity (0-1) between the title and a search query
