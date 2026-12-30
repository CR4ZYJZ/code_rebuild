"""Run with python -m examples.dispatch_demo [database.sqlite]."""
from contextlib import closing
import json
from pathlib import Path
import sys

from .engine import Engine


def exercise(path):
    with closing(Engine(path)) as engine:
        a,b = engine.start(3,failures=2),engine.start(3)
        engine.step(a)
        engine.insert(a,"double","log","operator")
        engine.remove(a,"log","operator")
        engine.insert(a,"double","log","operator")
        engine.insert(a,"log","human","operator")
        if engine.run(a)["status"]!="waiting" or engine.run(b)["status"]!="completed":
            raise ValueError
    with closing(Engine(path)) as engine:
        engine.decide(a,True,"reviewer")
        if engine.run(a)["status"]!="failed":
            raise ValueError
    with closing(Engine(path)) as engine:
        engine.retry(a,"operator")
        engine.run(a)
        return [dict(state=engine.get(k),events=engine.audit(k)) for k in (a,b)]


if __name__=="__main__":
    path = Path(sys.argv[1] if len(sys.argv)>1 else "demo.sqlite")
    print(json.dumps(exercise(path),indent=2))
