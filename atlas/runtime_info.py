"""Read-only interpreter hints. No project imports, subprocesses or dependency resolution."""
import configparser
import re
import stat
import sys

from .index import is_link
from .registry import fingerprint

try:
    import tomllib
except ImportError:  # The source launcher still supports 3.10.
    tomllib=None

MANIFESTS=("pyproject.toml","setup.cfg","setup.py","requirements.txt","requirements-dev.txt",
           "environment.yml","environment.yaml","Pipfile","tox.ini","Dockerfile")
LOCKS=("uv.lock","poetry.lock","pdm.lock","Pipfile.lock","pylock.toml","conda-lock.yml",
       "requirements.lock")
HINTS=(".python-version","pyproject.toml","Pipfile","setup.cfg",".venv/pyvenv.cfg","venv/pyvenv.cfg")
LIMIT=256*1024
CLAUSE=re.compile(r"(>=|<=|==|!=|~=|<|>|\^)?\s*([0-9]{1,3}(?:\.[0-9]{1,3}){0,2})(\.\*)?")


def compare(host,spec):
    """Return a hint for common release constraints, never a dependency solver result."""
    if not isinstance(spec,str) or len(spec)>128:
        return "unknown"
    fits=True
    for clause in spec.split(","):
        match=CLAUSE.fullmatch(clause.strip())
        if not match:
            return "unknown"
        op,digits,wildcard=match.groups()
        nums=tuple(int(n) for n in digits.split("."))
        required=nums+(0,)*(3-len(nums))
        if wildcard:
            if op not in ("==","!="):
                return "unknown"
            ok=(host[:len(nums)]==nums)==(op=="==")
        elif not op:
            ok=host[:len(nums)]==nums
        elif op in ("~=","^"):
            if op=="~=" and len(nums)<2:
                return "unknown"
            prefix=len(nums)-1 if op=="~=" else next((i+1 for i,n in enumerate(nums) if n),len(nums))
            ok=host>=required and host[:prefix]==nums[:prefix]
        else:
            ok={">":host>required,"<":host<required,"==":host==required,
                ">=":host>=required,"<=":host<=required,"!=":host!=required}[op]
        fits=fits and ok
    return "matches" if fits else "different"


def _toml(text,section,key):
    if tomllib:
        current=tomllib.loads(text)
        for k in section.split("."):
            if not isinstance(current,dict):
                return None
            current=current.get(k)
        return current.get(key) if isinstance(current,dict) else None
    # On Python 3.10 accept literal single-line entries in plain sections only.
    # Never interpret quoted table names, interpolation or multiline strings.
    if '"""' in text or "'''" in text:
        raise ValueError("Multiline TOML requires 3.11+")
    active=False
    found=None
    for line in text.split("\n"):
        line=line.strip()
        if line.startswith("["):
            active=line.partition("#")[0].strip()=="["+section+"]"
        elif active and line.partition("=")[0].strip()==key:
            value=re.fullmatch(r"""(['"])([^'"]*)\1\s*(?:#.*)?""",line.partition("=")[2].strip())
            if found is not None or not value:
                raise ValueError("Ambiguous TOML value")
            found=value.group(2)
    return found


def _values(name,text):
    if name==".python-version":
        return [("python",text.strip())]
    if name=="pyproject.toml":
        return [("project.requires-python",_toml(text,"project","requires-python")),
                ("tool.poetry.dependencies.python",_toml(text,"tool.poetry.dependencies","python"))]
    if name=="Pipfile":
        return [(key,_toml(text,"requires",key)) for key in ("python_version","python_full_version")]
    parser=configparser.ConfigParser(interpolation=None)
    if name=="setup.cfg":
        parser.read_string(text)
        return [("python_requires",parser.get("options","python_requires",fallback=None))]
    parser.read_string("[env]\n"+text)
    return [("version",parser.get("env","version",fallback=None))]


def report(index):
    host=tuple(sys.version_info[:3])
    constraints=[]
    unreadable=[]
    seen=[]
    for name in dict.fromkeys(MANIFESTS+LOCKS+HINTS):
        path=index.root/name
        try:
            if path.parent!=index.root and is_link(path.parent):
                continue
            if is_link(path) or not stat.S_ISREG(path.lstat().st_mode):
                continue
            seen.append(name)
            if name not in HINTS:
                continue
            with path.open("rb") as f:
                raw=f.read(LIMIT+1)
            if len(raw)>LIMIT:
                raise ValueError("Environment hint too large")
            for field,value in _values(name,raw.decode("utf-8-sig")):
                if value is None:
                    continue
                state=compare(host,value)
                # Version fields can contain private paths, URLs and arbitrary text.
                spec=value.strip() if state!="unknown" else ""
                constraints.append(dict(file=name,field=field,spec=spec,state=state))
        except FileNotFoundError:
            continue
        except (OSError,ValueError,configparser.Error,RecursionError):
            unreadable.append(name)
    states={r["state"] for r in constraints}
    version=("different" if "different" in states else
             "matches" if states=={"matches"} and not unreadable else "unknown")
    data=dict(host=".".join(map(str,host)),version=version,constraints=constraints,
              manifests=[p for p in MANIFESTS if p in seen],locks=[p for p in LOCKS if p in seen],
              unreadable=unreadable,warnings=len(index.stats["warnings"]),tested=False,
              snapshot=index.stats["snapshot"])
    return dict(data,stamp=fingerprint(data))
