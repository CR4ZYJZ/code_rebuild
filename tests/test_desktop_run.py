import copy
from unittest.mock import patch

from benchmarks import desktop_run as bench
from .test_flow import Fixture


class Research(Fixture):
    def test_missing_labels_kept_and_negative_hits_counted(self):
        def case(gold,present,hits):
            return dict(expected=gold,present=present,agent=dict(hits=hits,ns=2000000,warm_ns=55000))
        rows=[case("a",True,["a"]),case("b",True,["z","b"]),case("x",False,[]),
              case(None,False,[]),case(None,False,["wrong"])]
        data=bench.score(rows,"agent")
        self.assertEqual((data["positive"],data["missing"],data["top1"],data["top5"]),(3,1,1,2))
        self.assertEqual((data["negative"],data["abstained"],data["mrr5"]),(2,1,.5))
        self.assertEqual(data["medianMs"],2.)
        with self.assertRaises(ValueError):
            bench.score([case("a",True,["a","a"])],"agent")
        with self.assertRaises(ValueError):
            bench.score([case("a",False,["a"])],"agent")

    def test_holdout_is_fixed_versioned_and_bilingual(self):
        held=bench.specs()
        self.assertEqual(len(held),2)
        for p in held:
            self.assertEqual(len(bench.questions(p)),24)
            self.assertEqual(len([q for q in bench.questions(p) if not q[2]]),4)
        with patch.object(bench,"SPEC_SHA","wrong"):
            with self.assertRaises(ValueError):
                bench.specs()

    def test_ticket_trial_real_offline_observations_and_tamper_detection(self):
        with patch("atlas.providers.post",side_effect=AssertionError):
            result=bench.trial("tickets",self.base/"trial")
        data=bench.assess("tickets",result)
        self.assertTrue(all(data["gates"].values()),data["gates"])
        self.assertEqual(data["cases"],3)
        self.assertEqual(result["warm"]["layers"]["built"],0)
        # Exact ticket snapshot controls a contract profile on all functions.
        self.assertEqual(result["incremental"]["layers"]["reused"],0)
        self.assertEqual(result["incremental"]["layers"]["rebuilt"]["function"],8)
        self.assertEqual(data["scores"]["known"]["agent"]["positive"],5)
        self.assertEqual(result["migration"]["before"]["outputs"],result["migration"]["after"]["outputs"])
        tamper=copy.deepcopy(result)
        del tamper["rows"][-1]
        with self.assertRaises(ValueError):
            bench.assess("tickets",tamper)
        tamper=copy.deepcopy(result)
        tamper["rows"][0]["agent"]["verified"]=0
        self.assertFalse(bench.assess("tickets",tamper)["gates"]["witness"])
        tamper=copy.deepcopy(result)
        tamper["migration"]["after"]["outputs"][0]=[]
        self.assertFalse(bench.assess("tickets",tamper)["gates"]["matched"])
