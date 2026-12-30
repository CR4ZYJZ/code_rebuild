from .test_flow import Fixture, ROOT
from atlas.regions import inspect_flow
from atlas.workbench import dispatch


class Regions(Fixture):
    def test_iterator_creation_is_outside_continue_back_edge(self):
        idx = self.index("def f():\n for x in fetch():\n  continue\n return 1\n")
        graph = inspect_flow(idx,"a.py::f")
        paths = [p for p in graph["paths"] if 3 in p["lines"]]
        self.assertTrue(paths)
        for path in paths:
            calls = [c["expression"] for i in path["nodes"] for c in graph["nodes"][i]["calls"]]
            self.assertEqual(calls,["fetch"])

    def test_ticket_has_three_terminal_paths(self):
        result = dispatch(self.index(),"/api/structured",{"key":ROOT})
        self.assertCountEqual([p["lines"] for p in result["paths"]],
                              [[8,9,10,13,14,17],[8,9,12,13,14,17],[8,16]])
        self.assertEqual(sum(p["outcome"]=="raise" for p in result["paths"]),1)

    def test_loop_break_continue_and_else(self):
        index = self.index("def f(xs):\n for x in xs:\n  if not x: continue\n  if x>4: break\n  g(x)\n else:\n  g(0)\n return 1\ndef g(v): pass")
        data = inspect_flow(index,"a.py::f")
        self.assertTrue(data["bounded"])
        self.assertIn([2,2,7,8],[p["lines"] for p in data["paths"]])
        self.assertIn([2,2,3,4,4,8],[p["lines"] for p in data["paths"]])
        self.assertTrue(any(p["lines"][:5]==[2,2,3,3,2] for p in data["paths"]))
        self.assertTrue(any(n["line"]==4 and n["kind"]=="break" for n in data["nodes"]))
        self.assertTrue(any(c["target"]=="a.py::g" for n in data["nodes"] for c in n["calls"]))

    def test_cleanup_on_early_return_and_raise(self):
        idx = self.index("def f(ok):\n try:\n  if ok: return 2\n  raise ValueError()\n except ValueError:\n  return 3\n finally:\n  cleanup()\n fail()\n")
        data = inspect_flow(idx,"a.py::f")
        self.assertTrue(any(6 in p["lines"] for p in data["paths"]))
        self.assertTrue(all(8 in p["lines"] and 9 not in p["lines"] for p in data["paths"]))
        self.assertTrue(any(p["outcome"]=="return" and 3 in p["lines"] for p in data["paths"]))

    def test_exception_else_and_finally_override(self):
        idx = self.index("def f():\n try:\n  g()\n except KeyError:\n  return 1\n else:\n  return 2\n finally:\n  return 3\n")
        paths = inspect_flow(idx,"a.py::f")["paths"]
        self.assertTrue(any(5 in p["lines"] for p in paths))
        self.assertTrue(any(7 in p["lines"] for p in paths))
        self.assertTrue(all(p["lines"][-1]==9 and p["outcome"]=="return" for p in paths))
        self.assertFalse(any(5 in p["lines"] and 7 in p["lines"] for p in paths))

    def test_match_async_and_limits(self):
        idx = self.index("async def f(x):\n async with x:\n  match x:\n   case 1: await x.send()\n   case _: return False\n")
        rows = inspect_flow(idx,"a.py::f",limit=1)
        self.assertTrue(rows["bounded"])
        self.assertTrue({"match","case","await","async with","exit"} <= {n["kind"] for n in rows["nodes"]})
        with self.assertRaises(ValueError):
            inspect_flow(idx,"a.py::f",limit=999)
