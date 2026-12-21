# Project plan

Last updated: 2026-12-20

## Product direction

The app has two paths:

1. **General finance chat** — the current focus. It builds on the existing Publication 17 RAG app (FastAPI backend + React frontend).
2. **Filing a tax return** — deferred. Still to decide: prepare a draft Form 1040 for the user to file themselves, or e-file it (which requires becoming an IRS Authorized e-file Provider).

Until Path 2 starts, keep the work scoped to the chat. Avoid choices that would block filing later, such as making the publication search hard to reuse.

## Progress

| Step | Status |
|---|---|
| 1. Multi-publication ingestion | **Done** (2026-12-20) |
| 2. Hybrid search (keyword + vector) | **Done** (2026-12-20) |
| 3. Evaluation across publications | **Done** (2026-12-20) |
| 4. API and frontend use the new chunk metadata | Next |
| 5. Conversations | Later |

## Path 1: system design

The server stays stateless and does not store conversations. For each message it:

1. Validates the conversation the browser sent.
2. Searches the publications (hybrid search) using the latest message plus the previous 2–3 messages.
3. Sends the conversation to Claude, with each message's passages attached to that message.
4. Streams the reply back, sending the sources first.

### Decisions

| # | Decision | Recommendation | Status |
|---|---|---|---|
| 1 | Where conversations are stored | In the browser. No database or sign-in until the filing path | Proposed |
| 2 | Search for follow-ups and more sources | Search using the latest message plus the previous 2–3. Add more IRS publications. Later, if needed, let Claude write its own search query | **Agreed.** More publications and hybrid search are done; follow-up search comes with conversations |
| 3 | Where the passages go | Next to each user message, not in the system prompt, so the earlier conversation stays identical and prompt caching makes follow-ups cheap | Explained, no objection |
| 4 | Limits | Length cap per message, message cap per conversation (with a "start a new chat" prompt), server rate limit per visitor, monthly spending cap in the Anthropic Console, server checks the conversation it receives | Proposed |
| 5 | Topic limits | In scope: US federal income tax and general personal finance education. Declines personalised investment advice and anything its sources can't support. Set in the system prompt and checked in the evaluation | Proposed |
| 6 | Streaming | Send sources first, then stream the answer as it's written | Proposed |
| 7 | Quality checks | Extend `eval.py` with multi-turn conversations, answer checks and questions it should decline. Run it before every change to prompts or search | **Partly done:** retrieval evaluation covers all publications (step 3). Multi-turn, answer and decline checks remain |

### Out of scope for now

- Accounts and a database (until the filing path).
- A separate vector database service. ChromaDB inside the container is enough; the keyword index is an SQLite file next to it.
- Letting Claude run tools on its own, until the simpler search proves insufficient.
- Live web search or fetch on `irs.gov`. Possibly a fallback later.
- OCR. Everything in the current EPUBs is already text (see step 1).

## Step 1: Multi-publication ingestion — done

### Source

No scraper. EPUBs are downloaded by hand from the [IRS eBook page](https://www.irs.gov/forms-pubs/ebook) (`https://www.irs.gov/pub/ebook/p{number}.epub`) and placed in `backend/data/`. `ingest.py` reads every `.epub` at the top level of that folder; file names don't matter.

**38 publications are ingested:** 1040 instructions, 3, 17, 54, 334, 463, 501, 502, 503, 505, 509, 514, 517, 519, 523, 525, 526, 527, 529, 530, 537, 544, 547, 550, 551, 554, 561, 570, 587, 590-A, 590-B, 596, 915, 925, 926, 936, 939, 974.

**Excluded** (moved to `backend/data/excluded/`; move one back to include it):

- **Pub 1040:** tax and EIC tables with almost no text.
- **Business and specialist publications**, outside personal finance and adding near-misses to search: 15-T, 510, 515, 541, 938, 1099, 1212, 1544.

### How `ingest.py` works

Each EPUB is a zip of XML/XHTML files, parsed by its own structure. All 48 downloaded EPUBs were checked and are built the same way (EPUB 3, navigation document, consistent metadata), so one parser covers them all.

1. **Publication details from metadata:** ID from the package's `unique-identifier` (`p17`, `p590-a`, `i1040`), title and edition from `dc:title`. The edition is stored as text because it's either a tax year (`2025`) or a revision date (`Rev. December 2025`). Chunk IDs are unique per publication, e.g. `p501-0042`.
2. **Files from the spine:** only items in the reading order. This skips the tax and EIC tables (`linear="no"`) in any publication, plus the cover and index files. Links into skipped files (e.g. the tax table's income-range index) are skipped too.
3. **Sections from the table of contents:** each entry links to a `<div>` wrapping that section, so chunks are labelled by section even when a publication keeps everything in one file, e.g. `Part One. The Income Tax Return > 1. Filing Information`.
4. **Chunks** start at headings and never cross a section boundary. Small subsections merge with the next one. Chunk size settings are in `config.py`.
5. **Tables:**
   - Layout boxes (single-column tips and cautions) are read as normal text.
   - Data tables become one labelled line per row, e.g. `IF your filing status is...: single | AND at the end of 2025 you were... *: under 65 | THEN file a return if your gross income was at least... **: $15,750`. Title rows become captions; `rowspan`/`colspan` are filled in.
   - Large lookup tables (40+ rows, mostly numbers) are skipped, like the tax tables: Pub 939's actuarial tables, Pub 590-B's Table II and Pub 926's withholding table. Pub 590-B's Tables I and III (used for RMDs) are kept. Questions like "what's my tax on $41,000?" belong to a calculation tool later (filing path).
6. **Figures** are indexed by their alt text, e.g. Pub 590-B's "Figure 2-1. Is the Distribution from Your Roth IRA a Qualified Distribution?". Repeated icons ("Caution", "Tip") are ignored.
7. **Deduplication across publications.** Pub 17 and other general guides reuse whole passages from the specialist publications (e.g. Pub 17's Dependents chapter repeats Pub 501). A chunk is dropped as a copy when it is ≥ 0.95 similar to a chunk in another publication **and** has the same dollar amounts, years and percentages. The second test matters: the embedding model barely notices a changed year, so without it Pub 17's 2025 text merged with Pub 915's 2026 edition.
   - The specialist publication's copy is kept; Pub 17, Pub 3 and Pub 554 are listed as digest guides (`DIGEST_PUBS` in `config.py`).
   - The kept chunk records the others in `also_in`, e.g. `p17`, so the sources panel can show "Pub 501 (also in Pub 17)".
   - This also reduces boilerplate like "How To Get Tax Help" to fewer copies, so it's no longer skipped by title.
8. **Metadata per chunk:** `pub_id`, `pub_title`, `edition`, `toc_path`, `heading`, `url` (irs.gov page with the section's anchor, e.g. `https://www.irs.gov/publications/p501#en_US_2025_publink1000220655`), `source_file`, `also_in`. `section` still holds the content file name so the current API and frontend keep working until step 4.

**Result:** 14,581 chunks, 2,141 removed as duplicates, **12,440 stored**. Full ingestion takes under a minute.

`find_section.py` searches all publications for a phrase and shows the publication, file and section.

## Step 2: Hybrid search — done

`retrieve()` in `ask.py` combines two searches:

- **Keyword search:** an SQLite FTS5 index (`db/keyword.sqlite`, built by `ingest.py`) ranked with BM25. Porter stemming lets "deduct" match "deductions"; section paths are indexed too. Query building drops filler words ("much", "put", "make", "don't"), keeps terms like `401(k)`, `1099-R` and `590-A` together as phrases, and matches nearby word pairs (`NEAR`), so "filing status" and "head of household" count as pairs.
- **Vector search:** the existing ChromaDB embeddings.
- **Merging:** the top 30 of each are merged with weighted reciprocal rank fusion (`weight / (60 + rank)`, summed). It uses ranks only, so BM25 and cosine scores never need comparing.

Settings in `config.py`: `KEYWORD_WEIGHT = 0.2` (vector search = 1.0), `SEARCH_CANDIDATES = 30`, `RRF_K = 60`.

`retrieve_chunks()` returns each chunk with its metadata; `retrieve()` keeps its old `(section, text)` output. Both take `mode="hybrid" | "vector" | "keyword"`.

**Why hybrid:** vector search alone missed exact terms. In a probe of 10 exact-term questions it found the term in only 4 (e.g. it missed "Schedule 8812" and "Form 2441"); hybrid found 7, usually ranked first. On plain-language questions hybrid scores about the same as vector search alone (see step 3).

## Step 3: Evaluation across publications — done

`eval.json` has **35 questions** (was 17), each with:

- `expected_phrase`: text a correct passage must contain. Every phrase was checked to appear in the database.
- `expected_pubs`: the proper source publications for the topic (replaces `expected_sections`, which only knew Pub 17 files).
- `kind`: `natural` (24), `exact_term` (8), `table` (2) or `figure` (1).

`python eval.py [hybrid|vector|keyword]` reports per question kind:

- **Phrase hit** (main measure): a retrieved chunk contains the expected phrase.
- **Publication hit:** a retrieved chunk is from an expected publication, or lists one in `also_in`.
- **MRR:** how high the first chunk containing the answer ranks (1.0 = always first).
- A warning if an expected phrase isn't in the database at all.

**Results (top 11):**

| Search | Phrase hits | Publication hits | MRR | Natural MRR | Exact-term/table/figure MRR |
|---|---|---|---|---|---|
| Vector only | 33/35 | 34/35 | 0.50 | 0.40 | 0.70 |
| Keyword only | 20/35 | 33/35 | 0.34 | 0.19 | 0.61 |
| **Hybrid (weight 0.2, default)** | **33/35** | 34/35 | **0.50** | 0.37 | **0.77** |

For comparison, the old Pub 17–only setup scored 16/17 phrase hits on the original 17 questions.

## Step 4: API and frontend use the new metadata — next

- **API:** return the new metadata with each source (publication title, edition, section path, heading, link, `also_in`).
- **Frontend:** replace `frontend/src/sections.ts`, which only knows Pub 17 file names; sources from other publications currently show raw names like `pub-501_body_1.xhtml`. Show e.g. "Pub 501 (2025) — Dependents", link to irs.gov, and "also in Pub 17".
- **Prompt:** give Claude the publication, edition and section with each passage so its citations name them.

## Things to watch

- **Mixed editions:** Pub 17 is the 2025 edition, while Pubs 505, 523, 596, 915, 925 and others are 2026 (Pubs 509 and 926 are 2027). A question about deadlines or amounts can pull passages from different tax years. Show the edition with every source, and consider choosing one tax year per publication when downloading.
- **New editions:** re-download and re-run ingestion early each year.
- **Ingest ahead of time:** the Dockerfile runs `ingest.py` at build time, which builds both the vector database and the keyword index. Never ingest per question.
- **Evaluation size:** at 35 questions, one question moves the score by about 3%. Grow `eval.json` before fine-tuning search settings further.

## Later steps (Path 1)

1. Conversations: the backend accepts the whole conversation, and the sidebar lists conversations instead of single answers. Search uses the latest message plus the previous 2–3.
2. Settle decisions 1 and 4–7 above.
3. Streaming.
4. Extend the evaluation: multi-turn conversations, answer checks and questions it should decline.
5. Optionally, send Claude the whole section around a matched chunk (or its neighbours) for more context, instead of enlarging chunks.
