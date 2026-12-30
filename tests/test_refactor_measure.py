import unittest
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from benchmarks import refactor_run as runner
from benchmarks.verify import check_files, load
from benchmarks.refactor_run import compare


class Measure(unittest.TestCase):
    def test_timeout_preserves_baseline_and_seals_failure(self):
        self.assert_failure(subprocess.TimeoutExpired(["private/path"],30),{"type":"TimeoutExpired"})

    def test_nonzero_exit_preserves_baseline_and_code(self):
        self.assert_failure(subprocess.CalledProcessError(4,["private/path"]),{"type":"CalledProcessError","exit":4})

    def assert_failure(self,exception,error):
        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            with patch.object(runner,"probe",side_effect=[
                {"elapsed_ns":42},exception
            ]), patch.object(runner,"git",return_value=""), patch("builtins.print"):
                with self.assertRaises(type(exception)):
                    runner.record("tickets",output,output/"cache",dict(revision=""))
            check_files(output)
            raw = load(output/"raw.json")
            self.assertEqual(raw["baseline"],{"elapsed_ns":42})
            self.assertEqual(raw["error"],dict(stage="candidate",**error))
            self.assertNotIn("private/path",str(raw))
            self.assertEqual(runner.summarize("tickets",raw),load(output/"summary.json"))

    def test_must_detect_a_mutation_and_incomplete_cases(self):
        cases = [["first",1]]
        sample = dict(case="first",result=1,trace=["run"],state=[])
        self.assertEqual(compare(cases,[sample],[sample])["matched"],1)
        self.assertEqual(compare(cases,[sample],[dict(sample,state=[2])])["matched"],0)
        self.assertEqual(compare(cases,[sample],[dict(sample,trace=[])])["matched"],0)
        with self.assertRaises(ValueError):
            compare(cases,[],[])

    def test_agreement_on_the_same_wrong_answer_is_insufficient(self):
        sample = dict(case="first",result=0,trace=["run"])
        self.assertEqual(compare([["first",1]],[sample],[sample])["matched"],0)
