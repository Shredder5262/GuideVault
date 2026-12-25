"""Generate a self-contained GuideVault test dataset. No external packages or network."""
import argparse
import hashlib
import json
import struct
import uuid
import zipfile
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

SIZES = {"smoke": 25, "standard": 250, "stress": 10000}
FOLDERS = {"Manual": "Game Manuals", "StrategyGuide": "Strategy Guides",
           "Magazine": "Magazines", "HardwareManual": "Hardware Manuals"}
CASES = Path(__file__).with_name("cases.json")


def encode(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def png(index, page):
    # Different numbered pages have different color bands and a binary identity strip.
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data)))
    w, h = 192, 256
    bg = bytes((22, 41, 68))
    marker = index * 16 + page
    accent = bytes((40 + index % 190, 90 + page * 9, 178))
    strip = b"".join((b"\xff\xff\xff" if c == "1" else accent) * 8
                     for c in format(marker, "024b"))
    rows = (b"\0" + bg*w)*24 + (b"\0" + strip)*36
    rows += (b"\0" + accent*w)*148 + (b"\0" + bg*w)*48
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w,h,8,2,0,0,0))
            + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b""))


def pdf(index, title, pages):
    refs = " ".join(f"{4+2*i} 0 R" for i in range(pages))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {pages} /Kids [{refs}] >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i in range(pages):
        text = f"GuideVault fixture {index} - {title} - {i+1}/{pages}"
        stream = f"BT /F1 14 Tf 36 550 Td ({text}) Tj ET\n".encode("ascii")
        objects += [(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 480 640] "
                     f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5+2*i} 0 R >>").encode(),
                    f"<< /Length {len(stream)} >>\nstream\n".encode()+stream+b"endstream"]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f"{n} 0 obj\n".encode()+obj+b"\nendobj\n")
    start = len(out)
    out.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Root 1 0 R /Size {len(objects)+1} >>\nstartxref\n{start}\n%%EOF\n".encode())
    return bytes(out)


def put(archive, name, data):
    entry = zipfile.ZipInfo(name, (2000,1,1,0,0,0))
    entry.create_system = 3
    entry.external_attr = 0o100644 << 16
    archive.writestr(entry, data)


def generate(root, profile):
    root = Path(root)
    base = json.loads(CASES.read_text(encoding="utf-8"))
    if len(base) != 25:
        raise ValueError("Expected 25 named scenarios")
    root.mkdir(parents=True, exist_ok=False)
    lib = root / "library"
    records = []
    games = ET.Element("LaunchBox")
    for n, (title, platform, region) in enumerate([
            ("Galactic Racer","Nintendo 64","US"), ("Galactic Racer","PlayStation","US"),
            ("Galactic Racer","Nintendo 64","JP"), ("Twin Moon","PlayStation","US"),
            ("Twin Moon","PlayStation","US")], 1):
        game = ET.SubElement(games,"Game")
        for k,v in dict(ID=str(uuid.UUID(int=n)), Title=title, Platform=platform, Region=region).items():
            ET.SubElement(game,k).text = v
    ET.ElementTree(games).write(root/"LaunchBox.xml",encoding="utf-8",xml_declaration=True)
    for i in range(1, SIZES[profile]+1):
        if i <= 25:
            kind,title,platform,region,lang,fmt,case = base[i-1]
        else:
            kind = list(FOLDERS)[i%4]
            title,platform,region,lang = f"Orbit {i:05}", "Nintendo 64", "US", "en"
            fmt,case = ("pdf" if i%8 < 4 else "cbz"), "scale"
        path = lib / FOLDERS[kind] / platform / f"{i:05} - {title}.{fmt}"
        path.parent.mkdir(parents=True,exist_ok=True)
        pages = {"no-pages":0,"broken-zip":0,"broken-pdf":0,"multipage":8,"page-order":3}.get(case,2)
        meta = dict(title=title,kind=kind,category=platform,system=platform,preferredPlatform=platform,
                    publisher="Orbit Press",languageTag=lang,region=region,year="1999")
        if kind == "Magazine":
            meta.update(series=title,issueNumber="12" if i==5 else str(i))
        if case == "missing-publisher":
            del meta["publisher"]
        payload = dict(schema="guidevault.item-metadata.v1",exportScope="item",
                       item=dict(kind=kind,format=fmt.upper(),metadata=meta,pageCount=pages,
                                 suggestedFileName=path.name,metadataStatus="Unreviewed"))
        sidecar = None
        if case == "duplicate":
            path.write_bytes((lib/records[0]["path"]).read_bytes())
        elif case in ("broken-zip","broken-pdf"):
            path.write_bytes(b"INTENTIONALLY INVALID TEST DOCUMENT " + fmt.encode())
        elif fmt == "pdf":
            path.write_bytes(pdf(i,title,pages))
        else:
            with zipfile.ZipFile(path,"x") as archive:
                for p in ([10,2,1] if case=="page-order" else range(1,pages+1)):
                    name = f"{p}.png" if case=="page-order" else f"{p:04}.png"
                    put(archive, ("pages/" if case=="nested" else "")+name, png(i,p))
                if case != "no-metadata":
                    put(archive,"guidevault.json", b'{"item":' if case=="bad-json" else encode(payload))
        if (fmt=="pdf" and pages) or case=="conflict":
            if case == "conflict":
                meta["publisher"] = "Companion Press"
            companion = path.with_name(path.name+".guidevault.json")
            companion.write_bytes(b"{" if case=="bad-companion" else encode(payload))
            sidecar = companion.relative_to(lib).as_posix()
        records.append(dict(id=i,case=case,kind=kind,platform=platform,title=title,region=region,
                            language=lang,path=path.relative_to(lib).as_posix(),pages=pages,
                            sha256=digest(path),companion=sidecar,
                            condition="invalid-document" if not pages else
                            "invalid-metadata" if case in ("bad-json","bad-companion") else "readable"))
    expected=dict(schema=1,profile=profile,documents=records,duplicatePairs=[[1,9]],
                  launchBoxCandidates={"1":[1],"2":[2],"3":[3],"24":[4,5]},
                  unavailableAfterRemoval=20)
    (root/"expected.json").write_bytes(encode(expected))
    return expected


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile",choices=SIZES,default="smoke")
    parser.add_argument("--output",type=Path,required=True,help="New directory only")
    args=parser.parse_args()
    result=generate(args.output,args.profile)
    print(f"Generated {len(result['documents'])} documents under {args.output}")
