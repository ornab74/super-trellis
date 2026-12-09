import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import history_vault as hv
try:
    import cryptography
    HAS_CRYPTO=True
except ImportError:
    HAS_CRYPTO=False

@unittest.skipUnless(HAS_CRYPTO,"optional python3-cryptography not installed")
class VaultTests(unittest.TestCase):
    def test_ciphertext_reopen_and_wrong_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"history.sqlite3"
            password="test long passphrase"
            v=hv.Vault(path,password)
            settings={"quality":"ultra","assets":8,"muse_profile":"deep"}
            row={"mode":"advanced","target":"worker@gpu.example.invalid","prompt":"unique secret prompt",
                 "settings":settings,"timestamp":"test","return_code":0}
            v.remember(row["target"],settings,row)
            v.close()
            for clear in (row["target"],row["prompt"],password):
                self.assertNotIn(clear.encode(),path.read_bytes())
            with self.assertRaises(ValueError):hv.Vault(path,"a different password")
            v=hv.Vault(path,password)
            self.assertEqual(v.state["runs"][0],row)
            v.clear()
            self.assertEqual(v.state["runs"],[])
            v.close()

    def test_concurrent_update_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"history.sqlite3"
            a=hv.Vault(path,"test long passphrase")
            b=hv.Vault(path,"test long passphrase")
            a.remember("worker@node",{"quality":"ultra"})
            with self.assertRaises(RuntimeError):b.clear()
            a.close();b.close()

if __name__=="__main__":
    unittest.main()
