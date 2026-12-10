"""Small CPU-only regressions; synthetic geometry is not neural-model evidence."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"forge"))
import production_board as board

class ProductionBoardTests(unittest.TestCase):
    def test_dependency_gates_and_denominator(self):
        b=board.Board("fixture")
        plan=b.add("plan","planning","bike","Plan","passed")
        mesh=b.add("mesh","models","bike","Mesh","pending",depends=(plan,))
        b.add("rig","rigging","bike","Rig","passed",depends=(mesh,))
        b.add("irrelevant","controls","bike","Not applicable","not_applicable")
        result=b.report()
        self.assertEqual(result["completion"]["passed"],1)
        self.assertEqual(result["completion"]["total"],3)
        self.assertEqual(result["completion"]["percent"],33.3)
        self.assertEqual(result["ready_tasks"],["mesh"])
        self.assertEqual(result["tasks"][2]["state"],"blocked")

    def test_hash_evidence_tampering(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"evidence"
            p.write_bytes(b"verified")
            ev=board.Evidence(Path(d))
            digest=hashlib.sha256(p.read_bytes()).hexdigest()
            self.assertTrue(ev.match(p,digest))
            p.write_bytes(b"modified")
            self.assertFalse(ev.match(p,digest))
            self.assertFalse(ev.match(Path(d)/".."/"outside",digest))

    def test_live_role_dossier_progress_is_separate_from_mesh_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp);world=home/"worlds/fixture"
            def write(path,data):
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(data))
            write(world/"world.json",{"blueprint":{"entities":[{"id":"player_asset"}]}})
            write(world/"advanced/identity.json",{"source":"demo"})
            write(world/"advanced/muse-art-audit.json",{"attempts":[{"status":"accepted","accepted_proposal":{"direction":"test"}}]})
            folder=world/"advanced/role-dossiers"
            write(folder/"identity.json",{"identity":"a"*64})
            write(folder/"tower.json",{"version":"forge-advanced-dossiers-v1","identity":"b"*64,
                "result":{"role":"tower","production_spec":"x"*150,"prompt":"x"*100,
                    "acceptance_checks":["Check form","Check material","Check fit"]}})
            report=board.snapshot(home,"fixture")
            rows={row["id"]:row for row in report["tasks"]}
            self.assertEqual(rows["advanced:dossier:tower"]["state"],"passed")
            self.assertEqual(rows["advanced:dossier:midrise"]["state"],"pending")
            self.assertEqual(rows["advanced:role:tower"]["state"],"pending")
            self.assertEqual(rows["advanced:briefs"]["state"],"pending")

try:
    import numpy as np
    import scipy
    import mesh_workshop as workshop
    HAVE_MESH=True
except ImportError:
    HAVE_MESH=False

@unittest.skipUnless(HAVE_MESH,"NumPy and SciPy required for mesh fixtures")
class MeshWorkshopTests(unittest.TestCase):
    @staticmethod
    def fixture(path,with_wheels=True):
        positions=[];faces=[]
        def body():
            off=len(positions)
            positions.extend([(x,y,z) for x in (-.25,.25) for y in (.72,1.2) for z in (-.65,.65)])
            faces.extend([tuple(off+i for i in f) for f in ((0,1,2),(1,3,2),(4,6,5),(5,6,7),(0,4,1),(1,4,5),(2,3,6),(3,7,6),(0,2,4),(2,6,4),(1,5,3),(3,5,7))])
        def wheel(z):
            off=len(positions);n=32
            for x in (-.07,.07):
                for i in range(n):
                    a=2*np.pi*i/n
                    positions.append((x,.3+.3*np.sin(a),z+.3*np.cos(a)))
            positions.extend([(-.07,.3,z),(.07,.3,z)])
            for i in range(n):
                j=(i+1)%n
                faces.extend([tuple(off+k for k in f) for f in ((i,j,n+i),(j,n+j,n+i),(2*n,j,i),(2*n+1,n+i,n+j))])
        body()
        if with_wheels:
            wheel(-.8);wheel(.8)
        pos=np.asarray(positions,dtype="<f4")
        uv=np.asarray([(0.1,0.2)]*len(pos),dtype="<f4")
        idx=np.asarray(faces,dtype="<u4").reshape(-1)
        blob=bytearray();views=[];accessors=[]
        for array,typ,ct in ((pos,"VEC3",5126),(uv,"VEC2",5126),(idx,"SCALAR",5125)):
            views.append({"buffer":0,"byteOffset":len(blob),"byteLength":array.nbytes})
            a={"bufferView":len(views)-1,"componentType":ct,"count":len(array),"type":typ}
            if typ=="VEC3":a.update(min=array.min(0).tolist(),max=array.max(0).tolist())
            accessors.append(a);blob.extend(array.tobytes())
        doc={"asset":{"version":"2.0"},"buffers":[{"byteLength":len(blob)}],"bufferViews":views,"accessors":accessors,
             "materials":[{"name":"fixture-pbr","pbrMetallicRoughness":{"baseColorFactor":[.8,.2,.1,1]}}],
             "meshes":[{"primitives":[{"attributes":{"POSITION":0,"TEXCOORD_0":1},"indices":2,"material":0}]}],
             "nodes":[{"mesh":0}],"scenes":[{"nodes":[0]}],"scene":0}
        raw=json.dumps(doc).encode();raw+=b" "*((-len(raw))%4)
        path.write_bytes(struct.pack("<4sII",b"glTF",2,28+len(raw)+len(blob))+struct.pack("<II",len(raw),workshop.JSON_CHUNK)+raw+struct.pack("<II",len(blob),workshop.BIN_CHUNK)+blob)
        return len(faces)

    def test_partition_and_articulated_rebuild(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/"original.glb";dst=Path(d)/"rigged.glb"
            n=self.fixture(src)
            digest=workshop.digest(src)
            m=workshop.Mesh(src)
            self.assertEqual(m.report()["partitioned_triangles"],n)
            self.assertEqual(len(m.stats),3)
            pairs=m.wheel_pairs()
            self.assertTrue(pairs)
            result=m.export(dst,pairs[0])
            self.assertEqual(result["triangles"],n)
            self.assertEqual(workshop.digest(src),digest)
            doc,blob=workshop.read_glb(dst)
            names={node["name"]:i for i,node in enumerate(doc["nodes"])}
            self.assertIn(names["FrontWheel"],doc["nodes"][names["FrontSteer"]]["children"])
            self.assertIn(names["RearWheel"],doc["nodes"][0]["children"])
            total=0
            for mesh in doc["meshes"]:
                for prim in mesh["primitives"]:
                    total+=len(workshop.accessor(doc,blob,prim["indices"]))//3
                    self.assertIn("TEXCOORD_0",prim["attributes"])
                    self.assertEqual(prim["material"],0)
            self.assertEqual(total,n)
            self.assertEqual(doc["materials"][0]["name"],"fixture-pbr")

    def test_no_wheels_does_not_fabricate_pair(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/"original.glb"
            self.fixture(src,False)
            self.assertEqual(workshop.Mesh(src).wheel_pairs(),[])

if __name__=="__main__":unittest.main()
