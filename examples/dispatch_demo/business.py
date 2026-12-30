"""Registered quote blocks. Pure integer arithmetic, no customer or payment integration."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import uuid


def block(title,kind,port="money",output="money"):
    return dict(title=title,kind=kind,input=port,output=output)


REGISTRY={
    "sum":block("汇总商品","join","lines"),
    "coupon":block("满百减十","discount"),
    "percent":block("九五折","discount"),
    "shipping":block("标准配送","delivery"),
    "express":block("加急配送","delivery"),
    "review":block("人工复核","approval"),
    "log":block("金额留痕","observer"),
    "quote":block("生成报价","end","money","quote"),
}
HANDLERS={
    "sum":sum, "coupon":lambda n:n-1000 if n>=10000 else n,
    "percent":lambda n:n*95//100, "shipping":lambda n:n+800, "express":lambda n:n+1800,
    "log":lambda n:n, "quote":lambda n:n,
}
DEFAULT=["sum","shipping","review","quote"]


def validate(route):
    if (not route or route[0]!="sum" or route[-1]!="quote"
            or not all(name in REGISTRY for name in route)):
        raise ValueError("保留汇总与报价入口，选择已登记节点")
    kinds=[REGISTRY[k]["kind"] for k in route]
    if len(set(kinds))!=len(route):
        raise ValueError("同一功能只能选用一个实现")
    if "discount" in kinds and "delivery" in kinds and kinds.index("delivery")<kinds.index("discount"):
        raise ValueError("优惠必须在配送之前")
    if "approval" in kinds and set(kinds[kinds.index("approval")+1:])-{"observer","end"}:
        raise ValueError("金额变更必须在人工复核前完成")
    for a,b in zip(route,route[1:]):
        if REGISTRY[a]["output"]!=REGISTRY[b]["input"]:
            raise ValueError("端口不匹配")


def calculate(item):
    line,fail=item
    if fail and not line["attempt"]:
        return dict(line,status="failed",attempt=1)
    price=line["amount"]
    return dict(line,status="done",result=price*90//100 if line["kind"]=="member" else price,
                attempt=line["attempt"]+1)


class Studio:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS quotes(id TEXT PRIMARY KEY, body TEXT);
            CREATE TABLE IF NOT EXISTS releases(version INTEGER PRIMARY KEY, route TEXT, source TEXT);
        """)
        self.version=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO releases VALUES(1,?,NULL)",(json.dumps(DEFAULT),))

    def close(self):
        self.db.close()

    def template(self):
        version,route=self.db.execute("SELECT version,route FROM releases ORDER BY version DESC LIMIT 1").fetchone()
        return dict(version=version,route=json.loads(route))

    def list(self):
        return dict(registry=REGISTRY,template=self.template(),
                    instances=[{"id":k,"status":s,"version":v} for k,s,v in self.db.execute(
                        """SELECT id,json_extract(body,'$.status'),json_extract(body,'$.template')
                        FROM quotes ORDER BY rowid DESC LIMIT 200""")])

    def get(self,key):
        row=self.db.execute("SELECT body FROM quotes WHERE id=?",(key,)).fetchone()
        if not row:
            raise KeyError
        return json.loads(row[0])

    def event(self,state,actor,op,node,**data):
        state["events"].append(dict(actor=actor,event=op,node=node,revision=state["revision"],
            utc=datetime.now(timezone.utc).isoformat(),**data))

    def start(self,amounts,member=-1,fault=-1):
        if (type(amounts)!=list or not 1<=len(amounts)<=8
                or any(type(n)!=int or not 1<=n<=10000000 for n in amounts)
                or any(type(k)!=int or not -1<=k<len(amounts) for k in (member,fault))):
            raise ValueError("请输入 1 至 8 个有效商品金额")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            t=self.template()
            validate(t["route"])
            state=dict(id=uuid.uuid4().hex,engine=self.version,template=t["version"],route=t["route"],revision=1,
                       amounts=amounts,member=member,fault=fault,value=None,lines=[],cursor=0,status="ready",
                       results={},events=[])
            self.event(state,"operator","started","input",inputs=amounts)
            self.db.execute("INSERT INTO quotes VALUES(?,?)",(state["id"],json.dumps(state)))
            return state

    def _step(self,s):
        if s["status"]!="ready":
            raise ValueError("实例不在就绪状态")
        if not s["lines"]:
            s["lines"]=[dict(id="item"+str(i),kind="member" if i==s["member"] else "regular",
                             amount=n,attempt=0,status="pending") for i,n in enumerate(s["amounts"])]
            self.event(s,"engine","expand","input",count=len(s["lines"]))
            return
        indices=[i for i,row in enumerate(s["lines"]) if row["status"]=="pending"]
        if indices:
            with ThreadPoolExecutor(max_workers=4) as pool:
                rows=pool.map(calculate,[(s["lines"][i],i==s["fault"]) for i in indices])
                for i,row in zip(indices,rows):
                    s["lines"][i]=row
                    self.event(s,"engine",row["status"],row["id"],attempt=row["attempt"],
                               inputs=row["amount"],output=row.get("result"))
                    if row["status"]=="failed":
                        s["status"]="failed"
            return
        name=s["route"][s["cursor"]]
        if name=="review":
            s["status"]="waiting"
            self.event(s,"engine","waiting",name,inputs=s["value"])
            return
        val=[r["result"] for r in s["lines"]] if name=="sum" else s["value"]
        result=HANDLERS[name](val)
        if type(result)!=int:
            raise ValueError("节点未返回整数金额")
        s["value"]=result
        s["results"][name]=dict(inputs=val,output=result)
        self.event(s,"engine","done",name,inputs=val,output=result)
        s["cursor"]+=1
        if name=="quote":
            s["status"]="completed"

    def _edit(self,s,op,after,node):
        route=s["route"]
        if s["status"]!="ready" or after not in route:
            raise ValueError("只能调整当前实例的未执行部分")
        at=route.index(after)+(op=="insert")
        end=len(route) if op=="insert" else len(route)-1
        if not s["cursor"]<=at<end or not at:
            raise ValueError("节点已执行或不是可编辑位置")
        if op=="insert":
            route.insert(at,node)
        elif op=="replace":
            if node not in REGISTRY or node==after or REGISTRY[node]["kind"]!=REGISTRY[after]["kind"]:
                raise ValueError("请替换为同一功能的其他实现")
            route[at]=node
        else:
            route.pop(at)
        validate(route)
        self.event(s,"operator",op,after,block=node,route=route.copy())

    def change(self,key,revision,op,actor,after="",node=""):
        expected={"step":"operator","retry":"operator","insert":"operator","replace":"operator",
                  "remove":"operator","approve":"reviewer","reject":"reviewer","publish":"publisher"}
        if op not in expected or actor!=expected[op]:
            raise PermissionError("角色无权执行此操作")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            s=self.get(key)
            if type(revision)!=int or s["revision"]!=revision or s["engine"]!=self.version:
                raise ValueError("版本已变化，请重新载入")
            s["revision"]+=1
            if op=="step":
                self._step(s)
            elif op in ("insert","replace","remove"):
                self._edit(s,op,after,node)
            elif op=="publish":
                if self.template()["version"]!=s["template"] or self.template()["route"]==s["route"]:
                    raise ValueError("请从最新模板开始，调整流程后再发布")
                validate(s["route"])
                self.db.execute("INSERT INTO releases VALUES(?,?,?)",(s["template"]+1,json.dumps(s["route"]),key))
                self.event(s,actor,op,"template",version=s["template"]+1,route=s["route"].copy())
            elif op=="retry" and s["status"]=="failed":
                for line in s["lines"]:
                    if line["status"]=="failed":
                        line["status"]="pending"
                        self.event(s,actor,op,line["id"])
                s["status"]="ready"
            elif op in ("approve","reject") and s["status"]=="waiting":
                s["status"]="ready" if op=="approve" else "rejected"
                self.event(s,actor,op,"review",inputs=s["value"])
                s["results"]["review"]=dict(inputs=s["value"],output=s["value"] if op=="approve" else None)
                s["cursor"]+=1
            else:
                raise ValueError("状态不允许")
            self.db.execute("UPDATE quotes SET body=? WHERE id=?",(json.dumps(s),key))
            return s

    def run(self,key):
        state=self.get(key)
        while state["status"]=="ready":
            state=self.change(key,state["revision"],"step","operator")
        return state
