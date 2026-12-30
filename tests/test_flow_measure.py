from unittest import TestCase
from benchmarks.flow_run import paths


class Measurements(TestCase):
    def test_paths_rejoin_and_preserve_terminal(self):
        steps = [dict(line=8,next=[1,3]),dict(line=9,next=[2]),dict(line=14,next=[]),dict(line=16,next=[])]
        self.assertEqual(paths(steps),[[8,9,14],[8,16]])
        steps[1]["next"] = [1]
        with self.assertRaises(ValueError):
            paths(steps)
