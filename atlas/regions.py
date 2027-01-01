"""A bounded, labelled control-flow graph with explicit exit continuations."""
import ast
import json
from collections import deque

from .parser import Calls
from .snapshot import consistent

CAP = 320
LOOPS = (ast.For, ast.AsyncFor, ast.While)
SCOPE = (ast.With, ast.AsyncWith)
END = {"return":"return", "raise":"raise", "break":"unknown", "continue":"unknown"}


class Builder:
    def __init__(self, fn, targets, call_cap=16):
        self.call_cap = call_cap
        self.rows = []
        self.fn = fn
        self.targets = targets
        self.truncated = False
        # Supply an enclosing suite for indented methods without dedenting string literals.
        src = fn["source"]
        indent = src[:1].isspace()
        tree = ast.parse(("if True:\n" if indent else "") + src)
        definition = tree.body[0].body[0] if indent else tree.body[0]
        ast.increment_lineno(definition,fn["start"]-1-int(indent))
        self.body = definition.body[int(ast.get_docstring(definition) is not None):]
        visitor = Calls("","",{})
        for stmt in self.body:
            visitor.visit(stmt)
        self.sites = visitor.ordinals

    def make(self, kind, stmt, text, links, parts=()):
        if len(self.rows)>=CAP:
            self.truncated = True
            return "limit"
        i = len(self.rows)
        orders = sorted({self.sites[n] for part in parts for n in ast.walk(part) if n in self.sites})
        calls = [dict(order=k,line=self.fn["calls"][k-1]["line"],target=self.targets.get(k),
                      expression=self.fn["calls"][k-1]["expression"][:120]) for k in orders[:self.call_cap]]
        self.rows.append(dict(id=i,kind=kind,text=text[:300],line=stmt.lineno,
                              links=links,calls=calls,omitted=max(0,len(orders)-self.call_cap)))
        return i

    def block(self, stmts, tail, exits):
        for s in reversed(stmts):
            if self.truncated:
                return "limit"
            if isinstance(s,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                continue
            tail = self.statement(s,tail,exits)
        return tail

    def statement(self, s, tail, exits):
        def possible(links):
            if exits["raise"]!="raise":
                return links+[("可能异常",exits["raise"])]
            return links

        if isinstance(s,ast.If):
            return self.make("branch",s,ast.unparse(s.test),possible([
                ("成立",self.block(s.body,tail,exits)),("不成立",self.block(s.orelse,tail,exits))]),[s.test])
        if isinstance(s,LOOPS):
            test = s.test if isinstance(s,ast.While) else s.iter
            name = "while" if isinstance(s,ast.While) else "async for" if isinstance(s,ast.AsyncFor) else "for"
            conditional = name=="while"
            text = ast.unparse(test) if conditional else ast.unparse(s.target)+" · 下一项"
            header = self.make(name,s,name+" "+text,[],[test] if conditional else [])
            if header=="limit":
                return header
            env = {**exits,"continue":header,"break":tail}
            self.rows[header]["links"] = possible([("循环体",self.block(s.body,header,env)),
                                                   ("正常结束",self.block(s.orelse,tail,exits))])
            if conditional:
                return header
            return self.make("iterator",s,"创建迭代器 "+ast.unparse(test),
                             possible([("开始迭代",header)]),[test])
        if isinstance(s,ast.Try):
            cache = {}

            def cleanup(dest):
                if not s.finalbody:
                    return dest
                if dest not in cache:
                    cache[dest] = self.block(s.finalbody,dest,exits)
                return cache[dest]

            # A return/raise in finally supersedes the suspended destination.
            after = cleanup(tail)
            env = {kind:cleanup(dest) for kind,dest in exits.items()}
            success = self.block(s.orelse,after,env)
            failure = env["raise"]
            for handler in reversed(s.handlers):
                dest = self.block(handler.body,after,env)
                links = [("捕获",dest)]
                if handler.type:
                    links.append(("其他异常",failure))
                name = ast.unparse(handler.type) if handler.type else "*"
                failure = self.make("except",handler,"except "+name,links)
            entry = self.block(s.body,success,{**env,"raise":failure})
            return self.make("try",s,"try"+(" · finally" if s.finalbody else ""),[("进入",entry)])
        if isinstance(s,SCOPE):
            name = "async with" if isinstance(s,ast.AsyncWith) else "with"
            def close(dest,exception=False):
                links = [("退出",dest)]
                if exception:
                    links.append(("可能抑制异常",tail))
                return self.make("exit",s,"退出上下文",possible(links))
            env = {kind:close(dest,kind=="raise") for kind,dest in exits.items()}
            body = self.block(s.body,close(tail),env)
            return self.make(name,s,name+" "+", ".join(ast.unparse(i) for i in s.items),
                             possible([("进入",body)]),[i.context_expr for i in s.items])
        if isinstance(s,ast.Match):
            fallback = tail
            for case in reversed(s.cases):
                guard = case.guard
                plain = isinstance(case.pattern,ast.MatchAs) and case.pattern.pattern is None and guard is None
                links = [("匹配",self.block(case.body,tail,exits))]
                if not plain:
                    links.append(("不匹配",fallback))
                text = ast.unparse(case.pattern)+(" if "+ast.unparse(guard) if guard else "")
                fallback = self.make("case",case.pattern,"case "+text,possible(links),[guard] if guard else [])
            return self.make("match",s,"match "+ast.unparse(s.subject),possible([("判断",fallback)]),[s.subject])
        kind = type(s).__name__.lower()
        if kind in exits:
            links = [(kind,exits[kind])]
            if kind=="return" and s.value and not isinstance(s.value,ast.Constant):
                links = possible(links)
        else:
            links = possible([("继续",tail)])
        if any(isinstance(n,ast.Await) for n in ast.walk(s)):
            kind = "await"
        if kind=="trystar":
            kind = "unknown"
        return self.make(kind,s,ast.unparse(s),links,[s])

    def build(self):
        head = self.block(self.body,"end",END)
        queue, seen = deque([head]), {}
        while queue:
            key = queue.popleft()
            if isinstance(key,str) or key in seen:
                continue
            seen[key] = len(seen)
            queue.extend(dest for _,dest in self.rows[key]["links"])
        rows = []
        for key,i in seen.items():
            row = self.rows[key]
            links = [dict(label=name,to=seen.get(dest,dest)) for name,dest in row["links"]]
            rows.append(dict(row,id=i,links=links))
        return rows,seen.get(head,head)


@consistent
def inspect_flow(index,key,limit=32):
    if not 1<=limit<=64:
        raise ValueError
    return _inspect(index,key,limit,16)


def _inspect(index,key,limit,call_cap):
    fn = index.node(key)
    targets = {json.loads(site)["order"]:target for site,target in index.db.execute(
        "SELECT site,dst FROM edges WHERE src=?",(key,))}
    builder = Builder(fn,targets,call_cap)
    nodes, head = builder.build()
    todo = deque([(head,[],[])])
    bounded = builder.truncated
    paths = []
    visited = 0
    while todo and visited<4096 and len(paths)<limit:
        visited += 1
        pos, chain, labels = todo.popleft()
        if isinstance(pos,str):
            paths.append(dict(nodes=chain,labels=labels,lines=[nodes[i]["line"] for i in chain],outcome=pos))
            continue
        if chain.count(pos)>=2 or len(chain)>=96:
            bounded = True
            continue
        for link in nodes[pos]["links"]:
            todo.append((link["to"],chain+[pos],labels+[link["label"]]))
    return dict(key=key,snapshot=index.stats["snapshot"],nodes=nodes,paths=paths,entry=head,
                truncated=builder.truncated,bounded=bool(todo or bounded))
