from ._impl import ratio as _r
def token_sort_ratio(a, b, **k):
    return 100.0*_r(" ".join(sorted(a.split()))," ".join(sorted(b.split())))
