def extract(q, choices, scorer=None, limit=5, score_cutoff=None, **k):
    out=[]
    for i,c in enumerate(choices):
        s=scorer(q,c)
        if score_cutoff is None or s>=score_cutoff: out.append((c,s,i))
    out.sort(key=lambda t:-t[1])
    return out if limit is None else out[:limit]
def extractOne(q, choices, scorer=None, score_cutoff=None, **k):
    r=extract(q,choices,scorer=scorer,limit=1,score_cutoff=score_cutoff)
    return r[0] if r else None
