"""Read-only whole-project projection of the registered graph, with exact call-site provenance."""
from collections import Counter,defaultdict,deque
import json
from pathlib import PurePosixPath
from .registry import fingerprint
from .search import GROUPS,tokens
from .snapshot import consistent

SCHEMA="architecture/2"
VOCAB={term:group[0] for group in GROUPS for term in group if term.isascii()}


def components(keys,links):
    """Iterative Kosaraju. Keep self loops and mutually recursive roots."""
    forward={k:[] for k in keys}
    reverse={k:[] for k in keys}
    for a,b in sorted(links):
        forward[a].append(b)
        reverse[b].append(a)
    seen=set()
    order=[]
    for start in sorted(keys):
        if start in seen:
            continue
        stack=[(start,False)]
        while stack:
            key,done=stack.pop()
            if done:
                order.append(key)
            elif key not in seen:
                seen.add(key)
                stack.append((key,True))
                stack.extend((k,False) for k in forward[key] if k not in seen)
    parts=[]
    owner={}
    for root in reversed(order):
        if root in owner:
            continue
        stack=[root]
        part=[]
        while stack:
            k=stack.pop()
            if k in owner:
                continue
            part.append(k)
            owner[k]=root
            stack.extend(reverse[k])
        parts.append(sorted(part))
    cycles=[p for p in parts if len(p)>1 or (p[0],p[0]) in links]
    sources=set(owner.values())-{owner[b] for a,b in links if owner[a]!=owner[b]}
    return sorted(cycles),[p for p in parts if owner[p[0]] in sources]


def groups(files):
    """Skip common package wrappers. Retain a direct file as a module."""
    pieces={path:PurePosixPath(path).parts for path in files}
    depth=0
    if pieces:
        while all(len(p)>depth+1 for p in pieces.values()) and len({p[depth] for p in pieces.values()})==1:
            depth+=1
    return {path:"/".join(p[:depth+1]) for path,p in pieces.items()}


def group_id(kind,*values):
    return kind+"-"+fingerprint(values)[:24]


def concepts(items):
    words=Counter(term for item in items for term in tokens(item["name"]) if term in VOCAB)
    return list(dict.fromkeys(VOCAB[w] for w in sorted(words,key=lambda w:(-words[w],w))))[:5]


def links_for(calls,owner):
    counts=Counter()
    for edge in calls:
        a,b=owner[edge["source"]],owner[edge["target"]]
        if a!=b or edge["source"]==edge["target"]==a:
            counts[a,b]+=1
    cycles,sources=components(set(owner.values()),counts)
    cycle_id={key:i for i,part in enumerate(cycles) for key in part}
    edges=[dict(source=a,target=b,count=n,cycle=a in cycle_id and cycle_id[a]==cycle_id.get(b))
           for (a,b),n in sorted(counts.items())]
    return edges,cycles,sources


class Projection:
    def __init__(self,index):
        self.snapshot=index.stats["snapshot"]
        self.epoch=index.stats["epoch"]
        self.warnings=index.stats["warnings"]
        self.files=[r[0] for r in index.db.execute("SELECT path FROM files ORDER BY path")]
        folders=groups(self.files)
        self.nodes={}
        self.members=defaultdict(list)
        self.children=defaultdict(list)
        self.calls=[]
        self.inactive=set()
        self.sites=defaultdict(list)
        self.kind={kind:[] for kind in ("module","feature","function","business")}
        self.links={}
        self.cycles={}
        file_owner={}
        for path,folder in folders.items():
            mid=group_id("module",folder)
            file_owner[path]=mid
            self.group(mid,"module",folder,"")["files"].append(path)
        rows=index.db.execute("""SELECT u.id,u.path,u.feature,u.title,u.line,
            json_array_length(n.data,'$.calls'),json_extract(c.data,'$.writes') FROM units u
            JOIN nodes n ON n.id=u.id JOIN registered r ON r.node=u.id
            JOIN contracts c ON c.serial=r.serial ORDER BY u.id""")
        feature_owner={}
        module_owner={}
        for uid,path,feature,title,line,count,writes in rows:
            name=uid.split("::",1)[1]
            mid=file_owner[path]
            if feature=="模块函数":
                feature=name
            fid=group_id("feature",path,feature)
            self.group(fid,"feature",feature,mid)["files"]=[path]
            self.nodes[uid]=dict(id=uid,name=name,level="function",parent=fid,module=mid,path=path,line=line,
                title=title,unresolved=count,writes=json.loads(writes or "[]"),size=1,leader=uid)
            self.children[fid].append(uid)
            self.kind["function"].append(uid)
            self.members[mid].append(uid)
            self.members[fid].append(uid)
            feature_owner[uid]=fid
            module_owner[uid]=mid
        for a,b,raw in index.db.execute("SELECT src,dst,site FROM edges ORDER BY src,json_extract(site,'$.order'),dst"):
            site=json.loads(raw)
            call=dict(source=a,target=b,line=site["line"],order=site["order"],condition=site["condition"])
            if site.get("inactive"):
                self.inactive.add((a,site["order"]))
            self.calls.append(call)
            self.nodes[a]["unresolved"]-=1
            for k in {a,b,feature_owner[a],feature_owner[b],module_owner[a],module_owner[b]}:
                self.sites[k].append(call)
        functions=self.kind["function"]
        assignments={}
        live=[e for e in self.calls if (e["source"],e["order"]) not in self.inactive]
        for kind,owner in (("function",{k:k for k in functions}),("feature",feature_owner),
                           ("module",module_owner),("business",assignments)):
            edges,cycles,roots=links_for(live,owner)
            self.links[kind]=edges
            self.cycles[kind]=cycles
            cyclic={k for part in cycles for k in part}
            incoming=Counter()
            outgoing=Counter()
            for e in edges:
                a,b=e["source"],e["target"]
                if a!=b:
                    outgoing[a]+=1
                    incoming[b]+=1
            for k in self.kind[kind]:
                self.nodes[k].update(incoming=incoming[k],outgoing=outgoing[k],cycle=k in cyclic)
            if kind=="function":
                # Preserve call-site order for discovery and rendering of sibling branches.
                adj=defaultdict(dict)
                for e in live:
                    adj[e["source"]][e["target"]]=None
                self.adj={k:list(adj[k]) for k in functions}
                leaders=[min(part,key=self.priority) for part in roots if any(self.adj[k] for k in part)]
                assignments.update(self.business(leaders,feature_owner))
        for k in self.kind["feature"]+self.kind["module"]+self.kind["business"]:
            keys=sorted(self.members[k],key=self.priority)
            rows=[self.nodes[uid] for uid in keys]
            group=self.nodes[k]
            group.update(size=len(keys),leader=keys[0] if keys else "",concepts=concepts(rows),
                title=rows[0]["title"] if rows else "无索引函数",unresolved=sum(r["unresolved"] for r in rows),
                writes=sorted({v for r in rows for v in r["writes"]})[:8])
            group["internal"]=sum((e["source"],e["order"]) not in self.inactive and
                                  e["source"] in self.belongs(k) and e["target"] in self.belongs(k)
                                  for e in self.sites[k])
            if group.get("basis") and not group.get("entry"):
                group["leader"]=""
            if group.get("entry"):
                group["leader"]=group["entry"]
                group["title"]=group["entry"]
        self.entries=[]
        for k in leaders:
            ids,bounded=self.reach(k)
            files={self.nodes[u]["path"] for u in ids}
            self.entries.append(dict(id=k,size=len(ids),files=len(files),title=self.nodes[k]["title"],
                                     bounded=bounded,modules=len({module_owner[u] for u in ids})))
        self.entries.sort(key=lambda e:(-e["modules"],-e["files"],-e["size"],self.priority(e["id"])))
        self.stats=dict(files=len(self.files),modules=len(self.kind["module"]),features=len(self.kind["feature"]),
            functions=len(functions),calls=len(self.calls),entries=len(self.entries),
            unresolved=sum(self.nodes[k]["unresolved"] for k in functions),cycles=len(self.cycles["function"]),
            module_cycles=len(self.cycles["module"]),warnings=len(self.warnings),
            shared=sum(self.nodes[k]["incoming"]>1 for k in functions),
            business=len(self.kind["business"]),
            shared_business_functions=sum(self.nodes[k]["size"] for k in self.kind["business"]
                                          if self.nodes[k]["basis"]=="shared"),
            isolated=sum(not self.sites[k] for k in functions))
        self.stamp=fingerprint([SCHEMA,self.snapshot,self.epoch,self.stats,self.warnings,self.calls,sorted(self.inactive),
                                [(k,self.nodes[k]["title"],feature_owner[k]) for k in functions]])

    def business(self,leaders,features):
        """Monotonic propagation. Each function transitions unseen → one owner → shared at most once."""
        origin={key:key for key in leaders}
        queue=deque(sorted(leaders))
        while queue:
            key=queue.popleft()
            for dest in self.adj[key]:
                if dest not in origin:
                    origin[dest]=origin[key]
                elif origin[dest] and origin[dest]!=origin[key]:
                    origin[dest]=""
                else:
                    continue
                queue.append(dest)
        owner={}
        for key in self.kind["function"]:
            leader=origin.get(key)
            basis="entry" if leader else "shared" if leader=="" else "isolated"
            ref=leader or features[key]
            identity=group_id("business",basis,ref)
            node=self.nodes[ref]
            name=node["title"] if leader else node["name"]
            unit=self.group(identity,"business",name,"~")
            unit.update(basis=basis,entry=leader or "")
            self.members[identity].append(key)
            owner[key]=identity
            self.nodes[key]["business"]=identity
        for k in self.kind["business"]:
            self.nodes[k]["files"]=sorted({self.nodes[f]["path"] for f in self.members[k]})
            self.children[k]=sorted(self.members[k],key=lambda f:(f!=self.nodes[k]["entry"],self.priority(f)))
        for e in self.calls:
            for group in {owner[e["source"]],owner[e["target"]]}:
                self.sites[group].append(e)
        return owner

    def group(self,k,kind,name,parent):
        if k not in self.nodes:
            self.nodes[k]=dict(id=k,name=name,parent=parent,level=kind,files=[])
            self.children[parent].append(k)
            self.kind[kind].append(k)
        return self.nodes[k]

    def belongs(self,k):
        if not hasattr(self,"sets"):
            self.sets={}
        if k not in self.sets:
            self.sets[k]=set(self.members[k]) if k in self.members else {k}
        return self.sets[k]

    def priority(self,k):
        node=self.nodes[k]
        return (not node["outgoing"],node["name"].split(".")[-1].startswith("_"),
                node["incoming"]>0,-node["outgoing"],-node["incoming"],k)

    def reach(self,key):
        order={key:0}
        queue=deque([key])
        bounded=False
        while queue:
            src=queue.popleft()
            for dest in self.adj[src]:
                if dest in order:
                    continue
                if order[src]>=6 or len(order)>=64:
                    bounded=True
                    continue
                order[dest]=order[src]+1
                queue.append(dest)
        return order,bounded

    def ownership(self,key):
        """Shortest resolved paths from up to two different entry components."""
        group=self.nodes[self.nodes[key]["business"]]
        result=dict(basis=group["basis"],examples=[])
        if group["basis"]=="isolated":
            return result
        roots={row["id"] for row in self.entries}
        toward={key:None}
        queue=deque([key])
        while queue:
            k=queue.popleft()
            if k in roots:
                path=[]
                node=k
                while node!=key:
                    path.append(toward[node])
                    node=path[-1]["target"]
                result["examples"].append(dict(entry=k,hops=len(path),sites=path[:12]))
                if len(result["examples"])==2 or group["basis"]=="entry":
                    break
            for edge in self.sites[k]:
                src=edge["source"]
                if edge["target"]==k and src not in toward and (src,edge["order"]) not in self.inactive:
                    toward[src]=edge
                    queue.append(src)
        return result

    def card(self,key):
        node=self.nodes[key]
        if node["level"]=="function":
            return dict(node)
        values={k:v for k,v in node.items() if k!="files"}
        return dict(values,files=len(node["files"]),path=node["files"][0] if node["level"]=="feature" else "")

    def export(self):
        def collect(kind):
            return [dict(self.nodes[k],members=self.members[k]) for k in self.kind[kind]]
        return dict(schema=SCHEMA,stamp=self.stamp,snapshot=self.snapshot,epoch=self.epoch,stats=self.stats,
            warnings=self.warnings,modules=collect("module"),features=collect("feature"),
            business=collect("business"),business_edges=self.links["business"],
            functions=[self.nodes[k] for k in self.kind["function"]],calls=self.calls,
            entries=self.entries,module_edges=self.links["module"],feature_edges=self.links["feature"],
            cycles=self.cycles["function"],module_cycles=self.cycles["module"])


def projection(index,stamp=""):
    prev=getattr(index,"_architecture",None)
    if prev is None or (prev.snapshot,prev.epoch,prev.warnings)!=(
            index.stats["snapshot"],index.stats["epoch"],index.stats["warnings"]):
        index._architecture=prev=Projection(index)
    if stamp and stamp!=prev.stamp:
        raise ValueError("Architecture changed")
    return prev


@consistent
def view(index,scope="",mode="group",query="",offset=0,limit=12,stamp=""):
    if not 1<=limit<=40 or offset<0 or len(query)>200 or mode not in ("group","flow","shared","cycles","isolated","entries","business"):
        raise ValueError("Invalid map settings")
    p=projection(index,stamp)
    path=[]
    depth={}
    bounded=False
    if mode=="business":
        if scope and (scope not in p.nodes or p.nodes[scope]["level"]!="business"):
            raise ValueError("Invalid business scope")
        if scope:
            path=[p.card(scope)]
            level="function"
            ids=p.children[scope]
            if p.nodes[scope]["entry"]:
                depth,_=p.reach(p.nodes[scope]["entry"])
        else:
            level="business"
            ids=sorted(p.kind[level],key=lambda k:({"entry":0,"shared":1,"isolated":2}[p.nodes[k]["basis"]],
                                                   -len(p.nodes[k]["files"]),-p.nodes[k]["size"],k))
    elif mode=="group":
        if scope and (scope not in p.nodes or p.nodes[scope]["level"] not in ("module","feature")):
            raise ValueError("Invalid group")
        level="module" if not scope else "feature" if p.nodes[scope]["level"]=="module" else "function"
        ids=list(p.children[scope])
        parent=scope
        while parent:
            path.insert(0,p.card(parent))
            parent=p.nodes[parent]["parent"]
        ids.sort(key=p.priority)
    elif mode=="entries":
        level="function"
        ids=[entry["id"] for entry in p.entries]
    elif mode=="flow":
        if scope not in p.nodes or p.nodes[scope]["level"]!="function":
            raise ValueError("Missing entry")
        level="function"
        depth,bounded=p.reach(scope)
        ids=list(depth)
    else:
        level="function"
        ids=[k for k in p.kind[level] if {"shared":p.nodes[k]["incoming"]>1,
            "cycles":p.nodes[k]["cycle"],"isolated":not p.sites[k]}[mode]]
        ids.sort(key=lambda k:(-p.nodes[k]["incoming"],p.priority(k)))
    if query.strip():
        q=query.strip().casefold()
        matches={k for k in p.kind["function"] if q in (k+" "+p.nodes[k]["title"]).casefold()}
        ids=[k for k in ids if q in p.nodes[k]["name"].casefold() or p.belongs(k)&matches
             or q in " ".join(p.nodes[k].get("concepts",[])).casefold()]
    selected=ids[offset:offset+limit]
    current=set(selected)
    edges=[e for e in p.links[level] if e["source"] in current and e["target"] in current]
    return dict(stamp=p.stamp,snapshot=p.snapshot,epoch=p.epoch,stats=p.stats,level=level,scope=scope,mode=mode,
                breadcrumbs=path,entries=p.entries[:20],edges=edges,total=len(ids),offset=offset,
                nodes=[dict(p.card(k),depth=depth.get(k)) for k in selected],
                truncated=bounded or len(ids)>len(selected),bounded=bounded)


@consistent
def detail(index,key,stamp,offset=0,limit=30):
    if offset<0 or not 1<=limit<=100 or not stamp:
        raise ValueError
    p=projection(index,stamp)
    row=p.nodes[key]
    sites=p.sites[key]
    inside=p.belongs(key)
    excerpt=[dict(e,relation="internal" if e["source"] in inside and e["target"] in inside
                  else "out" if e["source"] in inside else "in") for e in sites[offset:offset+limit]]
    unresolved=index.unresolved(index.node(key))[:30] if row["level"]=="function" else []
    return dict(p.card(key),stamp=p.stamp,sites=excerpt,total=len(sites),unbound=unresolved,
                ownership=p.ownership(key) if row["level"]=="function" else None,
                cycle_members=next((c for c in p.cycles[row["level"]] if key in c),[]),
                children=len(p.children[key]))


@consistent
def source(index,key,stamp):
    if not stamp or projection(index,stamp).nodes[key]["level"]!="function":
        raise ValueError("Expected a current function")
    return index.detail(key)


@consistent
def export(index,stamp):
    if not stamp:
        raise ValueError
    return projection(index,stamp).export()
