"""Non-destructive GLB topology decomposition and rigid reconstruction.

Supported: one active mesh instance, embedded uncompressed indexed/nonindexed
triangle primitives, positive uniform scene transforms, no skin/morph targets.
Original PBR materials, textures and vertex attributes are retained. Connectivity
is not semantic segmentation: a welded chassis/tire needs another backend.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import struct

import numpy as np

JSON_CHUNK=0x4E4F534A
BIN_CHUNK=0x004E4942
MAX_BYTES=768*1024**2
DTYPES={5120:"i1",5121:"u1",5122:"<i2",5123:"<u2",5125:"<u4",5126:"<f4"}
WIDTH={"SCALAR":1,"VEC2":2,"VEC3":3,"VEC4":4}

def digest(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(4*1024**2),b""):h.update(block)
    return h.hexdigest()

def read_glb(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or not 20<=path.stat().st_size<=MAX_BYTES:
        raise ValueError("Expected a bounded ordinary GLB file")
    raw=path.read_bytes()
    magic,version,length=struct.unpack_from("<4sII",raw)
    if (magic,version,length)!=(b"glTF",2,len(raw)):raise ValueError("Invalid GLB header")
    chunks={};p=12
    while p<len(raw):
        if p+8>len(raw):raise ValueError("Truncated chunk")
        n,k=struct.unpack_from("<II",raw,p);p+=8
        if n%4 or p+n>len(raw) or k in chunks:raise ValueError("Invalid GLB chunk")
        chunks[k]=raw[p:p+n];p+=n
    if set(chunks)!={JSON_CHUNK,BIN_CHUNK}:raise ValueError("Expected embedded JSON/BIN GLB")
    doc=json.loads(chunks[JSON_CHUNK].decode("utf-8"))
    if doc.get("asset",{}).get("version")!="2.0" or len(doc.get("buffers",[]))!=1:
        raise ValueError("Only one embedded GLB buffer is supported")
    if doc["buffers"][0].get("uri") or doc["buffers"][0]["byteLength"]>len(chunks[BIN_CHUNK]):
        raise ValueError("External or invalid GLB buffer")
    if any("uri" in im for im in doc.get("images",[])):
        raise ValueError("External/data URI images need embedding before decomposition")
    if doc.get("skins") or doc.get("animations"):
        raise ValueError("Existing skeletal/animated assets need an animation-preserving importer")
    return doc,chunks[BIN_CHUNK]

def accessor(doc,blob,i):
    a=doc["accessors"][i]
    if "sparse" in a or "bufferView" not in a or a["type"] not in WIDTH or a["componentType"] not in DTYPES:
        raise ValueError("Sparse or unsupported geometry accessor")
    v=doc["bufferViews"][a["bufferView"]]
    if v.get("buffer",0)!=0 or v.get("extensions"):
        raise ValueError("Compressed/external geometry buffer")
    dt=np.dtype(DTYPES[a["componentType"]]);w=WIDTH[a["type"]];count=int(a["count"])
    stride=int(v.get("byteStride",dt.itemsize*w));offset=int(v.get("byteOffset",0))+int(a.get("byteOffset",0))
    end=offset+(count-1)*stride+dt.itemsize*w
    if not 0<count<=5_000_000 or stride<dt.itemsize*w or offset<int(v.get("byteOffset",0)) or end>min(len(blob),int(v.get("byteOffset",0))+int(v["byteLength"])):
        raise ValueError("Geometry accessor exceeds buffer bounds")
    return np.ndarray((count,w),dtype=dt,buffer=blob,offset=offset,strides=(stride,dt.itemsize)).copy()

def local_matrix(node):
    if "matrix" in node:
        m=np.asarray(node["matrix"],dtype=float).reshape((4,4),order="F")
    else:
        x,y,z,w=map(float,node.get("rotation",[0,0,0,1]))
        if abs(x*x+y*y+z*z+w*w-1)>1e-4:raise ValueError("Nonunit source quaternion")
        rot=np.array([[1-2*y*y-2*z*z,2*x*y-2*z*w,2*x*z+2*y*w],
                      [2*x*y+2*z*w,1-2*x*x-2*z*z,2*y*z-2*x*w],
                      [2*x*z-2*y*w,2*y*z+2*x*w,1-2*x*x-2*y*y]])
        m=np.eye(4);m[:3,:3]=rot@np.diag(node.get("scale",[1,1,1]))
        m[:3,3]=node.get("translation",[0,0,0])
    if not np.isfinite(m).all() or not np.allclose(m[3],[0,0,0,1],atol=1e-7):
        raise ValueError("Unsupported source transform")
    return m

def mesh_instance(doc):
    found=[];visited=set()
    def visit(i,parent):
        if i in visited:raise ValueError("Repeated/cyclic source node")
        visited.add(i);n=doc["nodes"][i];m=parent@local_matrix(n)
        if "mesh" in n:
            if "skin" in n or "weights" in n:raise ValueError("Existing rig/morph needs specialized import")
            found.append((n["mesh"],m))
        for j in n.get("children",[]):visit(j,m)
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:visit(i,np.eye(4))
    if len(found)!=1:raise ValueError("First mesh breaker supports exactly one active mesh instance")
    mesh,m=found[0];a=m[:3,:3];scale=float(np.linalg.norm(a[:,0]))
    if scale<=1e-12 or np.linalg.det(a)<=0 or not np.allclose(a.T@a,np.eye(3)*scale**2,rtol=1e-5,atol=scale**2*1e-6):
        raise ValueError("Nonuniform or mirrored source transform needs preprocessing")
    return doc["meshes"][mesh],m,a/scale

def components(labels,faces,count):
    """Connected vertices using seam-weld labels only; original UVs untouched."""
    try:
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
    except ImportError as exc:
        raise RuntimeError("Mesh workshop requires scipy in the existing trellis2 environment") from exc
    a=labels[faces]
    row=np.concatenate((a[:,0],a[:,1],a[:,2]))
    col=np.concatenate((a[:,1],a[:,2],a[:,0]))
    graph=coo_matrix((np.ones(len(row),dtype=np.uint8),(row,col)),shape=(count,count)).tocsr()
    _,comp=connected_components(graph,directed=False,return_labels=True)
    return comp[a[:,0]]

class Mesh:
    def __init__(self,path):
        self.path=Path(path)
        self.doc,self.blob=read_glb(path)
        mesh,m,rot=mesh_instance(self.doc)
        self.primitives=[];offset=0;all_pos=[];all_faces=[]
        for prim in mesh["primitives"]:
            if prim.get("mode",4)!=4 or prim.get("targets") or prim.get("extensions"):
                raise ValueError("Only plain triangle primitives without morph/compression are supported")
            attrs={k:accessor(self.doc,self.blob,i) for k,i in prim["attributes"].items()}
            if any(k.startswith(("JOINTS_","WEIGHTS_")) for k in attrs):raise ValueError("Skinned vertices not supported")
            if any(k not in ("POSITION","NORMAL","TANGENT") and not k.startswith(("TEXCOORD_","COLOR_")) for k in attrs):
                raise ValueError("Unknown vertex semantics; refusing lossy export")
            pos=attrs["POSITION"]
            if pos.dtype!=np.dtype("<f4") or pos.shape[1]!=3 or not np.isfinite(pos).all():raise ValueError("Invalid float positions")
            if any(len(v)!=len(pos) for v in attrs.values()):raise ValueError("Attribute vertex counts differ")
            pos=(pos.astype(np.float64)@m[:3,:3].T+m[:3,3]).astype("<f4")
            attrs["POSITION"]=pos
            for name in ("NORMAL","TANGENT"):
                if name in attrs:
                    v=attrs[name]
                    if v.dtype!=np.dtype("<f4") or v.shape[1]!=(3 if name=="NORMAL" else 4):raise ValueError("Invalid normal/tangent accessor")
                    v[:,:3]=(v[:,:3].astype(float)@rot.T).astype("<f4")
            if "indices" in prim:
                ix=accessor(self.doc,self.blob,prim["indices"])
                if ix.shape[1]!=1 or ix.dtype.kind!="u":raise ValueError("Invalid index accessor")
                ix=ix.reshape(-1).astype(np.int64)
            else:ix=np.arange(len(pos),dtype=np.int64)
            if len(ix)%3 or len(ix)==0 or ix.max()>=len(pos):raise ValueError("Invalid triangle indices")
            faces=ix.reshape((-1,3))
            self.primitives.append({"attrs":attrs,"spec":prim,"faces":faces,"offset":offset})
            all_pos.append(pos);all_faces.append(faces+offset);offset+=len(pos)
        self.pos=np.concatenate(all_pos);self.faces=np.concatenate(all_faces)
        if len(self.faces)>1_000_000 or len(self.pos)>3_000_000:raise ValueError("Mesh breaker geometry budget exceeded")
        used=self.pos[np.unique(self.faces)]
        self.low=used.min(0);self.high=used.max(0);self.extent=self.high-self.low
        if not np.isfinite(self.extent).all() or float(max(self.extent))<=1e-8:raise ValueError("Degenerate mesh")
        # Normalize longest horizontal axis to Z, using only rigid rotations.
        self.axis_rotation=np.eye(3)
        if self.extent[0]>self.extent[2]*1.10:
            self.axis_rotation=np.array([[0,0,1],[0,1,0],[-1,0,0]],dtype=float)
            self.pos=(self.pos@self.axis_rotation.T).astype("<f4")
            for row in self.primitives:
                row["attrs"]["POSITION"]=(row["attrs"]["POSITION"]@self.axis_rotation.T).astype("<f4")
                for name in ("NORMAL","TANGENT"):
                    if name in row["attrs"]:
                        row["attrs"][name][:,:3]=(row["attrs"][name][:,:3]@self.axis_rotation.T).astype("<f4")
            used=self.pos[np.unique(self.faces)]
            self.low=used.min(0);self.high=used.max(0);self.extent=self.high-self.low
        eps=max(float(max(self.extent))*1e-6,1e-10)
        quant=np.rint((self.pos-self.low)/eps).astype(np.int64)
        unique,labels=np.unique(quant,axis=0,return_inverse=True)
        labels=labels.reshape(-1)
        face_labels=components(labels,self.faces,len(unique))
        keys,counts=np.unique(face_labels,return_counts=True)
        order=sorted(zip(keys.tolist(),counts.tolist()),key=lambda x:(-x[1],x[0]))
        # Keep the most significant 32 islands; all tiny fragments are retained.
        ids={k:i for i,(k,_) in enumerate(order[:32])}
        self.groups=np.array([ids.get(int(k),32) for k in face_labels],dtype=np.int16)
        self.stats=[]
        for gid in sorted(set(self.groups.tolist())):
            points=self.pos[np.unique(self.faces[self.groups==gid])]
            lo=points.min(0);hi=points.max(0)
            self.stats.append({"id":self.part_id(gid),"group":gid,"triangles":int(np.count_nonzero(self.groups==gid)),
                "min":lo.tolist(),"max":hi.tolist(),"center":((lo+hi)*.5).tolist(),
                "extent":(hi-lo).tolist(),"fragment_bucket":gid==32})
        self.epsilon=eps;self.islands=len(order)

    @staticmethod
    def part_id(gid):return "fragments" if gid==32 else "part_%02d"%(gid+1)

    def wheel_pairs(self):
        candidates=[]
        for s in self.stats:
            x,y,z=s["extent"];diam=max(y,z)
            if s["fragment_bucket"] or s["triangles"]<100 or diam<=1e-8:continue
            if x>diam*.80 or min(y,z)<diam*.72:continue
            if s["center"][1]>self.low[1]+self.extent[1]*.60:continue
            if not self.extent[2]*.13<=diam<=self.extent[2]*.65:continue
            candidates.append(s)
        result=[]
        for i,a in enumerate(candidates):
            for b in candidates[i+1:]:
                ca=np.asarray(a["center"]);cb=np.asarray(b["center"])
                da=(a["extent"][1]+a["extent"][2])*.5;db=(b["extent"][1]+b["extent"][2])*.5
                dz=abs(ca[2]-cb[2])
                if dz<self.extent[2]*.32 or abs(ca[0]-cb[0])>max(da,db)*.30 or abs(ca[1]-cb[1])>max(da,db)*.28 or min(da,db)/max(da,db)<.72:continue
                score=dz/max(float(self.extent[2]),1e-8)-abs(da-db)/max(da,db)
                result.append((score,a,b))
        result.sort(key=lambda x:-x[0])
        pairs=[]
        for _,a,b in result[:6]:
            for front,rear in ((a,b),(b,a)):
                pairs.append({"id":"pair_%02d"%(len(pairs)+1),"front":front["id"],"rear":rear["id"],
                    "flip_yaw":front["center"][2]>rear["center"][2]})
        return pairs

    def report(self):
        return {"schema":"forge-mesh-breaker-v1","source_sha256":digest(self.path),
                "source_triangles":len(self.faces),"partitioned_triangles":sum(x["triangles"] for x in self.stats),
                "islands":self.islands,"connectivity_weld_epsilon":self.epsilon,
                "source_axis_rotation":self.axis_rotation.tolist(),"bounds":{"min":self.low.tolist(),"max":self.high.tolist()},
                "components":self.stats,"wheel_pairs":self.wheel_pairs(),
                "limitation":"Topology islands, not semantic segmentation. Welded parts cannot be safely separated by this method."}

    def projection(self,path):
        """Color-coded projected source vertices, NOT photoreal render."""
        from PIL import Image,ImageDraw
        import colorsys
        im=Image.new("RGB",(1050,730),(23,30,42));d=ImageDraw.Draw(im)
        d.text((18,15),"SOURCE GEOMETRY / CONNECTED ISLANDS (orthographic vertex projection)",fill="white")
        palette={s["group"]:tuple(int(v*255) for v in colorsys.hsv_to_rgb((s["group"]*.6180339887)%1,.72,.98)) for s in self.stats}
        for panel,(u,v,title) in enumerate(((2,1,"Side Z/Y"),(0,1,"Front X/Y"),(2,0,"Top Z/X"))):
            ox=18+panel*345;oy=58;w=325;h=285
            d.rectangle((ox,oy,ox+w,oy+h),fill=(12,18,28),outline=(72,83,100))
            d.text((ox+8,oy+8),title,fill="white")
            scale=min((w-28)/max(float(self.extent[u]),1e-8),(h-45)/max(float(self.extent[v]),1e-8))
            for s in self.stats:
                faces=self.faces[self.groups==s["group"]]
                ids=np.unique(faces);ids=ids[::max(1,len(ids)//18000)]
                pts=self.pos[ids];px=ox+w/2+(pts[:,u]-(self.low[u]+self.high[u])*.5)*scale
                py=oy+h/2+12-(pts[:,v]-(self.low[v]+self.high[v])*.5)*scale
                d.point(list(zip(px.astype(int).tolist(),py.astype(int).tolist())),fill=palette[s["group"]])
        for i,s in enumerate(self.stats):
            col=i//11;row=i%11;x=22+col*255;y=365+row*29
            d.rectangle((x,y,x+13,y+13),fill=palette[s["group"]])
            d.text((x+20,y),f"{s['id']}  {s['triangles']:,} tris",fill="white")
        im.save(path)

    def export(self,path,pair=None,steering_ids=()):
        """Export all faces once, with original materials and per-corner attributes.
        A selected wheel pair creates real separate pivots; other parts stay fixed.
        """
        stats={s["id"]:s for s in self.stats}
        flip=bool(pair and pair["flip_yaw"])
        rotation=np.diag([-1.,1.,-1.]) if flip else np.eye(3)
        if pair:
            if pair not in self.wheel_pairs():raise ValueError("Unknown or invalid wheel pair")
            front,rear=pair["front"],pair["rear"]
            if len(set(steering_ids))!=len(steering_ids) or any(s not in stats or s in (front,rear,"fragments") for s in steering_ids):
                raise ValueError("Invalid steering component selection")
            f=np.asarray(stats[front]["center"]);diam=max(stats[front]["extent"][1:])
            for sid in steering_ids:
                part=stats[sid];c=np.asarray(part["center"])
                if part["triangles"]>len(self.faces)*.20 or abs(c[2]-f[2])>diam*1.2 or c[1]<f[1]-diam*.15:
                    raise ValueError("Proposed steering part is not local to front assembly")
        doc=copy.deepcopy(self.doc);blob=bytearray(self.blob)
        doc["nodes"]=[];doc["meshes"]=[];doc["scenes"]=[{"nodes":[0]}];doc["scene"]=0
        doc["nodes"].append({"name":"ReconstructedSource","children":[]})
        def append_array(data,source_spec=None,position=False,index=False):
            data=np.ascontiguousarray(data)
            while len(blob)%4:blob.append(0)
            at=len(blob);raw=data.tobytes();blob.extend(raw)
            view=len(doc["bufferViews"]);doc["bufferViews"].append({"buffer":0,"byteOffset":at,"byteLength":len(raw),"target":34963 if index else 34962})
            if index:
                acc={"componentType":5125,"type":"SCALAR","count":len(data),"min":[int(data.min())],"max":[int(data.max())]}
            else:
                acc={k:source_spec[k] for k in ("componentType","type","normalized") if k in source_spec}
                acc["count"]=len(data)
                if position:
                    acc.update(min=data.min(0).tolist(),max=data.max(0).tolist())
            acc["bufferView"]=view
            i=len(doc["accessors"]);doc["accessors"].append(acc);return i
        def add_node(name,parent,translation,mesh=None):
            i=len(doc["nodes"]);node={"name":name,"translation":np.asarray(translation,dtype=float).tolist()}
            if mesh is not None:node["mesh"]=mesh
            doc["nodes"].append(node);doc["nodes"][parent].setdefault("children",[]).append(i);return i
        def mesh_for(gids,pivot,name):
            prims=[];start=0;triangles=0
            for row in self.primitives:
                n=len(row["faces"]);mask=np.isin(self.groups[start:start+n],gids);start+=n
                faces=row["faces"][mask]
                if len(faces)==0:continue
                unique,indices=np.unique(faces.reshape(-1),return_inverse=True)
                attrs={}
                for key,arr in row["attrs"].items():
                    value=arr[unique].copy()
                    if key=="POSITION":value=(value@rotation.T-pivot).astype("<f4")
                    elif key in ("NORMAL","TANGENT"):value[:,:3]=(value[:,:3]@rotation.T).astype("<f4")
                    attrs[key]=append_array(value,self.doc["accessors"][row["spec"]["attributes"][key]],position=key=="POSITION")
                p={"attributes":attrs,"indices":append_array(indices.reshape(-1).astype("<u4"),index=True),"mode":4}
                if "material" in row["spec"]:p["material"]=row["spec"]["material"]
                prims.append(p);triangles+=len(faces)
            if not prims:raise ValueError("Empty reconstructed component")
            mi=len(doc["meshes"]);doc["meshes"].append({"name":name,"primitives":prims})
            return mi,triangles
        total=0
        if pair:
            f=np.asarray(stats[front]["center"])@rotation.T
            rear_c=np.asarray(stats[rear]["center"])@rotation.T
            radius=.25*(stats[front]["extent"][1]+stats[front]["extent"][2])
            # Approximate steering head above/behind the axle. Preserve every
            # rest-pose vertex; only articulated transforms move at runtime.
            steer=f+np.array([0.,radius*.8,radius*.25])
            steer_node=add_node("FrontSteer",0,steer)
            mi,n=mesh_for([stats[front]["group"]],f,"FrontWheelGeometry");total+=n
            add_node("FrontWheel",steer_node,f-steer,mi)
            mi,n=mesh_for([stats[rear]["group"]],rear_c,"RearWheelGeometry");total+=n
            add_node("RearWheel",0,rear_c,mi)
            for sid in steering_ids:
                part=stats[sid];pivot=np.asarray(part["center"])@rotation.T
                mi,n=mesh_for([part["group"]],pivot,"Steering_"+sid);total+=n
                add_node("Steering_"+sid,steer_node,pivot-steer,mi)
            rest=[x["group"] for x in self.stats if x["id"] not in {front,rear,*steering_ids}]
            if not rest:raise ValueError("No independent chassis geometry")
            mi,n=mesh_for(rest,np.zeros(3),"Chassis");total+=n
            add_node("Chassis",0,np.zeros(3),mi)
        else:
            for s in self.stats:
                pivot=np.asarray(s["center"])
                mi,n=mesh_for([s["group"]],pivot,s["id"]);total+=n
                add_node(s["id"],0,pivot,mi)
        if total!=len(self.faces):raise RuntimeError("Triangle conservation failed")
        while len(blob)%4:blob.append(0)
        doc["buffers"][0]["byteLength"]=len(blob)
        raw=json.dumps(doc,separators=(",",":"),allow_nan=False).encode();raw+=b" "*((-len(raw))%4)
        length=12+8+len(raw)+8+len(blob)
        if length>MAX_BYTES:raise ValueError("Reconstruction exceeds GLB size budget")
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix(".partial")
        with tmp.open("wb") as f:
            f.write(struct.pack("<4sII",b"glTF",2,length));f.write(struct.pack("<II",len(raw),JSON_CHUNK));f.write(raw)
            f.write(struct.pack("<II",len(blob),BIN_CHUNK));f.write(blob)
        tmp.replace(path)
        return {"sha256":digest(path),"triangles":total,"source_sha256":digest(self.path),"pair":pair,
                "steering_parts":list(steering_ids),"material_count":len(doc.get("materials",[])),
                "method":"Source triangles and UV attributes preserved, rigid pivot reconstruction; not semantic cutting or skinning"}
