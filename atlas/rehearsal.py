"""Preview and explicitly approve an offline pair of local Docker unittest runs."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from .index import digest, is_link
from .registry import fingerprint

WORKER=Path(__file__).with_name("rehearsal_worker.py").read_text(encoding="utf8")
SIDES=("baseline","candidate")
MAX_BYTES=128*1024*1024


def minimal_env():
    return {k:os.environ[k] for k in ("SYSTEMROOT","WINDIR","TEMP","TMP","TMPDIR","LANG") if k in os.environ}


def arguments(image):
    if not re.fullmatch("sha256:[0-9a-f]{64}",image):
        raise ValueError("Use an exact local Linux image ID")
    return ["run","-i","--rm","--pull=never","--network=none","--read-only",
            "--security-opt=no-new-privileges","--cap-drop=ALL","--user=65534:65534",
            "--cpus=1","--memory=1g","--pids-limit=96","--log-driver=none",
            "--tmpfs=/tmp:rw,nosuid,nodev,size=512m,mode=1777","--workdir=/tmp",
            "--entrypoint=python",image,"-I","-B","-X","utf8","-c",WORKER]


def _read(path,limit):
    if is_link(path) or not stat.S_ISREG(path.lstat().st_mode) or path.resolve()!=path:
        raise ValueError("Links and non-files are excluded")
    if path.stat().st_size>limit:
        raise ValueError("Input exceeds the review limit")
    with path.open("rb") as f:
        data=f.read(limit+1)
    if len(data)>limit:
        raise ValueError("Input exceeds the review limit")
    return data


def _bundle(root,wheels=False):
    if is_link(root) or root.resolve()!=root or not root.is_dir():
        raise ValueError("Select a local directory without links")
    remaining=MAX_BYTES
    hashes={}
    payload={}
    def fail(exc):
        raise exc
    for parent,dirs,files in os.walk(root,onerror=fail):
        if wheels and dirs:
            raise ValueError("Select a flat wheelhouse")
        for d in dirs:
            if is_link(Path(parent)/d):
                raise ValueError("Links are excluded")
        for name in sorted(files):
            file=Path(parent)/name
            rel=file.relative_to(root).as_posix()
            if (len(hashes)>=20000 or "\\" in rel or ":" in rel or len(rel)>1024 or
                    (not wheels and not (name.endswith(".py") or name=="node.json")) or
                    (wheels and not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.+!-]*\.whl",rel))):
                raise ValueError("Unexpected review file")
            data=_read(file,remaining)
            remaining-=len(data)
            hashes[rel]=digest(data)
            payload[rel]=base64.b64encode(data).decode("ascii")
    if not hashes:
        raise ValueError("No files")
    return fingerprint(hashes),payload


def _local(path):
    if str(path).startswith(("\\\\","//")):
        raise ValueError("Only local paths")
    return Path(path).absolute()


def _prepare(job,image,wheels):
    flags=arguments(image)
    folder=_local(job)
    manifest=json.loads(_read(folder/"manifest.json",8*1024*1024))
    if manifest.get("format")!="sandbox/2" or manifest.get("job")!=folder.name:
        raise ValueError("Not a sandbox job")
    hashes={}
    trees={}
    for side in SIDES:
        hashes[side],trees[side]=_bundle(folder/side)
    if (hashes!=manifest["hashes"] or hashes["baseline"]!=manifest.get("snapshot")
            or hashes["baseline"]==hashes["candidate"]):
        raise ValueError("Unapproved changes in the isolated pair")
    wheel_digest,packages=_bundle(_local(wheels),True) if wheels else ("",{})
    plan=dict(schema="unittest-docker/1",image=image,files={s:len(trees[s]) for s in SIDES},
              hashes=hashes,wheels=len(packages),wheelDigest=wheel_digest,recipe=fingerprint(flags),
              network="none",pull="never",mounts=[],suite="unittest discovery from copy root")
    return dict(plan,approval=fingerprint([folder.name,plan]),executed=False),trees,packages


def prepare(job,image,wheels=None):
    return _prepare(job,image,wheels)[0]


def check(raw):
    if len(raw)>2048:
        raise ValueError("Invalid receipt")
    data=json.loads(raw)
    if (not isinstance(data,dict) or set(data)!={"ran","failed","skipped","cases","python"}
            or not all(type(data[k])==int and data[k]>=0 for k in ("ran","failed","skipped"))
            or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}",data["python"])
            or not re.fullmatch("[0-9a-f]{64}",data["cases"])):
        raise ValueError("Invalid receipt")
    return data


def _container(image,body):
    # Fixed local endpoints, an empty CLI configuration, and no host mounts.
    if os.name=="nt":
        cli=Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Docker/Docker/resources/bin/docker.exe"
        endpoint="npipe:////./pipe/docker_engine"
    else:
        cli=Path("/usr/bin/docker")
        endpoint="unix:///var/run/docker.sock"
    if not cli.is_file():
        raise FileNotFoundError("Local Docker CLI not found")
    with tempfile.TemporaryDirectory() as tmp:
        prefix=[str(cli),"--config",tmp,"--host",endpoint]
        cid=Path(tmp)/"atlas.cid"
        flags=arguments(image)
        cmd=[*prefix,flags[0],"--cidfile",str(cid),*flags[1:]]
        env=minimal_env()
        with tempfile.TemporaryFile() as out:
            try:
                subprocess.run(cmd,input=body,timeout=180,check=True,cwd=tmp,env=env,
                               stdout=out,stderr=subprocess.DEVNULL)
            except (subprocess.TimeoutExpired,KeyboardInterrupt):
                if cid.is_file():
                    identifier=cid.read_text().strip()
                    if re.fullmatch("[0-9a-f]{64}",identifier):
                        subprocess.run([*prefix,"kill",identifier],cwd=tmp,env=env,timeout=15,
                                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                raise
            out.seek(0)
            return check(out.read(2049))


def execute(job,image,approval,wheels=None):
    plan,trees,packages=_prepare(job,image,wheels)
    if not approval or plan["approval"]!=approval:
        raise ValueError("Preview changed")
    results=dict(approval=approval,state="unverified")
    for side in SIDES:
        try:
            body=json.dumps(dict(files=trees[side],wheels=packages),separators=(",",":")).encode()
            results[side]=_container(image,body)
        except (subprocess.SubprocessError,OSError,ValueError,TypeError,RecursionError):
            return dict(results,stopped=side,reason="runtime-or-dependencies-unavailable")
    before,after=(results[s] for s in SIDES)
    if before["failed"] or after["failed"]:
        results["state"]="test-failure"
    elif before==after and before["ran"]>0 and not before["skipped"]:
        results["state"]="same-tests-passed"
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("job",type=Path,help="Isolated job directory containing manifest.json")
    parser.add_argument("--image",required=True,help="Local Linux image ID, sha256 followed by a colon and 64 hex digits")
    parser.add_argument("--wheels",type=Path,help="Optional directory of trusted offline wheels")
    parser.add_argument("--approve",help="Exact approval value printed by a previous preview")
    args=parser.parse_args()
    try:
        if args.approve is None:
            print(json.dumps(prepare(args.job,args.image,args.wheels),indent=2))
            return
        result=execute(args.job,args.image,args.approve,args.wheels)
    except (ValueError,TypeError,KeyError,OSError,RecursionError):
        parser.error("Cannot validate this local pair, image, dependency set or approval. Preview again.")
    print(json.dumps(result,indent=2))
    if result["state"]!="same-tests-passed":
        raise SystemExit(2)


if __name__=="__main__":
    main()
