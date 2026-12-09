import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"forge"))
import world_qa as q

class WorldQATests(unittest.TestCase):
    def test_variant(self):
        self.assertEqual(q.slug_for("city-adv-ultra"),"city-adv-ultra-qa")
        for bad in ("../city","city-qa","a"*61):
            with self.assertRaises(ValueError):q.slug_for(bad)
    def test_tuning(self):
        current={"lighting":"wet_cinema","camera_span":1.95}
        actual=q.apply_choice(current,{"action":"change_camera","camera":"close"})
        self.assertEqual(actual,{"lighting":"wet_cinema","camera_span":1.8})
        self.assertEqual(current["camera_span"],1.95)
        with self.assertRaises(ValueError):q.apply_choice(current,{"action":"change_camera","camera":"balanced"})
        with self.assertRaises(ValueError):q.apply_choice(current,{"action":"run_code"})
    def test_lighting(self):
        current={"lighting":"wet_cinema","camera_span":2.2}
        actual=q.apply_choice(current,{"action":"change_lighting","lighting":"neutral_night"})
        self.assertEqual(actual["camera_span"],2.2)
        with self.assertRaises(ValueError):q.apply_choice(current,{"action":"change_lighting","lighting":"anything"})
if __name__=="__main__":unittest.main()
