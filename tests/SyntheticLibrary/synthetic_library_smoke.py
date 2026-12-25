"""Validate the fixture contract. This suite does not run the application scanner."""
import argparse
import json
import re
import tempfile
import zipfile
import zlib
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET
from library import generate, digest, SIZES


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify(root):
    expected = json.loads((root/"expected.json").read_bytes())
    docs = expected["documents"]
    lib = root/"library"
    check(len(docs)==SIZES[expected["profile"]], "Profile count")
    check([d["id"] for d in docs]==list(range(1,len(docs)+1)), "Document IDs")
    check(len({d["path"] for d in docs})==len(docs), "Repeated path")
    check({p.relative_to(lib).as_posix() for p in lib.rglob("*") if p.is_file()} ==
          {d[k] for d in docs for k in ("path","companion") if d[k]}, "Unexpected or missing files")
    check(Counter(d["condition"] for d in docs)==
          {"invalid-document":3,"invalid-metadata":2,"readable":len(docs)-5}, "Fault counts")
    check({d["kind"] for d in docs}=={"Manual","StrategyGuide","Magazine","HardwareManual"}, "Kinds")
    check(len({d["sha256"] for d in docs})==len(docs)-1 and
          docs[0]["sha256"]==docs[8]["sha256"], "Expected one duplicate pair")
    games=ET.parse(root/"LaunchBox.xml").findall("Game")
    check(len(games)==5 and len({g.findtext("ID") for g in games})==5,"LaunchBox fixture IDs")
    for key, candidates in expected["launchBoxCandidates"].items():
        d=docs[int(key)-1]
        matches=[i for i,g in enumerate(games,1) if
                 [g.findtext(k) for k in ("Title","Platform","Region")]==
                 [d["title"], d["platform"], d["region"]]]
        check(matches==candidates, f"LaunchBox candidates for {key}")
    for d in docs:
        p=lib/d["path"]
        case=d["case"]
        check(digest(p)==d["sha256"], f"Hash mismatch: {p}")
        if case in ("broken-zip","broken-pdf"):
            check(not zipfile.is_zipfile(p) and not p.read_bytes().startswith(b"%PDF"),case)
            continue
        parts={}
        if p.suffix==".pdf":
            data=p.read_bytes()
            check(data.startswith(b"%PDF-") and data.endswith(b"%%EOF\n"),str(p))
            offset=int(data.split(b"startxref\n")[-1].splitlines()[0])
            check(data[offset:].startswith(b"xref\n"), "PDF xref")
            for n,entry in enumerate(data[offset:].splitlines()[3:3+3+2*d["pages"]],1):
                check(data[int(entry[:10]):].startswith(f"{n} 0 obj".encode()),"PDF offset")
            check(len(re.findall(rb"/Type /Page\b",data))==d["pages"],"PDF pages")
        else:
            with zipfile.ZipFile(p) as a:
                check(a.testzip() is None, str(p))
                names=[s for s in a.namelist() if s.endswith(".png")]
                check(len(names)==d["pages"], "CBZ pages")
                if case=="page-order":
                    check(names==["10.png","2.png","1.png"],"Page ordering fixture")
                if case=="nested":
                    check(all(s.startswith("pages/") for s in names),"Nested pages")
                for name in names:
                    data=a.read(name)
                    check(data[:8]==b"\x89PNG\r\n\x1a\n" and
                          len(zlib.decompress(data[41:-16]))==256*577,"PNG raster")
                if case!="no-metadata":
                    parts["embedded"]=a.read("guidevault.json")
                else:
                    check("guidevault.json" not in a.namelist(),"Unexpected metadata")
        if d["companion"]:
            parts["companion"]=(lib/d["companion"]).read_bytes()
        for source,raw in parts.items():
            try:
                obj=json.loads(raw)
            except json.JSONDecodeError:
                check(case in ("bad-json","bad-companion"),"Unexpected broken JSON")
                continue
            check(case not in ("bad-json","bad-companion"),"Missing JSON fault")
            meta=obj["item"]["metadata"]
            check(obj["schema"]=="guidevault.item-metadata.v1" and meta["title"]==d["title"]
                  and meta["kind"]==d["kind"] and meta["languageTag"]==d["language"]
                  and meta["region"]==d["region"], "Metadata mismatch")
            if case=="missing-publisher":
                check("publisher" not in meta,case)
            if case=="conflict":
                check(meta["publisher"]==("Orbit Press" if source=="embedded" else "Companion Press"),case)
    return docs


def run(profile):
    with tempfile.TemporaryDirectory(prefix="guidevault-28d-") as temp:
        a,b=Path(temp)/"first",Path(temp)/"second"
        generate(a,profile)
        docs=verify(a)
        generate(b,"smoke")
        check(docs[:25]==verify(b),"Baseline fixture drift")
        for p in b.rglob("*"):
            if p.is_file() and (profile=="smoke" or p.name!="expected.json"):
                check(digest(p)==digest(a/p.relative_to(b)),f"Nonrepeatable {p.name}")
        try:
            generate(a,"smoke")
        except FileExistsError:
            pass
        else:
            raise ValueError("Existing directory not protected")
        missing=a/"library"/docs[19]["path"]
        moved=a/"offline.cbz"
        missing.rename(moved)
        check(not missing.exists() and digest(moved)==docs[19]["sha256"],"Unavailable document")
        moved.rename(missing)
        check(digest(missing)==docs[19]["sha256"],"Restored document")
        print(f"PASS {profile}: {len(docs)} documents, 4 kinds, 3 invalid documents, "
              "2 invalid metadata records, 1 duplicate pair. Fixture checks only.")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--configuration",default="Release",help="Runner compatibility")
    parser.add_argument("--dotnet",help="Runner compatibility")
    parser.add_argument("--profile",choices=SIZES,default="smoke")
    run(parser.parse_args().profile)
