"""
Ingest every IRS EPUB in DATA_DIR into the vector database.

Each EPUB is parsed by its own structure, not its file name:
  - package metadata  -> publication ID, title and edition
  - spine             -> which content files to read, in reading order
                         (tax and EIC tables are non-linear, so they're skipped)
  - table of contents -> the section each piece of text belongs to
  - headings          -> where chunks start
Tables become one labelled line per row, and figures are indexed by their alt text.
Chunk sizes are counted in embedding-model tokens.
"""
import re
import sqlite3
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

import chromadb
import numpy as np
from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from sentence_transformers import SentenceTransformer

from config import (
    CHUNK_OVERLAP_TOKENS,
    CHUNK_TOKENS,
    COLLECTION,
    DATA_DIR,
    DEDUP_SIMILARITY,
    DIGEST_PUBS,
    EMBED_MODEL,
    KEYWORD_DB,
    MAX_SECTION_PASSAGES,
)

NS: dict[str, str] = {
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
}

# Content files that are in the reading order but useless for search
SKIP_FILE_PATTERNS: tuple[str, ...] = ("_cover_", "-index")

# Table-of-contents sections to leave out. Boilerplate repeated across
# publications (e.g. "How To Get Tax Help") is handled by deduplication instead.
SKIP_SECTION_TITLES: tuple[str, ...] = ("inside cover", "index")

# A heading only starts a new chunk once the current one has this many tokens,
# so tiny subsections merge with the next one instead of becoming one-line chunks
MIN_CHUNK_TOKENS:int = 50

# Data tables at least this long, made mostly of numbers, are lookup tables
# (e.g. Pub 939's actuarial tables). Like the tax tables, they retrieve badly
# and crowd out real answers, so they're left out.
LOOKUP_TABLE_MIN_ROWS:int = 40
LOOKUP_TABLE_NUMERIC_SHARE:float = 0.8

# Images whose alt text is shorter than this are icons ("Caution", "Tip"), not figures
MIN_FIGURE_ALT_CHARS:int = 40

BLOCK_TAGS: frozenset[str] = frozenset({
    "div", "p", "ul", "ol", "li", "dl", "dt", "dd", "table", "blockquote",
    "section", "article", "aside", "header", "footer", "figure", "figcaption",
    "pre", "nav", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "body",
    "thead", "tbody", "tfoot", "tr", "td", "th",
})
HEADING_TAGS: frozenset[str] = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})

# Titles the IRS styles to look like headings without marking them as headings, mostly in
# the 1040 Instructions ("Part IV No Tax on Car Loan Interest"). The numbers are their
# level, like the 1 in h1: smaller is further out.
STYLED_HEADINGS: dict[str, int] = {"section-head": -1, "subsect-head": 0, "hd1-hd": 1, "hd2-hd": 2}
MAX_STYLED_HEADING_CHARS:int = 120   # longer ones contain text too, so read them as text


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------

@dataclass
class Publication:
    pub_id: str          # e.g. "p17", "p590-a", "i1040"
    title: str           # e.g. "Publication 17 (2025), Your Federal Income Tax"
    edition: str         # e.g. "2025" or "Rev. December 2025"
    url: str             # IRS web page for the publication
    source_file: str     # EPUB file name in DATA_DIR


@dataclass
class Block:
    kind: str            # "section" | "heading" | "text"
    text: str = ""
    section_path: list[str] = field(default_factory=list)
    anchor: str = ""     # IRS anchor of the current section, for deep links
    file: str = ""       # content file inside the EPUB
    parents: list[str] = field(default_factory=list)   # for a heading: those above it, outermost first


@dataclass
class Chunk:
    text: str
    file: str
    section_path: list[str]
    heading: str
    anchor: str
    heading_path: tuple[str, ...] = ()   # the headings it's under, ending with its own


INVISIBLE_CHARS = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")


def clean(text: str) -> str:
    """Remove zero-width characters and collapse all whitespace to single spaces."""
    return re.sub(r"\s+", " ", INVISIBLE_CHARS.sub("", text)).strip()


# ---------------------------------------------------------------------------
# EPUB structure: metadata, spine, table of contents
# ---------------------------------------------------------------------------

def read_package(z: zipfile.ZipFile) -> tuple[str, ET.Element]:
    """Return the package file's path and its parsed XML."""
    container = ET.fromstring(z.read("META-INF/container.xml"))
    rootfile = container.find(".//container:rootfile", NS)
    if rootfile is None:
        raise ValueError("container.xml has no rootfile")
    opf_path: str = rootfile.get("full-path", "")
    return opf_path, ET.fromstring(z.read(opf_path))


def web_slug(epub_path: Path, uid: str) -> str:
    """
    Slug for the IRS web page, e.g. "p590a" or "i1040gi".
    IRS download names already match the web pages, so prefer the file name
    (minus browser suffixes like " (1)"); otherwise derive it from the ID.
    """
    stem: str = re.sub(r"\s*\(\d+\)$", "", epub_path.stem).lower()
    if re.fullmatch(r"[pi]\d+[a-z]*", stem):
        return stem
    return uid.lower().replace("-", "")


def read_publication(epub_path: Path, package: ET.Element) -> Publication:
    uid_attr: str = package.get("unique-identifier", "")
    uid: str = clean(uid_attr) or epub_path.stem
    title_el = package.find("opf:metadata/dc:title", NS)
    title: str = clean(title_el.text or "") if title_el is not None else uid

    edition_match = re.search(r"\(([^)]*\d{4}[^)]*)\)", title)
    edition: str = clean(edition_match.group(1)) if edition_match else ""

    slug: str = web_slug(epub_path, uid)
    kind: str = "instructions" if slug.startswith("i") else "publications"
    return Publication(
        pub_id=uid.lower(),
        title=title,
        edition=edition,
        url=f"https://www.irs.gov/{kind}/{slug}",
        source_file=epub_path.name,
    )


def content_files(package: ET.Element) -> tuple[list[str], set[str], str | None]:
    """
    Return (linear content files in reading order, non-linear files, navigation document).
    Paths are relative to the package file.
    """
    manifest: dict[str, ET.Element] = {
        item.get("id", ""): item
        for item in package.findall("opf:manifest/opf:item", NS)
    }
    nav_href: str | None = next(
        (i.get("href") for i in manifest.values()
         if "nav" in (i.get("properties") or "").split()),
        None,
    )

    files: list[str] = []
    nonlinear: set[str] = set()
    for ref in package.findall("opf:spine/opf:itemref", NS):
        item = manifest.get(ref.get("idref", ""))
        if item is None:
            continue
        href: str = item.get("href", "")
        if ref.get("linear") == "no":           # tax and EIC tables
            nonlinear.add(href)
            continue
        if href == nav_href or "nav" in (item.get("properties") or "").split():
            continue
        if any(p in href for p in SKIP_FILE_PATTERNS):
            continue
        files.append(href)
    return files, nonlinear, nav_href


def read_toc(z: zipfile.ZipFile, base: PurePosixPath, nav_href: str | None
             ) -> dict[tuple[str, str], list[str]]:
    """
    Map (content file, anchor) -> section path, e.g.
    ("pub-17_chap_1.xhtml", "") -> ["Part One. The Income Tax Return", "1. Filing Information"].
    An empty anchor means the entry points at the whole file.
    """
    if nav_href is None:
        return {}
    soup = BeautifulSoup(z.read(str(base / nav_href)), "html.parser")
    toc = soup.find("nav", attrs={"epub:type": "toc"}) or soup.find("nav")
    if not isinstance(toc, Tag):
        return {}

    entries: dict[tuple[str, str], list[str]] = {}

    def walk(ol: Tag, parents: list[str]) -> None:
        for li in ol.find_all("li", recursive=False):
            a = li.find("a", recursive=False)
            path: list[str] = parents
            if isinstance(a, Tag):
                title: str = clean(a.get_text())
                path = parents + [title]
                href: str = str(a.get("href", ""))
                file, _, anchor = href.partition("#")
                entries[(file, anchor)] = path
            for child in li.find_all("ol", recursive=False):
                walk(child, path)

    for ol in toc.find_all("ol", recursive=False):
        walk(ol, [])
    return entries


# ---------------------------------------------------------------------------
# Content: turn XHTML into a flat list of blocks
# ---------------------------------------------------------------------------

def span(cell: Tag, attr: str) -> int:
    """colspan/rowspan as an int; the IRS files use rowspan="0", which we treat as 1."""
    try:
        return max(1, int(str(cell.get(attr, "1"))))
    except ValueError:
        return 1


def table_rows(table: Tag) -> list[list[str]]:
    """Read a table into a grid of cell texts, filling rowspan/colspan."""
    grid: list[list[str]] = []
    pending: dict[int, tuple[str, int]] = {}   # column -> (text, rows left)

    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not table:   # skip nested tables' rows
            continue
        row: list[str] = []
        cells = [c for c in tr.find_all(["td", "th"], recursive=False)]
        col = 0
        cell_i = 0
        while cell_i < len(cells) or col in pending:
            if col in pending:
                text, left = pending[col]
                row.append(text)
                if left > 1:
                    pending[col] = (text, left - 1)
                else:
                    del pending[col]
                col += 1
                continue
            cell = cells[cell_i]
            cell_i += 1
            text = clean(cell.get_text(" "))
            colspan = span(cell, "colspan")
            rowspan = span(cell, "rowspan")
            for _ in range(colspan):
                row.append(text)
                if rowspan > 1:
                    pending[col] = (text, rowspan - 1)
                col += 1
        if any(row):
            grid.append(row)
    return grid


def is_lookup_table(rows: list[list[str]]) -> bool:
    """A long table whose cells are mostly numbers."""
    if len(rows) < LOOKUP_TABLE_MIN_ROWS:
        return False
    cells = [c for r in rows for c in r if c]
    numeric = sum(bool(re.fullmatch(r"[\d$.,%()\s\-–—*]+", c)) for c in cells)
    return bool(cells) and numeric / len(cells) >= LOOKUP_TABLE_NUMERIC_SHARE


def table_to_lines(table: Tag) -> list[str] | None:
    """
    Convert a data table to one labelled line per row:
      "IF your filing status is...: single | AND ... you were...: under 65 | ...: $15,750"
    Returns None for layout tables (a single column), whose content is read as normal text.
    """
    grid = table_rows(table)
    width = max((len(r) for r in grid), default=0)
    if width < 2 or len(grid) < 2:
        return None

    # Rows with one value across every column are titles, not column headers
    titles: list[str] = []
    while len(grid) > 2 and len({c for c in grid[0] if c}) == 1:
        titles.append(next(c for c in grid[0] if c))
        grid = grid[1:]

    if is_lookup_table(grid[1:]):
        return []

    header = grid[0] + [""] * (width - len(grid[0]))
    lines: list[str] = []
    for row in grid[1:]:
        row = row + [""] * (width - len(row))
        parts: list[str] = []
        prev: str | None = None
        for label, value in zip(header, row):
            if not value or value == prev:      # skip blanks and colspan repeats
                continue
            prev = value
            parts.append(f"{label}: {value}" if label and label != value else value)
        if parts:
            lines.append(" | ".join(parts))
    caption = table.find("caption")
    if isinstance(caption, Tag) and clean(caption.get_text()):
        titles.insert(0, clean(caption.get_text()))
    return titles + lines


def heading_level(tag: Tag) -> int | None:
    """How deep a heading is (h1 -> 1), or None if this isn't a heading."""
    name: str = tag.name.lower()
    if name in HEADING_TAGS:
        return int(name[1])
    if name == "div":
        for css_class in tag.get("class") or []:
            if css_class in STYLED_HEADINGS and len(clean(tag.get_text(" "))) <= MAX_STYLED_HEADING_CHARS:
                return STYLED_HEADINGS[css_class]
    return None


def extract_blocks(soup: BeautifulSoup, file: str,
                   toc: dict[tuple[str, str], list[str]],
                   skip_links: set[str]) -> list[Block]:
    """
    Walk one content file in document order and emit blocks.
    Links into skipped files (e.g. the tax table's "At least 15,000 But less
    than 20,000" index) are left out with the files they point to.
    """
    anchors: dict[str, list[str]] = {a: p for (f, a), p in toc.items() if f == file and a}
    blocks: list[Block] = []
    buffer: list[str] = []
    state = {"path": toc.get((file, ""), []), "anchor": ""}
    open_headings: list[tuple[int, str]] = []   # (level, text) of the headings we're under

    def emit(kind: str, text: str) -> None:
        text = clean(text)
        if text:
            blocks.append(Block(kind, text, list(state["path"]), state["anchor"], file))

    def flush() -> None:
        if buffer:
            emit("text", " ".join(buffer))
            buffer.clear()

    def walk(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                if child.strip():
                    buffer.append(str(child))
                continue
            if not isinstance(child, Tag):
                continue

            name: str = child.name.lower()
            node_id = child.get("id")
            if isinstance(node_id, str) and node_id in anchors:
                flush()
                state["path"] = anchors[node_id]
                state["anchor"] = node_id
                blocks.append(Block("section", "", list(state["path"]), node_id, file))

            if name in {"script", "style", "head"}:
                continue
            if name == "a" and str(child.get("href", "")).partition("#")[0] in skip_links:
                continue
            if name == "img":
                alt: str = clean(str(child.get("alt", "")))
                if len(alt) >= MIN_FIGURE_ALT_CHARS:
                    flush()
                    emit("text", f"[Figure] {alt}")
                continue
            if name == "br":
                buffer.append(" ")
                continue
            level = heading_level(child)
            if level is not None:
                flush()
                text = clean(child.get_text(" "))
                if text:
                    while open_headings and open_headings[-1][0] >= level:
                        open_headings.pop()
                    emit("heading", text)
                    blocks[-1].parents = [t for _, t in open_headings]
                    open_headings.append((level, text))
                continue
            if name == "table":
                lines = table_to_lines(child)
                if lines is None:
                    walk(child)                 # layout table: read as normal text
                else:
                    flush()
                    for line in lines:
                        emit("text", line)
                continue
            if name in BLOCK_TAGS:
                flush()
                walk(child)
                flush()
            else:                               # inline: span, a, b, i, sup...
                walk(child)

    body = soup.body or soup
    walk(body)
    flush()
    return blocks


def is_skipped(path: list[str]) -> bool:
    return any(t.lower() in SKIP_SECTION_TITLES for t in path)


# ---------------------------------------------------------------------------
# Chunking, measured in embedding-model tokens
# ---------------------------------------------------------------------------

class Chunker:
    def __init__(self, tokenizer, max_seq_length: int,
                 size: int = CHUNK_TOKENS, overlap: int = CHUNK_OVERLAP_TOKENS) -> None:
        self.tok = tokenizer
        # 2 tokens are reserved for the model's special start/end tokens
        self.hard_cap: int = max_seq_length - 2
        self.size: int = min(size, self.hard_cap)
        self.overlap: int = overlap

    def count(self, text: str) -> int:
        return len(self.tok.encode(text, add_special_tokens=False, verbose=False))

    def split_long(self, text: str) -> list[str]:
        """Split text longer than the chunk size by sentence, then by word."""
        if self.count(text) <= self.size:
            return [text]
        pieces: list[str] = []
        for sentence in re.split(r"(?<=[.!?;:])\s+", text):
            if self.count(sentence) <= self.size:
                pieces.append(sentence)
                continue
            words: list[str] = []
            for word in sentence.split():
                if words and self.count(" ".join(words + [word])) > self.size:
                    pieces.append(" ".join(words))
                    words = []
                words.append(word)
            if words:
                pieces.append(" ".join(words))
        return pieces

    def chunk_section(self, blocks: list[Block]) -> list[Chunk]:
        """
        Pack one section's blocks into chunks of up to `size` tokens.
          - A heading starts a new chunk, unless the current chunk is still
            under MIN_CHUNK_TOKENS (tiny subsections merge with the next one).
          - When a chunk fills up, the next one repeats the latest heading and
            carries over the last ~`overlap` tokens of text.
        """
        if not blocks:
            return []
        first = blocks[0]
        chunks: list[Chunk] = []
        units: list[tuple[str, int, bool]] = []   # (text, tokens, is_heading)
        latest_heading = ""
        latest_path: tuple[str, ...] = ()
        path: tuple[str, ...] = ()                # of the current chunk: its first heading

        def used() -> int:
            return sum(n for _, n, _ in units)

        def has_text() -> bool:
            return any(not h for _, _, h in units)

        def close() -> None:
            nonlocal units, path
            if has_text():
                label = next((t for t, _, h in units if h), latest_heading)
                chunks.append(Chunk(
                    text="\n".join(t for t, _, _ in units),
                    file=first.file,
                    section_path=first.section_path,
                    heading=label,
                    anchor=first.anchor,
                    heading_path=path or latest_path,
                ))
            units, path = [], ()

        for block in blocks:
            if block.kind == "heading":
                if has_text() and used() >= MIN_CHUNK_TOKENS:
                    close()
                latest_heading = block.text
                latest_path = (*block.parents, block.text)
                path = path or latest_path
                units.append((block.text, self.count(block.text), True))
                while used() > self.size and len(units) > 1:
                    units.pop(0)                  # absurdly long run of headings
                continue

            for piece in self.split_long(block.text):
                n = self.count(piece)
                if has_text() and used() + n > self.size:
                    tail: list[tuple[str, int, bool]] = []
                    for unit in reversed(units):
                        if unit[2] or sum(k for _, k, _ in tail) + unit[1] > self.overlap:
                            break
                        tail.insert(0, unit)
                    close()
                    if latest_heading:
                        units.append((latest_heading, self.count(latest_heading), True))
                    units.extend(tail)
                    while units and used() + n > self.size:
                        units.pop(0)              # drop context before dropping content
                units.append((piece, n, False))
        close()
        return chunks

    def chunk_blocks(self, blocks: list[Block]) -> list[Chunk]:
        """Group blocks by section (never crossing a section boundary) and chunk each."""
        chunks: list[Chunk] = []
        current: list[Block] = []
        for block in blocks:
            if block.kind == "section":
                chunks.extend(self.chunk_section(current))
                current = []
                continue
            if is_skipped(block.section_path):
                continue
            current.append(block)
        chunks.extend(self.chunk_section(current))
        return chunks


# ---------------------------------------------------------------------------
# One EPUB -> chunks with metadata
# ---------------------------------------------------------------------------

def load_epub(epub_path: Path) -> tuple[Publication, list[Block]]:
    """Parse one EPUB into its publication info and content blocks."""
    with zipfile.ZipFile(epub_path) as z:
        opf_path, package = read_package(z)
        base = PurePosixPath(opf_path).parent
        pub = read_publication(epub_path, package)
        files, nonlinear, nav_href = content_files(package)
        toc = read_toc(z, base, nav_href)

        blocks: list[Block] = []
        for file in files:
            soup = BeautifulSoup(z.read(str(base / file)), "html.parser")
            # Every file starts as its own section, so chunks never span files
            blocks.append(Block("section", "", toc.get((file, ""), []), "", file))
            blocks.extend(extract_blocks(soup, file, toc, nonlinear))
    return pub, blocks


def chunk_metadata(pub: Publication, c: Chunk) -> dict[str, str]:
    return {
        # "section" keeps its old meaning (content file name) so ask.py,
        # eval.py and the frontend keep working until the API is updated
        "section": c.file,
        "pub_id": pub.pub_id,
        "pub_title": pub.title,
        "edition": pub.edition,
        "toc_path": " > ".join(c.section_path),
        "heading": c.heading,
        "url": f"{pub.url}#{c.anchor}" if c.anchor else pub.url,
        "source_file": pub.source_file,
        "also_in": "",   # other publications with the same passage (set by deduplicate)
        "section_title": "",   # for a passage that opens a section: its title, and the
        "section_rest": "",    # IDs of the passages below it (set by link_sections)
    }


# ---------------------------------------------------------------------------
# Deduplication across publications
# ---------------------------------------------------------------------------

KEY_FIGURE = re.compile(r"\$\d[\d,]*(?:\.\d+)?|\b(?:19|20)\d\d\b|\b\d+(?:\.\d+)?%")


def key_figures(text: str) -> frozenset[str]:
    """Dollar amounts, years and percentages, e.g. {"$15,750", "2025", "85%"}."""
    return frozenset(f.rstrip(",.") for f in KEY_FIGURE.findall(text))


def deduplicate(embeddings: np.ndarray, pub_ids: list[str], texts: list[str],
                threshold: float = DEDUP_SIMILARITY,
                digest_pubs: tuple[str, ...] = DIGEST_PUBS,
                block: int = 2000) -> tuple[list[int], dict[int, set[str]]]:
    """
    Find chunks that are near-copies of a chunk in another publication.

    Chunks are visited specialist publications first, then digest guides
    (Pub 17 etc.), so a passage shared by Pub 501 and Pub 17 keeps Pub 501's copy.
    A chunk is dropped when a kept chunk from another publication is at least
    `threshold` similar AND has the same dollar amounts, years and percentages.
    The embedding model barely notices a changed year or amount, so without the
    second test Pub 17's 2025 text would merge with Pub 915's 2026 edition.
    Copies within one publication are left alone.

    Returns (indexes to keep, kept index -> other publications it appears in).
    """
    vecs = embeddings / np.linalg.norm(embeddings, axis=1, keepdims=True)
    pubs = np.array(pub_ids)

    # Similar pairs across publications, computed in blocks to bound memory
    neighbours: dict[int, list[tuple[int, float]]] = {}
    for start in range(0, len(vecs), block):
        sims = vecs[start:start + block] @ vecs.T
        for row, i in enumerate(range(start, min(start + block, len(vecs)))):
            js = np.where((sims[row] >= threshold) & (pubs != pubs[i]))[0]
            figures = key_figures(texts[i])
            matches = [(int(j), float(sims[row, j])) for j in js
                       if key_figures(texts[j]) == figures]
            if matches:
                neighbours[i] = matches

    order = sorted(range(len(vecs)), key=lambda i: pub_ids[i] in digest_pubs)
    kept: set[int] = set()
    also_in: dict[int, set[str]] = {}
    for i in order:
        matches = [(j, s) for j, s in neighbours.get(i, []) if j in kept]
        if matches:
            j = max(matches, key=lambda m: m[1])[0]
            also_in.setdefault(j, set()).add(pub_ids[i])
        else:
            kept.add(i)
    return sorted(kept), also_in


def link_sections(ids: list[str], metadatas: list[dict[str, str]],
                  paths: list[tuple[str, ...]], limit: int = MAX_SECTION_PASSAGES) -> int:
    """
    For each passage that opens a section with others below it, store the section's title
    and the others' IDs, so search can add the whole section. Sections with more than
    `limit` passages are left alone. Returns how many passages open a section.
    """
    below: dict[tuple, list[str]] = {}
    for chunk_id, meta, path in zip(ids, metadatas, paths):
        for depth in range(1, len(path)):
            below.setdefault((meta["pub_id"], meta["section"], path[:depth]), []).append(chunk_id)
    linked = 0
    for meta, path in zip(metadatas, paths):
        rest = below.get((meta["pub_id"], meta["section"], path), []) if path else []
        if 0 < len(rest) <= limit:
            # "Part IV No Tax on Car Loan Interest": the number says nothing about the topic
            meta["section_title"] = re.sub(r"^(Part|Step|Chapter) [\dIVX]+\.?\s+", "", path[-1])
            meta["section_rest"] = ",".join(rest)
            linked += 1
    return linked


def build_keyword_index(ids: list[str], texts: list[str],
                        metadatas: list[dict[str, str]], path: str = KEYWORD_DB) -> None:
    """
    Write the keyword-search index: an SQLite FTS5 table ranked with BM25.
    The Porter stemmer lets "deduct" match "deductions"; the section path is
    indexed too, so "IRA" matches chunks under "Chapter 9. IRAs".
    """
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).unlink(missing_ok=True)          # start fresh each run
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE VIRTUAL TABLE chunks USING fts5("
            "id UNINDEXED, text, toc_path, tokenize='porter unicode61')"
        )
        db.executemany(
            "INSERT INTO chunks (id, text, toc_path) VALUES (?, ?, ?)",
            [(i, t, m["toc_path"]) for i, t, m in zip(ids, texts, metadatas)],
        )
        db.execute("INSERT INTO chunks(chunks) VALUES ('optimize')")


def main() -> None:
    epubs: list[Path] = sorted(Path(DATA_DIR).glob("*.epub"))
    if not epubs:
        raise SystemExit(f"No .epub files found in {DATA_DIR}/")

    model = SentenceTransformer(EMBED_MODEL)
    chunker = Chunker(model.tokenizer, model.max_seq_length)

    ids: list[str] = []
    texts: list[str] = []
    metadatas: list[dict[str, str]] = []
    heading_paths: list[tuple[str, ...]] = []
    seen_ids: dict[str, str] = {}

    for path in epubs:
        pub, blocks = load_epub(path)
        if pub.pub_id in seen_ids:
            raise SystemExit(
                f"{path.name} and {seen_ids[pub.pub_id]} are both {pub.pub_id}; "
                f"remove one from {DATA_DIR}/"
            )
        seen_ids[pub.pub_id] = path.name

        chunks = chunker.chunk_blocks(blocks)
        for i, c in enumerate(chunks):
            ids.append(f"{pub.pub_id}-{i:04d}")
            texts.append(c.text)
            metadatas.append(chunk_metadata(pub, c))
            heading_paths.append(c.heading_path)
        print(f"{pub.pub_id:<8} {len(chunks):>5} chunks  {pub.title}")

    longest: int = max(chunker.count(t) for t in texts)
    print(f"\n{len(texts)} chunks from {len(epubs)} publications "
          f"(longest {longest} tokens, model limit {chunker.hard_cap})")
    if longest > chunker.hard_cap:
        raise SystemExit("A chunk exceeds the embedding model's limit")

    vectors: np.ndarray = model.encode(texts, show_progress_bar=True)

    keep, also_in = deduplicate(vectors, [m["pub_id"] for m in metadatas], texts)
    for i, pubs in also_in.items():
        metadatas[i]["also_in"] = ", ".join(sorted(pubs))
    print(f"Removed {len(texts) - len(keep)} chunks that repeat another publication "
          f"(similarity >= {DEDUP_SIMILARITY}); {len(keep)} remain")
    ids = [ids[i] for i in keep]
    texts = [texts[i] for i in keep]
    metadatas = [metadatas[i] for i in keep]
    linked = link_sections(ids, metadatas, [heading_paths[i] for i in keep])
    print(f"{linked} passages open a section that can be added whole")
    embeddings = vectors[keep].tolist()

    client = chromadb.PersistentClient(path="db")
    try:
        client.delete_collection(COLLECTION)   # start fresh each run
    except Exception:
        pass
    col = client.create_collection(COLLECTION)

    batch: int = 5000                           # stay under ChromaDB's max batch size
    for start in range(0, len(texts), batch):
        end = start + batch
        col.add(
            ids=ids[start:end],
            documents=texts[start:end],
            embeddings=[list(map(float, e)) for e in embeddings[start:end]],
            metadatas=metadatas[start:end],  # type: ignore[arg-type]
        )
    print(f"Stored {len(texts)} chunks in the database")

    build_keyword_index(ids, texts, metadatas)
    print(f"Built the keyword index at {KEYWORD_DB}")


if __name__ == "__main__":
    main()
