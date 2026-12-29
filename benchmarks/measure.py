"""Offline pilot. Labels and measurement code stay outside the product."""


def score(data):
    positive = hits = related_hits = related_total = negative = false_answers = 0
    rr = 0.0
    for row in data:
        expected, ids = row["expected"], row["ids"]
        if expected is None:
            negative += 1
            false_answers += bool(ids)
            continue
        positive += 1
        if expected in ids:
            hits += 1
            rr += 1 / (ids.index(expected) + 1)
        related_hits += len(set(row["related"]) & set(ids))
        related_total += len(row["related"])
    return dict(positive=positive, hits=hits, reciprocal_rank=rr / max(1, positive),
                related_hits=related_hits, related_total=related_total,
                negative=negative, false_answers=false_answers)
