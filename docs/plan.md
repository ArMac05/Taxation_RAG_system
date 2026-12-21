# Project plan

Last updated: 2026-12-20

## Product direction

The app has two paths:

1. **General finance chat** — the current focus. It builds on the existing Publication 17 RAG app (FastAPI backend + React frontend).
2. **Filing a tax return** — deferred. Still to decide: prepare a draft Form 1040 for the user to file themselves, or e-file it (which requires becoming an IRS Authorized e-file Provider).

Until Path 2 starts, keep the work scoped to the chat. Avoid choices that would block filing later, such as making the publication search hard to reuse.

## Path 1: system design

The server stays stateless and does not store conversations. For each message it:

1. Validates the conversation the browser sent.
2. Searches the publications using the latest message plus the previous 2–3 messages.
3. Sends the conversation to Claude, with each message's passages attached to that message.
4. Streams the reply back, sending the sources first.

### Decisions

| # | Decision | Recommendation | Status |
|---|---|---|---|
| 1 | Where conversations are stored | In the browser. No database or sign-in until the filing path | Proposed |
| 2 | Search for follow-ups and more sources | Search using the latest message plus the previous 2–3. Add more IRS publications. Later, if needed, let Claude write its own search query | **Agreed:** add more publications |
| 3 | Where the passages go | Next to each user message, not in the system prompt, so the earlier conversation stays identical and prompt caching makes follow-ups cheap | Explained, no objection |
| 4 | Limits | Length cap per message, message cap per conversation (with a "start a new chat" prompt), server rate limit per visitor, monthly spending cap in the Anthropic Console, server checks the conversation it receives | Proposed |
| 5 | Topic limits | In scope: US federal income tax and general personal finance education. Declines personalised investment advice and anything its sources can't support. Set in the system prompt and checked in the evaluation | Proposed |
| 6 | Streaming | Send sources first, then stream the answer as it's written | Proposed |
| 7 | Quality checks | Extend `eval.py` with multi-turn conversations, answer checks and questions it should decline. Run it before every change to prompts or search | Proposed |

### Out of scope for now

- Accounts and a database (until the filing path).
- A separate vector database service. ChromaDB inside the container is enough.
- Letting Claude run tools on its own, until the simpler search proves insufficient.
- Live web search or fetch on `irs.gov`. Possibly a fallback later.

## Step 1: Multi-publication ingestion (next)

### Source

No scraper is needed. The [IRS eBook page](https://www.irs.gov/forms-pubs/ebook) lists about 120 EPUBs (86 English titles), all at:

```
https://www.irs.gov/pub/ebook/p{number}.epub      e.g. p501.epub, p590a.epub
```

Starter set for personal finance questions:

| Topic | Publications |
|---|---|
| Core filing | 17, 501 |
| Income | 525, 550, 575, 915 |
| Retirement | 590-A, 590-B, 560, 571, 721 |
| Deductions and credits | 502, 503, 526, 596, 970, 974 |
| Housing | 523, 527, 530, 936 |
| Life situations | 3, 504, 554, 907, 4681 |
| Health savings | 969 |
| Self-employed | 334, 463, 587 |

### Changes to `backend/ingest.py`

- **Manual downloads:** EPUBs are downloaded by hand from the IRS eBook page and placed in `backend/data/`. No download code.
- **Read the whole folder:** replace the single `BOOK_PATH` with a loop over every `.epub` in `backend/data/`. File names don't matter; everything comes from each EPUB's own structure (below).
- **Unique chunk IDs:** IDs are currently `0, 1, 2…`, so a second file would overwrite the first. Use `p{number}-{index}`, e.g. `p501-0042`.
- **Metadata per chunk:** publication number, title, tax year, link and section heading, so the sources panel can show e.g. "Pub 501 — Dependents" with a link.

### Parse each EPUB by its structure

An EPUB is a zip of XML/XHTML files. `ebooklib` (already a dependency) can read all of the parts below. Findings from Publication 17:

| Part | What it gives us |
|---|---|
| `META-INF/container.xml` | Points to the package file (`EPUB/package.opf`) |
| Package metadata | `<dc:title>Publication 17 (2025), Your Federal Income Tax</dc:title>` → title and tax year (in parentheses). `<dc:identifier id="p17">` → publication number |
| Spine (reading order) | Which content files to read, in order. All tax-table files are marked `linear="no"` |
| Manifest properties | The table of contents is marked `properties="nav"`, the cover image `cover-image` |
| Navigation document (`pub-17-nav.xhtml`) | Part and chapter names, e.g. "Part One. The Income Tax Return" → "1. Filing Information" |
| Content files | Text with `<h1>`, `<h2>`… headings |

How ingestion uses it:

1. **Identify the publication from metadata,** not the file name: the ID from the package's `unique-identifier` (e.g. `p17`, `p590-A`, `I1040`), and title and edition from `dc:title`. Fall back to the file name only if metadata is missing. Link: the eBook URL.
2. **Choose files from the spine.** Read only `linear` items, in spine order. This skips the tax and EIC tables in any publication. Skip the cover (`_cover_`) and index (`-index`) files, which are in the reading order but useless for search.
3. **Label chunks from the table of contents.** Each entry links to a `<div id="...">` that wraps that section. Everything inside the div belongs to that section, nested under its parent entries (e.g. "Part One" → "1. Filing Information"). This replaces the hard-coded `frontend/src/sections.ts`.
4. **Split at headings within each section,** then by length within long sections, so each chunk stays on one topic. Store the nearest heading with the chunk.
5. **Convert tables to readable rows.** All tables are HTML (`<table>`; 1,872 across the 48 files), so no OCR is needed.
   - **Layout boxes:** single-column tables used to box tips and cautions. Extract their text as normal paragraphs.
   - **Data tables:** e.g. standard deduction amounts, IRA contribution limits. Write one line per row, with the header row repeated as labels, e.g. `Filing status: Single | Age: Under 65 | Amount: $15,750`. Keep the table's caption and the heading above it. Keep a table whole in one chunk where possible; when it's too long, split by rows and repeat the header in each chunk.
   - **Large lookup tables** (tax tables, EIC tables) stay out, because they're non-linear in the spine. Grids of thousands of numbers retrieve badly and crowd out real answers. Questions like "what's my tax on $41,000?" belong to a calculation tool later (filing path).
6. **Index figures by their alt text.** The 76 figures (flowcharts, example forms, diagrams) carry long alt text written for accessibility, e.g. Pub 590-B's "Figure 2-1. Is the Distribution from Your Roth IRA a Qualified Distribution?" with a summary and the flowchart's steps. Add the alt text to the section where the figure appears. Ignore the 10 repeated icons (`taxtip.gif`, `caution.gif`, `pencil.gif`, etc.), which carry no content beyond a label like "Caution".
7. **No OCR for now.** Everything in the current files is already text. If a publication is only available as a PDF, or a figure has no alt text, send the image to Claude to describe instead of using traditional OCR, since it handles tables and flowcharts better.

### Structure check (2026-12-20)

All 48 EPUBs in `backend/data/` were inspected. They are built the same way, so one parser covers them all:

- **All EPUB 3**, each with a navigation document and no `toc.ncx`. No EPUB 2 support is needed for now.
- **Metadata is always present.** Watch for: trailing spaces in some IDs (`p1544 `), double spaces in titles, and two edition formats: `(2025)` for a tax year and `(Rev. December 2025)` for a revision date. Store the edition as text rather than assuming it's a tax year.
- **Labelling must use anchors, not files.** Most publications put all content in one `body_1.xhtml` file, so a file says nothing about the section. Table-of-contents links point at the section `<div>`s (not the headings), so labelling by those divs works in every publication.
- **Tables are always non-linear**: tax tables (Pub 17, 1040 instructions) and EIC tables (Pub 596, Pub 1040).
- **`back_1` files hold appendices and worksheets** (e.g. Pub 590-A Appendices A–C). Keep them. They also hold "How To Get Tax Help", which repeats in every publication; skip that section by its table-of-contents title.
- **File names don't matter:** duplicates like `p15t (1).epub` and `p463 (1).epub` are identified correctly from metadata.

### Content decisions (2026-12-20)

Dropped from ingestion, and moved to `backend/data/excluded/` (ingestion reads only the top level of `backend/data/`):

- **Pub 1040:** tax and EIC tables with almost no text.
- **Business and specialist publications**, which are outside personal finance and would add near-misses to search: 15-T, 510 (excise), 515, 541 (partnerships), 938 (REMICs), 1099, 1212, 1544.

That leaves 38 publications to ingest. To add one back, move it from `excluded/` to `backend/data/`.

### Other changes

- **Frontend:** `frontend/src/sections.ts` only knows Publication 17 chapters. Take section names and publication titles from the chunk metadata the API returns.
- **API:** include the new metadata in the sources it returns.
- **Evaluation:** add test questions for the new publications to `eval.json`, since more documents means more near-misses in search. Include questions answered only by a data table (e.g. "what's the standard deduction for a single filer over 65?") or a figure (e.g. "is my Roth IRA distribution qualified?").

### Things to watch

- **Tax years differ:** most publications are for 2025, but some are much older (e.g. Pub 556 is from 2013, Pub 597 from 2015). Show the tax year with sources.
- **New editions:** some 2026 editions are already posted. Re-run ingestion early each year.
- **Ingest ahead of time:** run it when building the image or once per tax year, never per question.

## Later steps (Path 1)

1. Conversations: the backend accepts the whole conversation, and the sidebar lists conversations instead of single answers.
2. Settle decisions 1 and 4–7 above.
3. Streaming.
4. Extended evaluation.
