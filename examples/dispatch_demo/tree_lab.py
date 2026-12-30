"""Draft validation and immutable replay for the standalone recursive example."""
from .fanout import Fanout,resolve,digest


class TreeLab(Fanout):
    _expected=None

    def preview(self,data):
        if not isinstance(data,list):
            raise ValueError("Root must be a group")
        plan=resolve(data,{})
        for node in plan["steps"].values():
            if node["kind"]=="sum" and not node["children"]:
                raise ValueError("Empty branch")
            if abs(node.get("value",0))>1000000:
                raise ValueError("Outside input limits")
        return dict(plan=plan,stamp=digest([plan,self.version]))

    def launch(self,data,stamp,fault=""):
        checked=self.preview(data)
        if stamp!=checked["stamp"]:
            raise ValueError("Stale draft")
        return self.state(self.start(data,fail_once=[fault] if fault else []))

    def listing(self):
        return [dict(id=k,status=s) for k,s in self.db.execute(
            "SELECT id,json_extract(state,'$.status') FROM trees ORDER BY rowid DESC LIMIT 80")]

    def state(self,key):
        state=self.get(key)
        return dict(state,stamp=digest(state))

    def get(self,key):
        # Fanout.advance and retry call get inside BEGIN IMMEDIATE.
        state=super().get(key)
        if self._expected is not None and digest(state)!=self._expected:
            raise ValueError("Stale event cursor")
        return state

    def change(self,key,stamp,op,branch=""):
        if op not in ("retry","step","play") or not isinstance(stamp,str):
            raise ValueError("Invalid transition")
        try:
            self._expected=stamp
            if op=="retry":
                item=self.retry(key,branch,"operator")
            else:
                while True:
                    item=self.advance(key)
                    if op!="play" or item["status"]!="ready":
                        break
                    self._expected=digest(item)
            return dict(item,stamp=digest(item))
        finally:
            self._expected=None

    def frame(self,key,position):
        state=self.get(key)
        if type(position)!=int or not 0<=position<=len(state["events"]):
            raise ValueError("Invalid cursor")
        events=state["events"][:position]
        steps={k:dict(status="pending",attempt=0) for k in state["steps"]}
        for event in events:
            path=event["node"]
            if event["event"]=="done":
                # Completed branches are immutable. A retry can only target a failed branch.
                steps[path]=state["steps"][path]
            elif event["event"]=="retry":
                steps[path]["status"]="pending"
            else:
                steps[path]=dict(status="failed",attempt=event["attempt"])
        return dict(id=key,status="history",events=events,steps=steps,plan=state["plan"],
                    wave=events[-1]["wave"] if events else 0,output=steps["0"].get("result"))
