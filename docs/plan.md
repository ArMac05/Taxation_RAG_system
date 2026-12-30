# Project plan

Last updated: 2026-12-29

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
| 4. API and frontend use the new chunk metadata | **Done** (2026-12-20) |
| 5. Conversations | **Done** (2026-12-20) |
| 6. Streaming | **Done** (2026-12-20) |
| 7. Evaluation of conversations and answers | **Done** (2026-12-22) |
| 8. Better answers: prompt and search | **Done** (2026-12-29) |
| 9. Lower effort, for a faster start | **Done** (2026-12-29): medium |
| 10. Automated tests | **Done** (2026-12-23) |
| 11. Website improvements | **Done** (2026-12-23) |
| 12. Putting it online | **Online** (2026-12-29) on AWS |
| 13. Whole sections in search | **Built** (2026-12-25); the car question passes with the real Claude |
| 14. Testing on unseen questions | **Done** (2026-12-29): 17 of 20 |

## Path 1: system design

The server stays stateless and does not store conversations. For each message it:

1. Validates the conversation the browser sent, and applies the rate limit.
2. Searches the publications (hybrid search) for the latest question, for that question with the previous 2 included, and for up to 4 queries a small model writes in the IRS's wording. The rankings are merged and the top 15 passages kept. If one of them opens a section whose title matches the question, the rest of that section is added (step 13).
3. Sends the conversation to Claude, with each question's passages attached to that question.
4. Streams the reply back: the sources first, then the answer as it's written, then the complete answer.

### Decisions

| # | Decision | Recommendation | Status |
|---|---|---|---|
| 1 | Where conversations are stored | In the browser. No database or sign-in until the filing path | **Agreed** (2026-12-20) |
| 2 | Search for follow-ups and more sources | Search using the latest message plus the previous 2–3. Add more IRS publications. Later, if needed, let Claude write its own search query | **Done.** More publications, hybrid search, follow-up search (step 5) and model-written queries (step 8) |
| 3 | Where the passages go | Next to each user message, not in the system prompt, so the earlier conversation stays identical and prompt caching makes follow-ups cheap | **Done** (step 5) |
| 4 | Limits | Length cap per message (500 characters, as now). **20 messages per conversation** (10 questions, 10 answers), then a "start a new chat" prompt. **Rate limit per IP: 10 messages a minute, 100 a day.** Monthly spending cap in the Anthropic Console. The server checks the conversation it receives (roles alternate, lengths and count within limits) | **Done** (step 5), except the spending cap, which is set in the Console |
| 5 | Topic limits | In scope: US federal income tax, plus general personal finance education (budgeting, saving, how IRAs, 401(k)s and credit work). Declines personalised investment advice ("should I buy X?"). Tax answers must come from the IRS passages and cite them; finance-basics explanations may use general knowledge but must say they aren't from IRS sources. Set in the system prompt and checked in the evaluation | **Done** in the system prompt (steps 5 and 8) and the evaluation (step 7) |
| 6 | Streaming | Send sources first, then stream the answer as it's written | **Done** (step 6) |
| 7 | Quality checks | Extend `eval.py` with multi-turn conversations, answer checks and questions it should decline. Run it before every change to prompts or search | **Done:** retrieval (step 3) and answers, follow-ups and declines (step 7) |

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

*These results used the top 11 passages; the app now uses 15 (step 8).*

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

## Step 4: API and frontend use the new metadata — done

- **API:** return the new metadata with each source (publication title, edition, section path, heading, link, `also_in`).
- **Frontend:** replace `frontend/src/sections.ts`, which only knows Pub 17 file names; sources from other publications currently show raw names like `pub-501_body_1.xhtml`. Show e.g. "Pub 501 (2025) — Dependents", link to irs.gov, and "also in Pub 17".
- **Prompt:** give Claude the publication, edition and section with each passage so its citations name them.

Done: the API returns `pub_name`, `pub_title`, `edition`, `section_path`, `heading`, `url` and `also_in` with each source; the sources panel shows e.g. "Pub. 501 (2025)" with the section, a "Read on IRS.gov" link and "Also in Pub. 17"; Claude cites as (Pub. 501, Filing Status) and says which tax year a figure applies to. Answers saved before this change still display, using `sections.ts`. Known limit: when a section is a whole chapter, the link has no section anchor and opens the publication page.

## Step 5: Conversations — done

### Backend

- **`POST /chat`** (`api.py`) takes the whole conversation, ending with the new question. Each message is `{role, content}`; earlier questions also carry `source_ids`, the chunk IDs found for them. `POST /ask` (one question) is kept for scripts.
- **Checks on every request** (the browser stores conversations, so nothing is trusted): roles alternate starting with a question and end with one; at most 19 messages, so the 10th answer is the last; questions 3–500 characters; answers up to 20,000 characters; at most 11 source IDs per question, in chunk-ID format, and only on questions. Anything else returns 422.
- **Rate limit:** 10 messages a minute and 100 a day per client IP, with 429 and `Retry-After` when exceeded. Kept in memory: it resets on restart and isn't shared between server processes, which is fine for one container. Behind a proxy or load balancer, run uvicorn with `--proxy-headers` (and `--forwarded-allow-ips`), or every visitor shares the proxy's IP.
- **Follow-up search** (`ask.py`): the latest question is searched alone, and again together with the previous 2 questions; the two rankings are merged with reciprocal rank fusion, the latest question weighted 1.0 and the combined search 0.5. A follow-up like "what about married couples?" finds the earlier topic, while a change of topic still wins. Settings: `CONTEXT_QUESTIONS`, `CONTEXT_WEIGHT`.
- **Passages stay with their question (decision 3).** Earlier questions are rebuilt from their `source_ids`, so each request begins with exactly the text of the previous one and is served from the prompt cache. Tested: the second message of a conversation read 2,870 tokens from the cache, the whole first exchange. Answers saved before conversations have no source IDs; their questions are sent without passages.
- **System prompt (decision 5):** fixed text, so it's cached too. Tax answers come from the passages and cite them, saying which tax year applies; finance basics may use general knowledge but are labelled as not from IRS sources; personalised investment advice and off-topic questions are declined. Tested with "Should I buy Tesla stock or an index fund?": it declined, then gave labelled general information.
- **Refusal fallback:** if a safety classifier declines, the API retries on Anthropic's recommended fallback model (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`). If it still declines, the user gets a short "can't help with that" message.
- **Sources** now include each chunk's `id`, which the browser sends back with follow-ups.

### Frontend

- **Conversations in the browser (decision 1):** `history.ts` stores conversations (a list of question-and-answer turns) under the `conversations` key. Questions saved before this change are converted to one-question conversations on first load; the old `question-history` key is left as a backup. Deleting a chat (step 11) removes it from both.
- **The chat view** shows the whole thread; the question box adds follow-ups ("Ask a follow-up question"). Each answer has a "Sources for this answer" button, and the sources panel says which answer it belongs to.
- **Sidebar:** "Chat history" with "New chat"; a chat moves to the top when it gets a new answer.
- **Limit:** after 10 questions the question box is replaced by "This chat has reached its limit of 10 questions" and a "Start a new chat" button. Too many messages (429) gets its own error message.
- Limits are defined twice and must stay in step: `MAX_MESSAGES` in `backend/ask.py` and `MAX_TURNS` in `frontend/src/history.ts`.

## Step 6: Streaming — done

### Backend

- **`POST /chat/stream`** (`api.py`) takes the same request as `/chat` and returns server-sent events:
  - `sources`: the sources, sent as soon as the search finishes
  - `text`: each piece of the answer as it's written
  - `done`: `{"answer": ...}`, the complete answer, which replaces the streamed text
  - `error`: `{"message": ...}`, if the answer fails partway
- **Before streaming starts:** the request checks, the rate limit and the search run first, so their failures still return normal 422, 429 or 500 codes. Only Claude's answer is streamed.
- **Partway failures** (Anthropic API errors or anything else) become an `error` event and are logged; the HTTP status has already been sent as 200.
- **Shared request building** (`ask.py`): `prepare()` builds the Claude request for both `/chat` and `/chat/stream`, so their prompt, caching and refusal fallback can't drift apart. `chat_stream()` uses the SDK's `messages.stream()` and `get_final_message()`.
- **Refusals:** with the refusal fallback, a decline partway through keeps the partial text and the fallback model continues on the same stream. If every model declines, `done` carries the "can't help with that" message instead, so the final answer always comes from `done`, not from the streamed text.
- Headers `Cache-Control: no-cache` and `X-Accel-Buffering: no` stop proxies from holding the stream back.

### Frontend

- `streamMessage()` in `api.ts` reads the events with `fetch` and a stream reader. `sendMessage()` (non-streaming `/chat`) is kept for scripts and tests.
- The page shows "Searching IRS publications…", then "Writing the answer…" once the sources arrive, then the answer as it grows, scrolling to keep it in view. Sources for the answer being written are available straight away.
- A turn is saved to history only when `done` arrives. An `error` event or a dropped connection shows "The answer was interrupted. Please try again." and gives the question back.

### Timings (real server, one question)

Sources at 0.0 s, first words at 5.5 s, finished at 9.4 s. Before streaming, nothing showed for the whole 9–12 s.

The 5.5 s before the first words is Claude thinking at its default effort (`high` on Claude Sonnet 5.5). A lower effort (`medium` or `low`) would usually start sooner but can reduce answer quality; see step 9.

## Step 7: Evaluation of conversations and answers — done

`eval_answers.py` runs the 27 cases in `eval_answers.json` through the app's real search, prompt and streaming code, then grades the last answer of each. It calls Claude, so it costs about **$1 a run**; `eval.py` (step 3) stays free.

- **Cases:** 19 tax questions (8 of them follow-up conversations), 4 that should be declined, 4 on general finance. Key facts were checked against the IRS passages, and three questions come from real use.
- **Grading:** plain code checks citations and the tax year. Claude Opus 5.5 judges whether each key fact is present and correct, whether it declined, and whether general answers say they aren't from IRS sources. The judge was tested on bad answers first and failed all of them.
- **To pass:** a tax answer needs every key fact, a citation and, where it matters, the tax year.
- **Safeguards:** failures are recorded apart from wrong answers, interrupted runs resume, and paid runs are refused if the runner or cases changed until someone runs `--approve-harness`. That check doesn't cover the app's own code, so confirm the app is the version you mean to test.
- **Results** are in `.claude/hillclimb/answers/` (not in git).

| Run | What changed | Passed |
|---|---|---|
| `baseline` | The app after step 6 | 23 of 26 (one answer cut off, not scored) |
| `v1` | New system prompt, higher answer limit | 24 of 27 |
| `v2` | Model-written search queries, 15 passages | 24 of 27 |

The baseline first scored 21 of 26. Two cases demanded facts their question didn't ask for, so they were corrected and re-scored.

**One run is noisy:** a case can flip between pass and fail with nothing changed, and 24 of 27 means a true rate anywhere from about 72% to 96%. Use 3 runs per case (`--reps 3`) to compare close versions.

## Step 8: Better answers — built, one check left

- **Crash fixed:** several searches at once could crash the whole backend on a Mac, because PyTorch isn't safe there when threads share the model. A lock now lets one search use the embedding model at a time (6 of 6 cold starts failed without it, 0 of 6 with it). Later replaced by a way to run the model that needs no lock (step 12).
- **Answers no longer cut off:** the limit is 5,000 tokens, up from 2,000. Claude's thinking counts towards it.
- **System prompt rewritten**, in its own file, `prompts.py`. It leads with the direct answer, includes limits and conditions, covers federal tax only, and never mentions "passages", which users can't see (25 of 27 answers did before, 2 of 27 after).
- **Model-written search queries:** people ask "what if I'm 66?" while the IRS writes "enhanced deduction for seniors", and no search setting bridged that. Claude Haiku 5.5 now writes up to 4 queries in the IRS's terms, for about $0.0001 and 0.9 s per question. Together they count as much as the user's own words. If the call fails or takes over 6 s, search uses the user's words only.

| Free search check | Before | After |
|---|---|---|
| Facts the test cases need, found | 15 of 22 | 20 of 22 |
| `eval.json` questions | 33 of 35 | 33-35 of 35 (the queries vary) |
| MRR | 0.50 | 0.59 |

**Tried and dropped:** more candidates per search, and adding titles or section names to the embeddings. Both made results worse or no better.

**Still failing:**
- **Car purchase:** now gives the $10,000 and income limits, but not that used cars don't qualify. Search was fixed in step 13; the answer still has to be checked.
- **Social Security:** doesn't say up to 85% can be taxable. The question asks when benefits start being taxed, so the case may be too strict.
- **Roth withdrawal:** once claimed a first-home withdrawal can count before the 5-year period ends, which is wrong. The next 5 tries were correct. A prompt line on exceptions was added in response.

**Checked (2026-12-29):** query writing works with the real Claude, on the live site and in every evaluation run since.

## Step 9: Lower effort — done

`ANSWER_EFFORT` in `ask.py` sets how much Claude thinks before answering (`medium` by default since 2026-12-29). First test, on the 8 hardest cases with 3 runs each:

| | High | Low |
|---|---|---|
| Passed | 15 of 24 | 15 of 24 |
| First words | 5.6 s | **1.0 s** |
| Full answer | 9.3 s | **5.5 s** |

Low looks promising but isn't proven: this ran on the old search by accident, so three cases failed every time and couldn't show a difference.

It was tested again with the current search in step 14, and medium was chosen.

## Step 10: Automated tests — done

Free tests that run in seconds and never call Claude. They were added after the search code vanished from `ask.py` by accident and nobody noticed until a paid test had run without it.

- **Backend** (28 tests, `backend/tests/`): text cleanup, keyword queries, the rate limiter, the request checks, search, follow-ups, streaming, refusals and failures.
- **Fakes** (`tests/fakes.py`) stand in for Claude, the embedding model and the vector database; `tests/conftest.py` puts them in place before the app loads, with a made-up API key. No database, EPUBs or large packages are needed.
- **Website** (29 tests, `frontend/src/*.test.ts(x)`): uses the site the way a person does, in a pretend browser, with a fake server.
- **On GitHub** (`.github/workflows/tests.yml`): both run on every pull request and after each merge into `main`, with the linter and the frontend build. No API key is stored there. A failure is a warning only, unless a rule is added in the repository's settings to block merging.
- **What they can't tell:** whether answers are good (step 7 does that) or how the site looks.

Two backend pieces moved into their own files so they can be tested alone: `keywords.py` and `ratelimit.py`.

**Failures now say why:** `ask.py` and `api.py` log the full reason when a Claude call fails. Visitors only see a general message.

## Step 11: Website improvements — done

- **Rename and delete chats** from the sidebar (`ChatRow.tsx`). Deleting asks first and isn't possible while the chat is being answered, because the answer would bring it back.
- **Copy an answer** with its formatting, or as plain text with list numbers and table columns kept (`CopyButton.tsx`).
- **Tables** show as tables, which needed the `remark-gfm` package (`Answer.tsx`). A single `~` is left alone, because answers can use it for "about".
- **Scrolling** (`useStickToBottom.ts`): the chat stays at its end as an answer or the message box grows. Scrolling up lets go, so reading isn't interrupted.
- **Message box** (`Composer.tsx`): inside the chat's scrolling area and pinned to the bottom, so the scroll bar runs the full height of the window. The send button sits beside one line of text, and below more than one.

## Step 12: Putting it online — in progress

1. **Check that the Docker image builds, and make it small.** Done (2026-12-25). It takes about 4 minutes to build. The app runs as a normal user that can't change the code, and `.env`, the tests and the excluded EPUBs are left out. Search inside it found 35 of 35 `eval.json` questions. Not tried with the real Claude yet.

   The embedding model now runs on `onnxruntime` (`embed.py`) instead of PyTorch. It's the same model: all 12,455 passages and their vectors came out the same, and it needs no lock (step 8).

   | | With PyTorch | Now |
   |---|---|---|
   | Size Docker shows | 2.8 GB | **1.22 GB** |
   | Download | about 660 MB | **about 320 MB** |
   | Memory at the start | 423 MB | **253 MB** |
   | Memory after 10 questions at once | 558 MB | **307 MB** |

   It also handled 6 questions at once on a container limited to 512 MB. A host with 1 GB is comfortable.
2. **Choose where to host.** Decided (2026-12-28): AWS, in `us-east-1`. It's free or nearly free for a portfolio, and other AWS services may be used later.
   - **Backend: Lambda**, running the same Docker image. It sleeps when nobody uses it. Lambda runs the app as another user and only lets it write to `/tmp`, so the model has its own folder and the database is copied when the app starts (`writable_database()` in `ask.py`). Search takes 0.2-0.3 seconds there. Waking up takes about 5 seconds, or 30 for the first start after an upload.
   - **Website: S3 and CloudFront**, described in `infra/website.yaml` and uploaded by `infra/deploy-website.sh`. It wakes the backend when the page opens. Live at https://drzadasf30rhx.cloudfront.net (2026-12-29) and answering with the real Claude.
3. **Predicted cost:** about $1-5 a month for 50-200 questions, nearly all of it Claude at up to 2.5 cents a question. AWS is about 5 cents. A $5 budget alert covers AWS only.
4. **Before anyone else uses it:** set the spending cap in the Claude Console with auto-reload off, and enter the API key and workspace ID in the function's settings. (`ALLOWED_ORIGINS` is already set to the website's address.) The rate limit is weaker on Lambda, because each running copy counts separately, so the cap is the real protection.
5. **Build for the right kind of server.** An image built on an Apple Silicon Mac only runs on ARM, so the function is set to ARM. Build with `--provenance=false`, or Lambda may refuse the image.
6. **Optionally, deploy automatically** after the tests pass on `main`.

## Step 13: Whole sections in search — built

**The problem:** asked about buying a car, the app never said that used cars don't qualify for the loan interest deduction. The passage says "an APV is any vehicle that…" and never mentions loans, interest or deductions, so by meaning it ranked between about 1,000th and 8,000th. Its section title says what it's about, but in the 1040 Instructions such titles are only styled to look like headings, and ingestion read them as ordinary text.

**The fix:**

- **Ingestion** (`ingest.py`) recognises those styled titles, and notes for each passage that opens a section which passages follow in it.
- **Search** (`add_section()` in `ask.py`): if a result opens a section whose title clearly matches the question or a written query, the rest of the section is added. At most one section, of up to 15 passages. Settings: `MAX_SECTION_PASSAGES` and `SECTION_TITLE_MATCH` in `config.py`.

**Results:** the used-car rule is now found with both sets of queries the small model wrote for that question on 2026-12-22. All 35 `eval.json` questions still pass, and 12 of them get a section added. In testing it added about 230 tokens per question on average, well under a tenth of a cent. On five new questions search already found everything, so it made no difference there.

**Tried and dropped:** putting the headings above a passage into its text (it lost 2-3 of the 35 questions), trusting keywords more for the written queries, and adding only the most relevant parts of a section (the used-car rule scored 12th of 13).

**Side effect:** passage IDs in the 1040 Instructions shifted. A follow-up in a chat saved before this can send Claude the wrong passages for its earlier questions. New chats aren't affected.

## Step 14: Testing on unseen questions — done

The 27 questions in `eval_answers.json` were also used to improve the app, so its score on them is flattering. `eval_unseen.json` has 20 new ones on topics not tested before, with facts taken from the publications' text rather than the app's search. Run them with `--unseen`.

| Questions | Effort | Passed | First words (median) | Cost per question |
|---|---|---|---|---|
| 27 used before (`v5`) | high | 26 | 4.1 s | 2.4 cents |
| 27 used before (`v6`) | low | 25 | 0.7 s | 2.0 cents |
| **20 unseen** (`v7`) | high | **17** | 4.2 s | 2.3 cents |
| **20 unseen** (`v8`) | medium | **17** | 0.8 s | 1.9 cents |

**So 85% is the honest score** (95% interval: 64-95%). Every answer that needed a source cited a correct publication, and all requests that should be declined were.

**Decision: medium effort.** It failed the same three questions as high, and is faster and slightly cheaper. Low was ruled out: asked about a Roth withdrawal, it opened with "Yes, most likely" when the answer was no. Medium hasn't been tried on that question.

**Failed at both levels, left for later:**

- **Side income from deliveries:** the $400 limit and 15.3% self-employment tax rate (Pub. 334) weren't found.
- **Selling an inherited house:** the rule that its basis is the market value at the date of death (Pubs. 523 and 551) wasn't found.
- **Rental loss at $160,000 income:** the conclusion was right, but it didn't state the $150,000 cutoff (Pub. 925).

In each case the rule is in the database, but search didn't bring it up. The app said what it couldn't find instead of making something up. The Social Security question (step 8) also passes in some runs and not others, because the search queries are written anew each time.

Fixing these uses the questions up: the next honest check needs new ones.

## Things to watch

- **Mixed editions:** Pub 17 is the 2025 edition, while Pubs 505, 523, 596, 915, 925 and others are 2026 (Pubs 509 and 926 are 2027). A question about deadlines or amounts can pull passages from different tax years. Show the edition with every source, and consider choosing one tax year per publication when downloading.
- **New editions:** re-download and re-run ingestion early each year.
- **Ingest ahead of time:** the Dockerfile runs `ingest.py` at build time, which builds both the vector database and the keyword index. Never ingest per question.
- **Evaluation size:** at 35 questions, one question moves the score by about 3%. Grow `eval.json` before fine-tuning search settings further.
- **API credits:** without them the app can't answer at all. Every Claude call fails with "credit balance is too low".
- **New deductions list:** `SEARCH_QUERY_PROMPT` in `prompts.py` names the deductions new in 2025, because the small model may not know them. Update it when new editions are ingested.
- **Spending cap:** set a monthly cap in the Anthropic Console; the code can't enforce one.

## Later steps (Path 1)

1. Write the README for the portfolio: screenshot, diagram and live link.
2. Fix the searches that failed in step 14.

## Possible later: more AWS services

The app itself runs on AWS (step 12). Other services aren't planned for now. If it's picked up:

- **S3** could store the EPUBs. It's simple and cheap.
- **OpenSearch Serverless** could replace both ChromaDB and the keyword index. Use a NextGen collection, which stops charging for compute when idle; Classic ones have a minimum charge of about $350 a month. It isn't expected to improve the answers.
- **Nova embeddings** (on Amazon Bedrock) would mean ingesting everything again, since vectors from different models can't be mixed.
- **Textract** reads scans and PDFs, so it doesn't help with EPUBs. It fits the tax filing path, for reading W-2s, once sensitive data can be stored safely.

Prices were looked up in December 2026, partly from third-party guides, so check them again first.
