"""One-command, offline, three-case trace of the pinned ticket fixture in a disposable copy."""
from pathlib import Path
from tempfile import TemporaryDirectory
from .replay_run import ROOT,PROJECTS,stage,assignment,exercise
from .run import save


def main():
    local=ROOT/".local"
    local.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=local) as d:
        root=Path(d)/"tickets"
        stage("tickets",root)
        entry,parts=assignment("tickets")
        result=exercise(root,"tickets",entry,sorted(parts),root.parent/"cache",PROJECTS["tickets"],True)
        report=result["capture"]
        if len(report["rows"])!=3 or report["dropped"] or report["snapshot"]!=PROJECTS["tickets"]:
            raise ValueError("Incomplete ticket trace")
        save(local/"tickets-trace.json",report)
    print("3 ticket cases -> .local/tickets-trace.json")


if __name__=="__main__":
    main()
