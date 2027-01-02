"""Offline desktop workspace. Native JSON lines and the fixed-root Python web launcher."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import queue
import re
import secrets
import sqlite3
import sys
import tempfile
import threading

from .index import Index,digest
from .workbench import create_server,desk,dispatch,maximum_body

SAMPLE=Path(__file__).resolve().parents[1]/"examples"/"tickets"
CACHE=Path(os.environ.get("LOCALAPPDATA",Path.home()/".cache"))/"CodeAtlas"/"workspace"


class Cancelled(Exception):
    pass


def _identity(path):
    return digest(str(path).encode())[:24]


class Workspace:
    """One open root per window. Only native folder selection can introduce a new path."""
    def __init__(self,cache,progress=None,allow_models=False,private=False):
        if private and allow_models:
            raise ValueError("Private sessions are offline")
        self.private=private
        self.cache=Path(cache) if private else Path(cache).resolve()
        self.allow_models=allow_models
        self.file=self.cache/"recent.json"
        self.progress=progress or (lambda phase,count: None)
        self.index=None
        self.session=""
        self.notice=""
        self.recent={}
        self.last=""
        self.replay=True
        self.prepared=None
        if private:
            return
        try:
            doc=json.loads(self.file.read_bytes())
            if not isinstance(doc["paths"],list) or not isinstance(doc.get("last",""),str):
                raise ValueError("Invalid recent project list")
            for name in doc["paths"][:8]:
                if isinstance(name,str) and Path(name).is_absolute() and not name.startswith(("\\\\","//")):
                    self.recent[_identity(name)]=Path(name)
            self.last=doc.get("last","")
        except FileNotFoundError:
            pass
        except (ValueError,OSError,KeyError,TypeError,RecursionError):
            self.recent.clear()
            self.notice="最近项目记录不可用，已回到工单样例。"

    def _save(self):
        if self.private:
            return
        content=dict(last=self.last,paths=[str(p) for p in self.recent.values()])
        try:
            with tempfile.NamedTemporaryFile(dir=self.cache,delete=False) as f:
                f.write(json.dumps(content,ensure_ascii=False).encode())
            os.replace(f.name,self.file)
        except OSError:
            self.notice="无法保存最近项目，本次仍可使用。"

    def _recent(self,key):
        path=self.recent[key].resolve(strict=True)
        if _identity(path)!=key:
            raise ValueError("Recent directory moved")
        return self.open(path)

    def open(self,root):
        if str(root).startswith(("\\\\","//")):
            raise ValueError("Select a local directory")
        root=Path(root).resolve(strict=True)
        if str(root).startswith(("\\\\","//")):
            raise ValueError("Select a local directory")
        index=Index(root,self.cache,private=self.private)
        index.online=False
        index.allow_models=self.allow_models
        index.progress=self.progress
        try:
            # Reopening the current path also reuses its database. A cancelled
            # semantic pass must not invalidate the active session in that case.
            with index.updating():
                prepared=desk(index,self.replay)["layers"]
        except BaseException:
            index.close()
            raise
        self.close()
        self.index=index
        self.prepared=prepared
        self.session=secrets.token_hex(16)
        self.last=""
        if not self.private and root!=SAMPLE:
            self.last=_identity(root)
            self.recent.pop(self.last,None)
            self.recent=dict([(self.last,root),*list(self.recent.items())[:7]])
        self._save()
        return self.state()

    def state(self):
        if not self.index:
            if self.last in self.recent:
                try:
                    return self._recent(self.last)
                except Cancelled:
                    self.notice="已取消恢复上次项目，当前显示工单样例。"
                except sqlite3.Error:
                    self.notice="上次项目索引无法打开，已保留原缓存并回到工单样例。"
                except (ValueError,OSError):
                    self.notice="上次项目不可用，已回到工单样例。"
            return self.open(SAMPLE)
        return dict(session=self.session,name=self.index.root.name,sample=self.index.root==SAMPLE,
                    project=self.index.project_token,notice=self.notice,
                    recent=[dict(id=k,name=p.name) for k,p in self.recent.items()])

    def check(self,msg):
        if not self.index or self.session!=msg.get("session"):
            raise ValueError("Workspace changed")

    def handle(self,msg):
        action=msg.get("action")
        if action=="workspace":
            return self.state()
        self.check(msg)
        if action=="sample":
            return self.open(SAMPLE)
        if action in ("recent","forget"):
            key=msg.get("project")
            if key not in self.recent:
                raise ValueError("Unknown recent project")
            if action=="recent":
                return self._recent(key)
            self.recent.pop(key)
            if self.last==key:
                self.last=""
            self._save()
            return self.state()
        if action!="api" or not re.fullmatch("[a-z_]+",msg.get("route","")):
            raise ValueError("Unknown desktop action")
        path="/api/"+msg["route"]
        args=msg.get("args",{})
        if len(json.dumps(args,ensure_ascii=False,separators=(",",":")).encode())>maximum_body(path):
            raise ValueError("Request is too large")
        if path=="/api/refresh" and args=={}:
            with self.index.updating():
                prepared=desk(self.index,self.replay)["layers"]
            self.prepared=prepared
            return dispatch(self.index,"/api/status",{})
        result=dispatch(self.index,path,args)
        if path=="/api/desk":
            self.replay=args.get("replay",False)
            if self.prepared and self.prepared["stamp"]==result["layers"]["stamp"]:
                result["layers"]=self.prepared
            self.prepared=None
        return result

    def close(self):
        if self.index:
            self.index.close()
            self.index=None
            self.prepared=None


def serve_pipe(cache,stdin,stdout,allow_models=False,private=False):
    # The reader handles cancellation while the single worker owns SQLite.
    requests=queue.Queue()
    cancelled=set()
    pending=set()
    lock=threading.Lock()

    def worker():
        def send(**fields):
            stdout.write(json.dumps(dict(id=identifier,**fields),separators=(",",":"))+"\n")
            stdout.flush()

        def progress(phase,count):
            with lock:
                if identifier in cancelled:
                    cancelled.discard(identifier)
                    raise Cancelled
            send(phase=phase,count=count)

        with closing(Workspace(cache,progress,allow_models,private)) as workspace:
            while True:
                msg=requests.get()
                if msg is None:
                    return
                identifier=msg["id"]
                try:
                    if identifier in cancelled:
                        raise Cancelled
                    if msg.get("action")=="hostOpen":
                        # The host rejects this action from the page and constructs it itself.
                        workspace.check(msg)
                        result=workspace.open(msg["folder"])
                    else:
                        result=workspace.handle(msg)
                    send(ok=True,result=result)
                except Cancelled:
                    send(ok=False,error="已取消分析，保留当前项目。",cancelled=True)
                except KeyError:
                    send(ok=False,error="找不到节点或操作，请更新索引。")
                except (TypeError,ValueError,RecursionError):
                    send(ok=False,error="参数无效、证据过期或缓存位于项目中，请核对后重试。")
                except OSError:
                    send(ok=False,error="无法访问目录，请核对路径和文件权限。")
                except Exception:
                    send(ok=False,error="本地分析失败，请检查工作目录与缓存。")
                finally:
                    with lock:
                        pending.discard(identifier)
                        cancelled.discard(identifier)

    thread=threading.Thread(target=worker)
    thread.start()
    try:
        for line in stdin:
            try:
                if len(line)>16777216:
                    continue
                msg=json.loads(line)
                if not isinstance(msg,dict) or not re.fullmatch(r"[\w-]{1,80}",msg.get("id","")):
                    continue
                with lock:
                    if msg.get("action")=="cancel":
                        if msg["id"] in pending:
                            cancelled.add(msg["id"])
                    elif msg["id"] not in pending:
                        pending.add(msg["id"])
                        requests.put(msg)
            except (TypeError,ValueError,RecursionError):
                continue
    finally:
        requests.put(None)
        thread.join()


def main():
    parser=argparse.ArgumentParser(description="Code Atlas local workspace",allow_abbrev=False)
    parser.add_argument("target",nargs="?",type=Path,default=SAMPLE)
    parser.add_argument("--cache",type=Path,default=CACHE)
    parser.add_argument("--port",type=int,default=0)
    parser.add_argument("--pipe",action="store_true",help=argparse.SUPPRESS)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--private",action="store_true",help="Read-only session with in-memory project data")
    mode.add_argument("--allow-models",action="store_true",
                        help="Permit user-approved, billable candidate consultations. Defaults to offline.")
    args=parser.parse_args()
    if args.pipe:
        sys.stdin.reconfigure(encoding="utf8")
        sys.stdout.reconfigure(encoding="utf8")
        serve_pipe(args.cache,sys.stdin,sys.stdout,args.allow_models,args.private)
        return
    try:
        with closing(Index(args.target,args.cache,private=args.private)) as index:
            index.online=False
            index.allow_models=args.allow_models
            index.refresh()
            with create_server(index,args.port) as server:
                suffix="#window="+server.window if server.window else ""
                print(f"http://127.0.0.1:{server.server_port}/desktop.html{suffix}",flush=True)
                server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (ValueError,OSError,OverflowError) as exc:
        parser.error(str(exc))


if __name__=="__main__":
    main()
