import unittest
from benchmarks.refactor_run import compare


class Measure(unittest.TestCase):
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
