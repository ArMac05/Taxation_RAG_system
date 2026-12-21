"""
Evaluate retrieval against eval.json.

For each question, the top-k retrieved chunks are checked for:
  - phrase hit:      a chunk contains the expected phrase (the main measure)
  - publication hit: a chunk comes from one of the expected publications, or
                     records one in `also_in` (deduplication keeps one copy of
                     passages shared between publications)
  - rank:            position of the first chunk containing the phrase,
                     summarised as mean reciprocal rank (MRR: 1.0 = always first)

Usage: python eval.py [hybrid|vector|keyword]
"""
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import TypedDict

from ask import TOP_k, collection, retrieve_chunks
from textnorm import normalize


class EvalItem(TypedDict):
    question: str
    expected_phrase: str
    expected_pubs: list[str]
    kind: str            # "natural" | "exact_term" | "table" | "figure"


def phrases_in_database(items: list[EvalItem]) -> set[str]:
    """Expected phrases that appear in at least one stored chunk."""
    docs: list[str] = [normalize(d) for d in collection.get(include=["documents"])["documents"] or []]
    return {i["expected_phrase"] for i in items
            if any(normalize(i["expected_phrase"]) in d for d in docs)}


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "hybrid"
    if mode not in ("hybrid", "vector", "keyword"):
        raise SystemExit("usage: python eval.py [hybrid|vector|keyword]")
    print(f"Search mode: {mode}\n")

    items: list[EvalItem] = json.loads(Path("eval.json").read_text())
    present = phrases_in_database(items)

    by_kind: dict[str, list[tuple[bool, bool, float]]] = defaultdict(list)
    for item in items:
        chunks = retrieve_chunks(item["question"], k=TOP_k, mode=mode)  # type: ignore[arg-type]
        phrase = normalize(item["expected_phrase"])

        ranks = [r for r, c in enumerate(chunks, start=1) if phrase in normalize(c["text"])]
        phrase_ok = bool(ranks)
        reciprocal = 1.0 / ranks[0] if ranks else 0.0

        expected = set(item["expected_pubs"])
        pub_ok = any(
            c.get("pub_id") in expected
            or expected & set(filter(None, c.get("also_in", "").split(", ")))
            for c in chunks
        )
        by_kind[item["kind"]].append((phrase_ok, pub_ok, reciprocal))

        warn = "" if item["expected_phrase"] in present else "  <- phrase not in database!"
        rank = f"rank {ranks[0]:>2}" if ranks else "rank  -"
        print(f"[phrase {'OK ' if phrase_ok else 'MISS'}] [pub {'OK ' if pub_ok else 'MISS'}] "
              f"[{rank}] ({item['kind']}) {item['question']}{warn}")

    def summary(label: str, rows: list[tuple[bool, bool, float]]) -> None:
        n = len(rows)
        phrase = sum(r[0] for r in rows)
        pub = sum(r[1] for r in rows)
        mrr = sum(r[2] for r in rows) / n
        print(f"{label:<12} n={n:<3} phrase {phrase:>2}/{n} = {phrase / n:>4.0%}   "
              f"pub {pub:>2}/{n} = {pub / n:>4.0%}   MRR {mrr:.2f}")

    print(f"\nTop {TOP_k} results")
    for kind, rows in sorted(by_kind.items()):
        summary(kind, rows)
    summary("ALL", [r for rows in by_kind.values() for r in rows])

    missing = [i["question"] for i in items if i["expected_phrase"] not in present]
    if missing:
        print(f"\n{len(missing)} expected phrase(s) aren't in the database, so no search can find them.")


if __name__ == "__main__":
    main()
