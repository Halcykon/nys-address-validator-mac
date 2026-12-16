def metaphone(t):
    t=t.upper()
    return t[:1]+"".join(ch for ch in t[1:] if ch not in "AEIOUYHW")
