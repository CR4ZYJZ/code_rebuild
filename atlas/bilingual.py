"""Local Chinese phrase expansion over existing identifier, document and body postings."""
from pathlib import Path


def lexicon(groups):
    terms={}
    rows=Path(__file__).with_name("glossary.txt").read_text(encoding="utf8").splitlines()
    for parts in [*groups,*(line.split() for line in rows)]:
        en={word for word in parts if word.isascii()}
        if en:
            for phrase in parts:
                if not phrase.isascii():
                    terms.setdefault(phrase,set()).update(en)
    return terms


def expand(query,terms):
    # Longest non-overlapping phrases keep compounds from voting twice.
    result={}
    pos=0
    while pos<len(query) and len(result)<16:
        for length in range(min(8,len(query)-pos),0,-1):
            word=query[pos:pos+length]
            if word in terms:
                result[word]=terms[word]
                pos+=length
                break
        else:
            pos+=1
    return result


def weight(phrases,name,qual,primary,docs,codes):
    value=0
    reasons=[]
    sites=set()
    credited=set()
    for phrase,alternatives in phrases.items():
        for points,fields in ((3.5,primary),(1.35,docs),(0.65,codes.keys())):
            common=alternatives & fields
            if common:
                word=min(common)
                reasons.append(phrase+" → "+word)
                if word not in credited:
                    value+=points
                    credited.add(word)
                if points==0.65:
                    sites.add(codes[word])
                break
    if value:
        # Compound identifiers provide a tie-break only for already grounded terms.
        value+=sum(.8 for word in credited if len(word)>=4 and word not in primary and word in name.lower())
        if name.startswith("_"):
            value*=0.68
        # Avoid matching a long chain of loosely related doc terms as a single strong title.
        value/=1+0.12*len(primary-credited)
    return value,reasons,sites
