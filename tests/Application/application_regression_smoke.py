"""Integration checks for the current GuideVault web application. Standard library only."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
from urllib.parse import quote
from xml.etree import ElementTree
import zipfile

from disposable_server import Server, require

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS/"SyntheticLibrary"))
from library import generate, encode, put, digest

KINDS = {"Manual": "Manual", "StrategyGuide": "Strategy Guide",
         "HardwareManual": "Hardware Manual", "Magazine": "Magazine"}


def stage(root):
    # The generator is also used in isolation. Adapt its portable metadata to the
    # application's mixed-library labels and recognized sibling names here.
    seed = root/"seed"
    docs = generate(seed, "smoke")["documents"]
    folder = root/"library"
    paths = {}

    def adapt(data):
        obj = json.loads(data)
        item = obj["item"]
        item["kind"] = item["metadata"]["kind"] = KINDS[item["kind"]]
        return encode(obj)

    for doc in docs:
        i = doc["id"]
        source = seed/"library"/doc["path"]
        target = folder/str(i)/doc["path"]
        target.parent.mkdir(parents=True)
        paths[i] = target
        if source.suffix == ".cbz" and doc["kind"] in ("StrategyGuide","HardwareManual"):
            with zipfile.ZipFile(source) as src, zipfile.ZipFile(target,"x") as dst:
                for name in src.namelist():
                    raw = src.read(name)
                    put(dst,name,adapt(raw) if name=="guidevault.json" else raw)
        else:
            shutil.copyfile(source,target)
        if doc["companion"]:
            raw = (seed/"library"/doc["companion"]).read_bytes()
            sibling = target.with_name("guidevault.json")
            sibling.write_bytes(raw if doc["case"]=="bad-companion" else adapt(raw))
    return docs, paths


def wait_for(api, task, conversion=False):
    deadline = time.monotonic()+90
    last = "not yet visible"
    while time.monotonic()<deadline:
        if conversion:
            row = api.request("/api/items/files/convert/"+quote(task,safe=""))
        else:
            rows = api.request("/api/tasks")["tasks"]
            row = next((r for r in rows if r["id"]==task), None)
        if row:
            last = row["status"].lower()
            if last == "completed":
                return row
            require(last in ("queued","running"), f"Task {task} ended with status {last}")
        time.sleep(.25)
    raise RuntimeError(f"Task {task} timed out ({last})")


def scan(api, docs, paths):
    task = api.request("/api/library/rescan",method="POST")["taskId"]
    wait_for(api,task)
    rows = api.request("/api/library")
    require(isinstance(rows,list) and rows,"Scan returned no items")
    actual = {r["fileName"]:r for r in rows}
    require(len(actual)==len(rows), "Duplicate indexed filenames")
    require(len({r["id"] for r in rows})==len(rows), "Repeated item ID")
    found = {}
    for d in docs:
        n = d["id"]
        row = actual.get(paths[n].name)
        # Ordinary scans defer full validation of damaged archives and PDFs.
        if d["condition"]=="invalid-document":
            continue
        require(row is not None, f"Missing fixture {n} ({d['case']})")
        require(row["format"]==paths[n].suffix[1:].upper(),f"Wrong format for {n}")
        require(row["kind"]==KINDS[d["kind"]],f"Fixture {n}: unexpected kind {row['kind']}")
        require(row["id"],f"Missing ID: {n}")
        found[n]=row
    diagnostics = api.request("/api/library/scan-diagnostics")
    require("inventory" in diagnostics and "reports" in diagnostics,"Missing scan diagnostics")
    require(found[8]["publisher"]=="Orbit Press","Embedded metadata lost to loose companion")
    require(found[2]["publisher"]=="Orbit Press","PDF companion was not applied")
    require(found[15]["title"]=="Lumière","Unicode title changed")
    print(f"PASS scan {task}: {len(found)} required items, {len(rows)} indexed, all four kinds",flush=True)
    return found


def endpoint(row):
    return "/api/items/"+quote(row["id"],safe="")


def readers(api,rows,paths):
    for n in (13,20,21):
        base = endpoint(rows[n])
        info = api.request(base+"/pages")
        with zipfile.ZipFile(paths[n]) as z:
            names = sorted((p for p in z.namelist() if p.endswith(".png")),
                           key=lambda p:int(Path(p).stem))
            require(info["format"]=="CBZ" and len(info["pages"])==info["pageCount"]==len(names),
                    f"Wrong page count for {n}")
            for i,name in enumerate(names):
                page = info["pages"][i]
                require(page["index"]==i and page["imageUrl"].startswith(base+"/page/"), "Wrong page link")
                require(api.request(page["imageUrl"],binary=True)==z.read(name),
                        f"Wrong page data or order: fixture {n}, page {i}")
        api.request(base+"/page/99999",expected=(404,))
    pdf = api.request(endpoint(rows[22])+"/pages")
    require(pdf["format"]=="PDF" and pdf["pdfUrl"].startswith(endpoint(rows[22])+"/file"),"PDF URL")
    require(api.request(pdf["pdfUrl"],binary=True)==paths[22].read_bytes(),"PDF bytes changed")
    print("PASS reader: nested and numeric CBZ pages, missing page, original PDF bytes",flush=True)


def bookmark(api,item):
    return api.request(endpoint(item)+"/bookmarks")["pages"]


def preserved(api, before, after):
    require({n:d["id"] for n,d in before.items()}=={n:d["id"] for n,d in after.items()},
            "Document identity changed")
    require(after[13]["publisher"]=="Phase 28E Press","Manual publisher edit lost")
    require(any(p["page"]==2 and p.get("note")=="Fixture note" for p in bookmark(api,after[13])),
            "Bookmark or note lost")


def convert(api,item,source):
    route = "/api/items/files/convert"
    payload = {"ids":[item["id"]],"cleanupOriginalFiles":False}
    api.request(route,dict(payload,targetFormat="unknown"),expected=(400,))
    result = api.request(route,dict(payload,targetFormat="pdf"))
    job = wait_for(api,result["taskId"],True)
    require(job["converted"]==1 and job["failed"]==0 and len(job["results"])==1,
            "Conversion completed without one successful result")
    entry=job["results"][0]
    out=Path(entry["outputPath"]).resolve()
    require(out.parent==source.parent.resolve() and out.suffix.lower()==".pdf", "Unexpected output path")
    require(entry["originalDeleted"] is False and source.is_file(),"Conversion deleted source")
    raw=out.read_bytes()
    require(raw.startswith(b"%PDF-") and raw.rstrip().endswith(b"%%EOF"),"Invalid PDF output")
    print("PASS conversion: invalid target rejected, CBZ converted to PDF, original retained",flush=True)


def exercise(root,args):
    docs,paths=stage(root)
    original={p:digest(p) for p in (root/"library").rglob("*") if p.is_file()}
    dll=TESTS.parent/"src"/"Guidevault.Web"/"bin"/args.configuration/"net8.0"/"Guidevault.Web.dll"
    api=Server(root,root/"library",args.dotnet,dll)
    print("Starting isolated GuideVault",flush=True)
    with api:
        admin=api.request("/api/auth/setup",dict(username=api.username,password=api.password,
                                                email="fixture@example.test"))
        require(admin["authenticated"],"Setup failed")
        api.request("/api/library",anonymous=True,expected=(401,))
        api.request("/api/library/rescan",method="POST",anonymous=True,expected=(401,))
        rows=scan(api,docs,paths)
        found=api.request("/api/library/page?page=1&pageSize=100&q=Galactic%20Racer&kind=Manual")
        require({rows[i]["id"] for i in (1,2,3)} <= {r["id"] for r in found["items"]} and
                all(r["kind"]=="Manual" for r in found["items"]),"Filtered library search")
        readers(api,rows,paths)
        row=rows[13]
        base=endpoint(row)
        api.request(base+"/bookmarks",{"page":0},expected=(400,))
        api.request(base+"/bookmarks",{"page":2,"displayMode":2,"note":"Fixture note"})
        change={"publisher":"Phase 28E Press"}
        preview=api.request("/api/items/metadata/bulk/preview",{"updates":[{"id":row["id"],"payload":change}]})
        require(len(preview["rows"])==1 and preview["rows"][0]["id"]==row["id"],"Bulk preview result")
        require(api.request(base).get("publisher")==row.get("publisher"),"Preview modified metadata")
        updated=api.request(base+"/metadata",dict(change,metadataSource="Manual edit"),method="PUT")
        require(updated["publisher"]==change["publisher"],
                "Publisher not saved. Expected {!r}, received {!r}".format(
                    change["publisher"],updated.get("publisher")))
        require(api.request(base+"/metadata/provenance")["itemId"]==row["id"],"Provenance lookup")
        preserved(api,rows,scan(api,docs,paths))
        print("PASS search, preview isolation, metadata editing, identity and bookmark rescan",flush=True)
    with api:
        login=api.request("/api/auth/login",dict(identity=api.username,password=api.password))
        require(login["authenticated"],"Login after restart failed")
        current=scan(api,docs,paths)
        preserved(api,rows,current)
        api.request(base+"/bookmarks/2",method="DELETE")
        require(not bookmark(api,current[13]),"Bookmark removal")
        print("PASS restart, login, persistent metadata and bookmark removal",flush=True)
        games=[{key:g.findtext(field) for key,field in
                (("id","ID"),("title","Title"),("platform","Platform"),("region","Region"))}
               for g in ElementTree.parse(root/"seed"/"LaunchBox.xml").findall("Game")]
        sync=api.request("/api/integrations/launchbox/sync",{"games":games},timeout=30)
        require(sync["success"] and sync["totalGames"]==5, "Wrong LaunchBox catalog size")
        response=api.request("/api/client/launchbox/game/"+games[0]["id"]+"/literature")
        require(response["launchBoxGameId"]==games[0]["id"] and
                response["total"]==len(response["documents"])==response["manuals"]+response["guides"],
                "LaunchBox game identity or counts")
        print("PASS authenticated LaunchBox sync and literature endpoint",flush=True)
        convert(api,current[13],paths[13])
    for path,checksum in original.items():
        require(path.is_file() and digest(path)==checksum,"Source changed: "+path.name)
    print("PASS all original source files preserved",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--dotnet",default="dotnet")
    parser.add_argument("--configuration",choices=["Release","Debug"],default="Release")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="gv28e-") as tmp:
        exercise(Path(tmp).resolve(),args)
    print("PASS application regression and temporary directory cleanup")
