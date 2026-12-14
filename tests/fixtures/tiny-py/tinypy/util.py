def merge(a, b):
    out = dict(a or {})
    out.update(b)
    return out
