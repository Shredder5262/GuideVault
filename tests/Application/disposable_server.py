"""Run a single locally built GuideVault process in an isolated temporary root."""
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time
from urllib.parse import urlsplit


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


class Server:
    def __init__(self, sandbox, library, dotnet, dll):
        self.sandbox = sandbox.resolve()
        self.library = library.resolve()
        self.dotnet = dotnet
        self.dll = dll.resolve()
        self.cookie = None
        self.process = None
        require(self.sandbox in self.library.parents, "Input must be inside the temporary root")
        require(self.dll.is_file(), "Build the application first: " + str(dll))
        for name in ("data", "wwwroot", "home", "tmp"):
            (self.sandbox/name).mkdir(exist_ok=True)
        self.password = "Gv!" + secrets.token_hex(18) + "9x"
        self.username = "fixtureadmin"

    def request(self, path, payload=None, method=None, anonymous=False,
                expected=(200,), binary=False, timeout=15):
        url = urlsplit(path)
        require(path.startswith("/") and not url.netloc and not url.scheme and
                not path.startswith("//") and "\\" not in path, "Unexpected request path")
        require(self.process.poll() is None, "Disposable server stopped")
        headers = {}
        if self.cookie and not anonymous:
            headers["Cookie"] = self.cookie
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            conn.request(method or ("POST" if data is not None else "GET"), path, data, headers)
            response = conn.getresponse()
            raw = response.read()
            require(response.status in expected,
                    f"{url.path} returned HTTP {response.status}, expected {expected}")
            if path in ("/api/auth/setup", "/api/auth/login") and not anonymous:
                cookie = response.getheader("Set-Cookie")
                require(cookie, "Missing session cookie")
                self.cookie = cookie.split(";", 1)[0]
            if binary:
                return raw
            if not raw or response.status >= 400:
                return None
            try:
                return json.loads(raw)
            except ValueError:
                raise RuntimeError(f"Expected JSON from {url.path}") from None
        finally:
            conn.close()

    def __enter__(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{self.port}"
        allowed = {"PATH","SYSTEMROOT","WINDIR","SYSTEMDRIVE","COMSPEC","PATHEXT",
                   "DOTNET_ROOT","DOTNET_ROOT_X64","DOTNET_ROOT_ARM64","LANG","LC_ALL",
                   "PROGRAMFILES","PROGRAMFILES(X86)","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS",
                   "LD_LIBRARY_PATH","DYLD_LIBRARY_PATH","TZ","DOTNET_MULTILEVEL_LOOKUP"}
        env = {k:v for k,v in os.environ.items() if k.upper() in allowed}
        env.update({k:str(self.sandbox/"home") for k in
                    ("HOME","USERPROFILE","APPDATA","LOCALAPPDATA","DOTNET_CLI_HOME","XDG_DATA_HOME","XDG_CONFIG_HOME")})
        env.update({k:str(self.sandbox/"tmp") for k in ("TMP","TEMP","TMPDIR")})
        env.update(ASPNETCORE_URLS=base, ASPNETCORE_ENVIRONMENT="Production",
                   DOTNET_ENVIRONMENT="Production", DOTNET_CLI_TELEMETRY_OPTOUT="1",
                   GUIDEVAULT_DATA_PATH=str(self.sandbox/"data"),
                   GUIDEVAULT_LIBRARY_PATH=str(self.library),
                   GUIDEVAULT_REQUIRE_AUTHENTICATED_LAUNCHBOX_INGRESS="1")
        self.cookie = None
        with (self.sandbox/"server.log").open("ab") as log:
            self.process = subprocess.Popen(
                [self.dotnet,str(self.dll),"--contentRoot",str(self.sandbox),"--urls",base],
                cwd=self.sandbox,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic()+60
            while time.monotonic()<deadline:
                try:
                    self.request("/api/health", timeout=2, binary=True)
                    return self
                except (OSError,http.client.HTTPException):
                    time.sleep(.2)
            raise RuntimeError("Disposable GuideVault failed to start within 60s")
        except BaseException:
            self.stop()
            raise

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
        self.cookie = None

    def __exit__(self,*args):
        self.stop()
