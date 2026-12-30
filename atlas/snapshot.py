"""Run a complete projection against one registered SQLite generation."""
from functools import wraps


def current(index):
    from .registry import fingerprint, generation, TICKETS
    marker = index.db.execute("SELECT value FROM metadata WHERE key='registration'").fetchone()
    if (not marker or marker[0]!=fingerprint([index.stats["snapshot"],TICKETS])
            or generation(index.db)!=index.stats["epoch"]):
        raise ValueError("Stale workspace")


def consistent(fn):
    @wraps(fn)
    def checked(index,*args,**kwargs):
        if index.db.in_transaction:
            current(index)
            return fn(index,*args,**kwargs)
        with index.db:
            index.db.execute("BEGIN")
            current(index)
            return fn(index,*args,**kwargs)
    return checked
