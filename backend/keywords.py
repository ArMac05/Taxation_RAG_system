import re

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