"""Optional authenticated, passphrase-encrypted records in a local SQLite DB.

Not SQLCipher: SQLite schema, salt, revision and ciphertext size are visible.
The passphrase and plaintext records are never persisted by this module.
Existing launcher result files and SSH configuration are outside this vault.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat

AAD=b"trellis-forge-local-history-v1:"
LIMIT=4*1024*1024
TARGET=re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*@(?:[A-Za-z0-9._-]+|\[[0-9a-fA-F:]+\])$")
SETTINGS=("quality","planner","assets","frames","skip_setup","muse_profile","prompt_layers","prompt_depth","memory_profile")
MODES=("demo","world","assets","resume","advanced","agent","review","inspect","mechanic","cycle")

def default_path():
    return Path.home()/".local/share/trellis-forge/history.sqlite3"

def validate_settings(value):
    out={}
    for key in SETTINGS:
        item=value.get(key)
        if key=="quality" and item in ("draft","quality","ultra"):out[key]=item
        elif key=="planner" and item in ("muse","deterministic","openai"):out[key]=item
        elif key=="muse_profile" and item in ("fast","studio","deep"):out[key]=item
        elif key=="memory_profile" and item in ("standard","16gb"):out[key]=item
        elif key=="prompt_layers" and isinstance(item,str) and re.fullmatch(r"auto|[3-9]|[1-3][0-9]|40",item):out[key]=item
        elif key=="prompt_depth" and isinstance(item,str) and re.fullmatch(r"auto|[2-8]",item):out[key]=item
        elif key=="assets" and type(item) is int and 1<=item<=18:out[key]=item
        elif key=="frames" and type(item) is int and 1<=item<=900:out[key]=item
        elif key=="skip_setup" and type(item) is bool:out[key]=item
    return out

def _key(password,salt):
    if not isinstance(password,str) or not 12<=len(password)<=1024:
        raise ValueError("Use a passphrase of at least 12 characters")
    return hashlib.scrypt(password.encode(),salt=salt,n=32768,r=8,p=1,dklen=32,maxmem=64*1024*1024)

class Vault:
    def __init__(self,path,password):
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            from cryptography.exceptions import InvalidTag
        except ImportError as exc:
            raise RuntimeError("Install python3-cryptography to unlock the vault. No plaintext fallback.") from exc
        self.path=Path(path).expanduser().absolute()
        self.path.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
        info=self.path.parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
            raise PermissionError("History directory must be owned and mode 700")
        try:
            fd=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            os.close(fd)
        except FileExistsError:
            pass
        info=self.path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
            raise PermissionError("History database must be owned, ordinary and mode 600")
        self.db=sqlite3.connect(str(self.path),timeout=5)
        self.crypto=None
        try:
            self.db.execute("PRAGMA journal_mode=DELETE")
            self.db.execute("PRAGMA temp_store=MEMORY")
            self.db.execute("PRAGMA secure_delete=ON")
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("CREATE TABLE IF NOT EXISTS vault(id INTEGER PRIMARY KEY CHECK(id=1),salt BLOB NOT NULL,nonce BLOB NOT NULL,data BLOB NOT NULL,revision INTEGER NOT NULL)")
            row=self.db.execute("SELECT salt,nonce,data,revision FROM vault WHERE id=1").fetchone()
            if row is None:
                salt=secrets.token_bytes(16)
                self.crypto=AESGCM(_key(password,salt))
                self.state={"nodes":[],"runs":[],"settings":{}}
                self.revision=0
                nonce,blob=self._seal(self.state,0)
                self.db.execute("INSERT INTO vault VALUES(1,?,?,?,0)",(salt,nonce,blob))
            else:
                salt,nonce,blob,self.revision=row
                if len(salt)!=16 or len(nonce)!=12 or len(blob)>LIMIT+16 or self.revision<0:
                    raise ValueError("Invalid encrypted history metadata")
                self.crypto=AESGCM(_key(password,salt))
                try:
                    raw=self.crypto.decrypt(nonce,blob,self._aad(self.revision))
                except InvalidTag as exc:
                    raise ValueError("Wrong passphrase or damaged encrypted history") from exc
                self.state=json.loads(raw)
                if not isinstance(self.state,dict) or set(self.state)!={"nodes","runs","settings"}:
                    raise ValueError("Invalid history format")
            self.db.commit()
        except BaseException:
            self.db.rollback()
            self.db.close()
            self.crypto=None
            raise

    @staticmethod
    def _aad(rev):
        return AAD+str(rev).encode("ascii")

    def _seal(self,state,rev):
        raw=json.dumps(state,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
        if len(raw)>LIMIT:raise ValueError("History vault size limit")
        nonce=secrets.token_bytes(12)
        return nonce,self.crypto.encrypt(nonce,raw,self._aad(rev))

    def _save(self,state):
        rev=self.revision+1
        nonce,blob=self._seal(state,rev)
        with self.db:
            c=self.db.execute("UPDATE vault SET nonce=?,data=?,revision=? WHERE id=1 AND revision=?",(nonce,blob,rev,self.revision))
            if c.rowcount!=1:raise RuntimeError("Vault changed in another session; lock and reopen")
        self.state=state
        self.revision=rev

    def remember(self,target,settings,run=None):
        state=json.loads(json.dumps(self.state))
        if target:
            if not TARGET.fullmatch(target):raise ValueError("Invalid SSH target")
            state["nodes"]=([target]+[x for x in state["nodes"] if x!=target])[:40]
        state["settings"]=validate_settings(settings)
        if run is not None:
            if run["mode"] not in MODES or not TARGET.fullmatch(run["target"]) or not 1<=len(run["prompt"])<=(12000 if run["mode"] in ("agent","world") else 3000):
                raise ValueError("Invalid run history")
            row={"mode":run["mode"],"target":run["target"],"prompt":run["prompt"],
                 "settings":validate_settings(run["settings"]),"timestamp":str(run["timestamp"])[:64],
                 "return_code":int(run["return_code"])}
            state["runs"]=([row]+state["runs"])[:100]
        self._save(state)

    def clear(self):
        self._save({"nodes":[],"runs":[],"settings":{}})

    def close(self):
        self.state={}
        self.crypto=None
        self.db.close()
