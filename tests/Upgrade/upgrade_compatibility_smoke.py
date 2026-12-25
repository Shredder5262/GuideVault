"""Exercise a real release -> candidate upgrade on synthetic files only."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"Application"))
from disposable_server import Server, require
from application_regression_smoke import endpoint, bookmark, wait_for, generate, digest

PROJECT = Path("src/Guidevault.Web")
REMOTE = "https://github.com/Shredder5262/GuideVault.git"
PREF = "/api/reader/preferences"
CUSTOM = "/api/customize/settings"
PRESS = "Preservation Press"
PROFILE = {"id":"upgrade","name":"Upgrade reader","displayMode":2}


def version(value):
    require(re.fullmatch(r"\d+\.\d+\.\d+",value),"Unexpected application version")
    return tuple(map(int,value.split(".")))


def dll(root,config):
    return root/PROJECT/"bin"/config/"net8.0"/"Guidevault.Web.dll"


def extract_release(root,pin):
    sha,tag = pin["commit"],pin["tag"]
    require(re.fullmatch("[0-9a-f]{40}",sha) and re.fullmatch(r"[vV]?\d+\.\d+\.\d+",tag),
            "Invalid baseline lock")
    env = dict(os.environ,GIT_TERMINAL_PROMPT="0",GIT_NO_REPLACE_OBJECTS="1")
    def git(folder,*args,**kwargs):
        return subprocess.run(["git","-C",str(folder),*args],env=env,timeout=150,**kwargs)
    repo = ROOT
    if git(repo,"cat-file","-e",sha+"^{commit}",stderr=subprocess.DEVNULL).returncode:
        repo = root/"history"
        repo.mkdir()
        git(repo,"init","-q",check=True)
        git(repo,"fetch","-q","--no-tags","--depth=1",REMOTE,"refs/tags/"+tag,check=True)
        actual = git(repo,"rev-parse","FETCH_HEAD^{commit}",capture_output=True,check=True)
        require(actual.stdout.decode().strip()==sha,"Release tag no longer matches pinned commit")
    archive = root/"release.zip"
    git(repo,"archive","--format=zip","--output="+str(archive),sha,check=True)
    target = root/"release"
    with zipfile.ZipFile(archive) as z:
        z.extractall(target)
    return target


def build(root,pin,args):
    print("Building pinned release",pin["tag"],pin["commit"],flush=True)
    target = extract_release(root,pin)
    env = os.environ.copy()
    license_path = env.get("SixLaborsLicenseFile")
    if license_path:
        env["SixLaborsLicenseFile"] = str(Path(license_path).resolve())
    else:
        for folder in (ROOT/PROJECT, ROOT/"src", ROOT, ROOT.parent):
            if (folder/"sixlabors.lic").is_file():
                env["SixLaborsLicenseFile"] = str(folder/"sixlabors.lic")
                break
    subprocess.run([args.dotnet,"build",str(PROJECT/"Guidevault.Web.csproj"),
                    "-c",args.configuration,"--disable-build-servers","--nologo","-v:q"],
                   cwd=target,check=True,env=env,timeout=420)
    return dll(target,args.configuration)


def hashes(folder):
    return {p.relative_to(folder):digest(p) for p in folder.rglob("*") if p.is_file()}


def fixtures(root):
    seed = root/"seed"
    docs = generate(seed,"smoke")["documents"]
    folder = root/"library"/"Nintendo 64"
    folder.mkdir(parents=True)
    paths = {}
    for d in docs:
        if d["id"] in (13,22):
            src = seed/"library"/d["path"]
            paths[d["id"]] = shutil.copyfile(src,folder/src.name)
    require(len(paths)==2 and paths[13].suffix.lower()==".cbz" and
            paths[22].suffix.lower()==".pdf","Unexpected synthetic fixture set")
    return paths


def scan(api,paths):
    wait_for(api,api.request("/api/library/rescan",method="POST")["taskId"])
    rows = api.request("/api/library")
    require(len(rows)==2 and {r["fileName"] for r in rows}=={p.name for p in paths.values()},
            "Missing, extra or duplicated library documents")
    require(len({r["id"] for r in rows if r["id"]})==2,"Invalid document identity")
    return {i:next(r for r in rows if r["fileName"]==p.name) for i,p in paths.items()}


def seed_state(api,rows):
    row = rows[13]
    base = endpoint(row)
    api.request(base+"/metadata",dict(publisher=PRESS,metadataSource="Manual edit"),method="PUT")
    api.request(base+"/bookmarks",dict(page=2,note="Original note",displayMode=2))
    prefs = api.request(PREF)
    profiles = prefs["readingProfiles"]
    profiles["presets"]["upgrade"] = PROFILE
    profiles["entryAssignments"][row["id"]] = "upgrade"
    api.request(PREF,prefs,method="PUT")
    settings = api.request(CUSTOM)
    settings["collections"] = [dict(id="upgrade-set",name="Saved pair",mode="manual",
                                    itemIds=[row["id"],rows[22]["id"]],coverItemId=row["id"])]
    api.request(CUSTOM,settings,method="PUT")


def snapshot(api,rows,original,extra=False):
    auth = api.request("/api/auth/status")
    require(auth["configured"] and auth["authenticated"],"Account lost")
    user = auth["user"]
    info = api.request("/api/system/info")
    require(info["firstInstallVersion"]==original and info["version"]==api.request("/api/health")["version"],
            "First install or running version changed unexpectedly")
    require(info["installId"] and info["firstInstallDate"] and user["userId"] and
            user["username"]==api.username and user["role"],"Empty install or account identity")
    row = rows[13]
    require(api.request(endpoint(row))["publisher"]==PRESS,"Manual publisher lost")
    notes = sorted((p["page"],p.get("note")) for p in bookmark(api,row))
    expected = [(2,"Original note")]
    if extra:
        expected.insert(0,(1,"New note"))
    require(notes==expected,"Missing, duplicated or altered bookmarks")
    profiles = api.request(PREF)["readingProfiles"]
    require(profiles["entryAssignments"].get(row["id"])=="upgrade" and
            all(profiles["presets"]["upgrade"].get(k)==v for k,v in PROFILE.items()),
            "Reader preset or assignment changed")
    sets = [c for c in api.request(CUSTOM)["collections"] if c["id"]=="upgrade-set"]
    require(len(sets)==1 and sets[0]["name"]=="Saved pair" and sets[0]["coverItemId"]==row["id"]
            and sets[0]["itemIds"]==[row["id"],rows[22]["id"]],"Collection changed")
    return {"install":(info["installId"],info["firstInstallDate"]),
            "account":(user["userId"],user["username"],user["role"],user["email"]),
            "documents":{i:(r["id"],r["format"],r["kind"]) for i,r in rows.items()}}


def exercise(root,args):
    pin = json.loads((HERE/"baseline.json").read_text(encoding="utf-8-sig"))
    old = build(root,pin,args)
    current = dll(ROOT,args.configuration)
    require(current.is_file() and digest(old)!=digest(current),"Missing or identical candidate")
    paths = fixtures(root)
    library,data,backup = root/"library",root/"data",root/"backup"
    originals = hashes(library)
    previous = Server(root,library,args.dotnet,old)
    with previous as api:
        require(api.request("/api/health")["version"]==pin["version"],"Wrong baseline binary")
        api.request("/api/auth/setup",dict(username=api.username,password=api.password,
                                           email="upgrade@example.test"))
        rows = scan(api,paths)
        seed_state(api,rows)
        before = snapshot(api,rows,pin["version"])
    require(hashes(library)==originals,"Baseline modified documents")
    data.rename(backup)
    saved = hashes(backup)
    require(saved,"No persisted application data")
    shutil.copytree(backup,data)
    require(hashes(data)==saved,"Incomplete backup copy")
    print("PASS baseline seed and offline backup",flush=True)
    candidate = Server(root,library,args.dotnet,current)
    candidate.password = previous.password
    for step,server in [("upgrade",candidate),("restart",candidate),("restore",previous)]:
        if step=="restore":
            data.rename(root/"migrated")
            shutil.copytree(backup,data)
            require(hashes(data)==saved,"Restore copy failed")
        with server as api:
            live = api.request("/api/health")["version"]
            print(step, pin["version"],"->",live,flush=True)
            if step=="restore":
                require(live==pin["version"],"Incorrect restore version")
            else:
                require(version(live)>version(pin["version"]),"Expected a newer candidate version")
            api.request("/api/library",anonymous=True,expected=(401,))
            api.request("/api/auth/login",dict(identity=api.username,password=api.password))
            rows = scan(api,paths)
            state = snapshot(api,rows,pin["version"],step=="restart")
            for key in before:
                require(state[key]==before[key],step+" changed "+key)
            if step=="upgrade":
                api.request(endpoint(rows[13])+"/bookmarks",dict(page=1,note="New note",displayMode=1))
                snapshot(api,rows,pin["version"],True)
        require(hashes(backup)==saved,"Backup changed")
        require(hashes(library)==originals,"Source library changed")
        print("PASS",step,"identity, login, metadata, bookmarks, preferences, collection, file integrity",flush=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dotnet",default="dotnet")
    parser.add_argument("--configuration",choices=["Debug","Release"],default="Release")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="gv28f-") as tmp:
        exercise(Path(tmp).resolve(),args)
    print("PASS disposable upgrade environment removed")
