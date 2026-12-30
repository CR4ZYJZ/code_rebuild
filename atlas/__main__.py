import argparse
from contextlib import closing
from pathlib import Path

from .index import Index
from .contracts import TICKETS
from .workbench import create_server


def main():
    parser = argparse.ArgumentParser(description="Inspect a Python source tree locally")
    sample = Path(__file__).resolve().parents[1] / "examples" / "tickets"
    parser.add_argument("target", nargs="?", type=Path, default=sample)
    parser.add_argument("--port", type=int, default=8765, help="0 selects a free port")
    parser.add_argument("--online-tickets", action="store_true",
                        help="Send public ticket example and questions to DeepSeek and DashScope (billable)")
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "code_rebuild")
    parser.add_argument("--memory-root",type=Path,help="Private durable directory for engineering records")
    args = parser.parse_args()
    try:
        with closing(Index(args.target, args.cache,args.memory_root)) as index:
            index.refresh()
            if args.online_tickets and index.stats["snapshot"] != TICKETS["snapshot"]:
                parser.error("Online mode only supports the unmodified public ticket example.")
            index.online = args.online_tickets
            with create_server(index, args.port) as server:
                print(f"http://127.0.0.1:{server.server_port}", flush=True)
                server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
