"""Build, exercise and optionally retain one local GuideVault release image for publication."""
import argparse
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from contextlib import ExitStack
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"tests/Application"))
from application_regression_smoke import wait_for
from library import pdf

def check(ok, why):
    if not ok:
        raise RuntimeError(why)

def docker(*args, capture=True, timeout=120, data=None, env=None):
    p = subprocess.run(["docker", *args], cwd=ROOT, check=True, timeout=timeout,
                       stdout=subprocess.PIPE if capture else None, input=data, env=env)
    return p.stdout.decode().strip() if capture else None

def source_version():
    app = ROOT/"src/Guidevault.Web"
    version = ET.parse(app/"Guidevault.Web.csproj").findtext(".//Version")
    check(version and re.fullmatch(r"\d+\.\d+\.\d+",version), "Invalid project version")
    check(f'const string GuidevaultVersion = "{version}";' in (app/"Program.cs").read_text(encoding="utf-8-sig"),
          "Server version mismatch")
    check(f"const GUIDEVAULT_APP_VERSION = '{version}';" in (app/"wwwroot/app.js").read_text(encoding="utf-8-sig"),
          "UI version mismatch")
    return version

def license_env():
    env = os.environ.copy()
    if not env.get("SIXLABORS_LICENSE_B64"):
        locations = [p/"sixlabors.lic" for p in (ROOT/"src/Guidevault.Web",ROOT/"src",ROOT,ROOT.parent)]
        if env.get("SixLaborsLicenseFile"):
            locations.insert(0,Path(env["SixLaborsLicenseFile"]))
        path = next((p for p in locations if p.is_file() and p.stat().st_size),None)
        check(path,"Set SixLaborsLicenseFile to your existing Six Labors license file")
        env["SIXLABORS_LICENSE_B64"] = base64.b64encode(path.read_bytes()).decode()
    return env

class Client:
    def __init__(self,port):
        self.port = port
        self.cookie = None

    def request(self,path,payload=None,method=None,binary=False):
        con = http.client.HTTPConnection("127.0.0.1",self.port,timeout=15)
        try:
            headers = {"Content-Type":"application/json"}
            if self.cookie:
                headers["Cookie"] = self.cookie
            body = json.dumps(payload).encode() if payload is not None else None
            con.request(method or ("POST" if body else "GET"),path,body,headers)
            r = con.getresponse()
            raw = r.read()
            check(r.status==200,f"{path} returned {r.status}")
            if r.getheader("Set-Cookie"):
                self.cookie = r.getheader("Set-Cookie").split(";",1)[0]
            return raw if binary else json.loads(raw)
        finally:
            con.close()

def ready(name):
    port = docker("port",name,"5478/tcp")
    check(re.fullmatch(r"127\.0\.0\.1:\d+",port),"Expected one loopback port")
    api = Client(int(port.split(":")[1]))
    until = time.monotonic()+90
    while time.monotonic()<until:
        try:
            return api,api.request("/api/health")
        except (http.client.HTTPException,OSError):
            check(docker("inspect","-f","{{.State.Running}}",name)=="true","Container exited at startup")
            time.sleep(1)
    raise RuntimeError("Timed out waiting for container health")

def test_image(image,version,revision,token,mark):
    meta = json.loads(docker("image","inspect",image))[0]
    config = meta["Config"]
    labels = config["Labels"]
    check(meta["Os"]=="linux" and meta["Architecture"]=="amd64","Wrong image platform")
    check("5478/tcp" in (config.get("ExposedPorts") or {}) and "/data" in (config.get("Volumes") or {}),
          "Missing declared application port or data volume")
    for field,expected in [("version",version),("revision",revision),("source","https://github.com/Shredder5262/GuideVault")]:
        check(labels.get("org.opencontainers.image."+field)==expected,"Incorrect image label "+field)
    check(not any("sixlabors" in entry.lower() for entry in config["Env"]),"License variable present in runtime image")
    mark("Image platform, port, volume and OCI labels")
    original = pdf(28,"GuideVault release fixture",2)
    password = "Gv!" + secrets.token_hex(18) + "8z"
    volume = token+"-data"
    with ExitStack() as storage:
        docker("volume","create","--label","guidevault.validation="+token,volume)
        storage.callback(docker,"volume","rm",volume)
        for i in range(2):
            name = token+"-"+str(i)
            with ExitStack() as container:
                cid = docker("create","--name",name,"--label","guidevault.validation="+token,
                             "--mount","type=volume,source="+volume+",target=/data",
                             "-p","127.0.0.1::5478",image)
                container.callback(docker,"rm","-fv",cid)
                docker("start",cid)
                api,health = ready(cid)
                check(health["status"]=="healthy" and health["version"]==version and
                      health["app"].lower()=="guidevault" and health["dockerReady"],"Invalid health/version")
                status = api.request("/api/auth/status")
                if not i:
                    check(not status["configured"],"Unexpected account in clean image")
                    docker("exec",cid,"sh","-ec", """
test -s /app/Guidevault.Web.dll
test -s /app/Guidevault.Web.runtimeconfig.json
test -s /app/Guidevault.Web.deps.json
test ! -e /tmp/sixlabors.lic
test ! -e /run/secrets/sixlabors_license_b64
test -z "$(find /app -iname '*.lic' -o -name '.env' -o -name '*.pfx' -o -name '*.key')"
dotnet --list-runtimes | grep -q 'Microsoft.AspNetCore.App 8[.]'
pdfinfo -v
pdftoppm -v
pdftocairo -v
tesseract --list-langs | grep -Fx eng
/opt/guidevault-vision/bin/python -c 'import PIL, torch, torchvision, transformers'
""",timeout=180)
                    index = api.request("/index.html",binary=True)
                    for asset in ("app.js","styles.css"):
                        content = api.request("/"+asset,binary=True)
                        fingerprint = hashlib.sha256(content).hexdigest()[:16]
                        check(content and f"/{asset}?v={fingerprint}".encode() in index,"Wrong fingerprint "+asset)
                        if asset=="app.js":
                            check(f"const GUIDEVAULT_APP_VERSION = '{version}';".encode() in content,"Wrong packaged UI version")
                    mark("Runtime tools, application files, HTTP health and UI fingerprints")
                    api.request("/api/auth/setup",dict(username="fixtureadmin",password=password,email="docker@example.test"))
                    docker("exec","-i",cid,"sh","-ec","mkdir -p /data/library && cat > /data/library/release.pdf",data=original)
                else:
                    check(status["configured"],"Account lost after recreation. Check /data versus /app/data and GUIDEVAULT_DATA_PATH.")
                    api.request("/api/auth/login",dict(identity="fixtureadmin",password=password))
                user = api.request("/api/auth/status")
                check(user["authenticated"],"Login failed")
                info = api.request("/api/system/info")
                check(info["version"]==version and info["installId"] and user["user"]["userId"],"Missing app identity")
                wait_for(api,api.request("/api/library/rescan",method="POST")["taskId"])
                rows = api.request("/api/library")
                check(len(rows)==1 and rows[0]["fileName"]=="release.pdf" and rows[0]["id"],"Expected one synthetic PDF")
                item = "/api/items/"+quote(rows[0]["id"],safe="")
                check(api.request(item+"/file",binary=True)==original,"PDF content changed")
                identity = (info["installId"],user["user"]["userId"],rows[0]["id"])
                if not i:
                    saved = identity
                    api.request(item+"/bookmarks",dict(page=2,note="Release check",displayMode=2))
                else:
                    check(saved==identity,"Installation, account or document identity lost")
                pages = api.request(item+"/bookmarks")["pages"]
                check(len(pages)==1 and pages[0]["page"]==2 and pages[0]["note"]=="Release check","Bookmark lost")
                docker("stop","--time","20",cid)
                mark("Recreation, login, identity, PDF and bookmark persistence" if i else "Fresh setup, scan, PDF and bookmark")
    mark("Both test containers and named volume removed")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--retain-for-publish",action="store_true")
    parser.add_argument("--check-source",action="store_true")
    args = parser.parse_args()
    version = source_version()
    revision = subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    print("Source",version,revision,flush=True)
    if args.check_source:
        return
    check(not args.retain_for_publish or (os.getenv("GITHUB_ACTIONS")=="true" and
          os.getenv("GITHUB_EVENT_NAME") in ("push","workflow_dispatch") and os.getenv("GITHUB_OUTPUT")),
          "Retention is restricted to publishing runs")
    if os.getenv("GITHUB_ACTIONS")=="true":
        check(os.environ["GITHUB_SHA"]==revision,"Checkout SHA mismatch")
    token = "gv28g-"+uuid.uuid4().hex
    tag = "guidevault-validation:"+token
    report = ROOT/"artifacts/test-results/docker"/(token+".json")
    report.parent.mkdir(parents=True,exist_ok=True)
    result = dict(version=version,revision=revision,checks=[],passed=False)
    def mark(message):
        print("PASS",message,flush=True)
        result["checks"].append(message)
    retain = False
    try:
        try:
            cmd = ["buildx","build","--load","--platform","linux/amd64","--file","Dockerfile",
                   "--secret","id=sixlabors_license_b64,env=SIXLABORS_LICENSE_B64","--tag",tag]
            for key,value in dict(source="https://github.com/Shredder5262/GuideVault",revision=revision,
                                  version=version,title="GuideVault",description="GuideVault manual, guide, and magazine library server").items():
                cmd.extend(["--label","org.opencontainers.image."+key+"="+value])
            docker(*cmd,".",capture=False,timeout=2700,env=license_env())
            image = docker("image","inspect","-f","{{.Id}}",tag)
            check(re.fullmatch(r"sha256:[0-9a-f]{64}",image),"Invalid image ID")
            result["imageId"] = image
            test_image(image,version,revision,token,mark)
            if args.retain_for_publish:
                with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as out:
                    print("image="+image,"tag="+tag,sep="\n",file=out)
                retain = True
        finally:
            if not retain and docker("image","ls","--quiet","--filter","reference="+tag):
                docker("image","rm",tag)
                mark("Temporary image tag removed")
        result["passed"] = True
    finally:
        report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
        print("Report",report)

if __name__=="__main__":
    main()
