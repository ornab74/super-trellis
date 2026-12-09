"""Explicit review and fast-forward only; never resets or auto-stashes."""
import subprocess

ORIGINS={"https://github.com/ornab74/super-trellis.git","https://github.com/ornab74/super-trellis",
         "git@github.com:ornab74/super-trellis.git","ssh://git@github.com/ornab74/super-trellis.git"}

def git(base,*args):
    result=subprocess.run(["git","-C",str(base),*args],capture_output=True,text=True,timeout=120)
    if result.returncode:
        raise RuntimeError("Git "+args[0]+" failed: "+result.stderr.strip()[-400:])
    return result.stdout.strip()

def clean_main(base):
    if git(base,"remote","get-url","origin") not in ORIGINS:
        raise ValueError("Origin does not match Super-Trellis")
    if git(base,"status","--porcelain"):
        raise RuntimeError("Local changes exist; commit or stash them before updating")
    if git(base,"branch","--show-current")!="main":
        raise RuntimeError("Switch to local main before updating")

def check(base):
    clean_main(base)
    git(base,"fetch","--no-tags","origin","main")
    local=git(base,"rev-parse","HEAD")
    remote=git(base,"rev-parse","FETCH_HEAD")
    git(base,"merge-base","--is-ancestor",local,remote)
    return {"local":local,"remote":remote,"changes":git(base,"log","--oneline","--max-count=15",local+".."+remote)}

def apply(base,plan):
    clean_main(base)
    if git(base,"rev-parse","HEAD")!=plan["local"] or git(base,"rev-parse","FETCH_HEAD")!=plan["remote"]:
        raise RuntimeError("Revision changed after review; check again")
    git(base,"merge","--ff-only",plan["remote"])
    if git(base,"rev-parse","HEAD")!=plan["remote"]:
        raise RuntimeError("Unexpected update revision")
