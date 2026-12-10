import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
from prompt_mesh import Progress, expanded_bounds, allocate_bounds, agent_kinds, bar, gradient
from test_completion_colorizer import palette

def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))

def quiet(*args, **kwargs):
    pass

class Tests(unittest.TestCase):
    def test_adaptive_caps_and_depth(self):
        with patch.dict('os.environ', {}, clear=True):
            studio = expanded_bounds({'tree_bytes': 36500}, 'studio', 0)
            deep = expanded_bounds({'tree_bytes': 85000}, 'deep', 0)
            self.assertGreater(studio['max_layers'], 6)
            self.assertGreater(deep['max_layers'], 20)
            self.assertEqual(deep['max_depth'], 7)
            self.assertLessEqual(deep['layer_bytes'] * deep['max_layers'] + 6500, deep['tree_bytes'])
            with patch.dict('os.environ', {'TRELLIS_PROMPT_MAX_LAYERS':'10', 'TRELLIS_PROMPT_MAX_DEPTH':'4'}):
                custom = expanded_bounds({'tree_bytes': 85000}, 'deep', 0)
                self.assertEqual((custom['max_layers'], custom['max_depth']), (10, 4))
    def test_actual_count_reallocates_detail(self):
        with patch.dict('os.environ', {}, clear=True):
            bounds = expanded_bounds({'tree_bytes':85000}, 'deep', 0)
            detail = allocate_bounds(bounds, 'deep', 12)
            self.assertGreater(detail['instruction_chars'], bounds['instruction_chars'])
            self.assertLessEqual(detail['layer_bytes'] * 12 + 6500, 85000)
    def test_gradient_and_ascii(self):
        self.assertEqual(gradient(0), (239, 68, 68))
        self.assertEqual(gradient(100), (34, 197, 94))
        self.assertEqual(bar(50, 4), '[##..]')
        self.assertIn('\033[38;2;', bar(75, 4, True))
    def test_parent_rollup_and_microagent(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Progress('wheel', 'abc', 'deep', {}, True, Path(tmp), write, quiet)
            self.assertIsNone(p.snapshot()['percent'])
            p.step('plan', 'passed')
            p.register([{'id':'root','parent':'','action':'assembly'}, {'id':'child','parent':'root','action':'axle'}])
            p.step('layer-root', 'passed', sha256='a')
            self.assertEqual(p.snapshot()['nodes'][0]['branch_percent'], 25)
            self.assertEqual(p.snapshot()['micro_agents'], 1)
            p.step('layer-child', 'passed')
            p.step('composition', 'passed')
            p.verdict(1)
            self.assertEqual(p.snapshot()['nodes'][1]['percent'], 50)
            p.step('repair-child','running')
            self.assertEqual(p.snapshot()['nodes'][1]['percent'], 0)
            p.step('repair-child','passed')
            p.step('composition-revised','passed')
            p.verdict(0)
            self.assertLess(p.snapshot()['percent'], 100)
            p.publish()
            self.assertEqual(p.snapshot()['percent'], 100)
            self.assertEqual(json.loads((Path(tmp)/'progress.json').read_text())['status'], 'complete')
    def test_colored_branch_inherits_blocking_child(self):
        p=Progress("asset","id","deep",{},True,None,write,quiet,colorize=True)
        p.step("plan","passed");p.register([{"id":"root","parent":"","action":"root"},{"id":"child","parent":"root","action":"child"}])
        p.set_colorizer(palette());p.step("layer-root","passed");p.step("layer-child","passed")
        p.verdict(1,["child"])
        self.assertEqual(p.snapshot()["nodes"][0]["branch_state"],"needs_review")
        self.assertEqual(p.snapshot()["nodes"][0]["branch_color"],"#f59e0b")
        p.block("unresolved")
        self.assertEqual(p.snapshot()["nodes"][0]["branch_color"],"#c084fc")
        self.assertEqual(p.snapshot()["nodes"][1]["state"],"blocked")
        self.assertLess(p.snapshot()["percent"],100)
    def test_blockers_never_complete(self):
        p = Progress('asset', 'id', 'studio', {}, True, None, write, quiet)
        p.step('plan','passed'); p.register([{'id':'root','parent':'','action':'root'}])
        p.step('layer-root','passed'); p.step('composition','passed'); p.verdict(2); p.block('unresolved')
        self.assertEqual(p.snapshot()['status'], 'blocked')
        self.assertLess(p.snapshot()['percent'],100)
        self.assertEqual(p.snapshot()['nodes'][0]['percent'],50)

if __name__ == '__main__': unittest.main()
