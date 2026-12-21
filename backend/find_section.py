import sys
from collections import Counter
from pathlib import Path

from config import DATA_DIR
from ingest import load_epub


def main() -> None:
    """Show which publication, file and section contain a phrase."""
    phrase:str = " ".join(sys.argv[1:]).lower()
    for path in sorted(Path(DATA_DIR).glob("*.epub")):
        pub, blocks = load_epub(path)
        hits:Counter[tuple[str, str]] = Counter()
        for b in blocks:
            count:int = b.text.lower().count(phrase)
            if count:
                hits[(b.file, " > ".join(b.section_path))] += count
        for (file, section), count in hits.items():
            print(f"{pub.pub_id} | {file} | {section}: {count} match(es)")


if __name__ == "__main__":
    main()
