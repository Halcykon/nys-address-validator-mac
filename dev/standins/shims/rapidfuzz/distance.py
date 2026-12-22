from ._impl import jw as _jw, lev as _lev
class JaroWinkler:
    @staticmethod
    def normalized_similarity(a, b, **k): return _jw(a, b)
class Levenshtein:
    @staticmethod
    def distance(a, b, **k): return _lev(a, b)
