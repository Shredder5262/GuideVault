"""Exercise a previously built GuideVault server on localhost and disposable data.

Run after a Release build: python tests/GuideVault.IdentitySmoke/launchbox_ingress_http_smoke.py
No existing instance or connector is contacted. This verifies the HTTP contract,
not the behavior of an installed Windows connector or DreamPause's UI.
"""
import argparse
import json, os, socket, subprocess, tempfile, time, urllib.request, urllib.error
from pathlib import Path
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--dotnet", default="dotnet", help="Path to the .NET 8 host")
parser.add_argument("--configuration", default="Release")
parser.add_argument("--startup-timeout", type=float, default=60,
                    help="Maximum seconds to wait for each disposable server")

args = parser.parse_args()
if args.startup_timeout <= 0:
    parser.error("--startup-timeout must be positive")
root = Path(__file__).resolve().parents[2] / "src" / "Guidevault.Web"
dotnet = args.dotnet
dll = root / "bin" / args.configuration / "net8.0" / "Guidevault.Web.dll"
if not dll.is_file():
    parser.error(f"Build GuideVault first: {dll} is missing.")

def run(mode):
    with tempfile.TemporaryDirectory(prefix='gv21-http-') as tmp, socket.socket() as sock:
        sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]; sock.close()
        base = f'http://127.0.0.1:{port}'
        # The real project's appsettings.json may bind Kestrel to a fixed
        # service port (and Kestrel endpoints take precedence over --urls).
        # Use a disposable content root, not the source or build directory,
        # and remove inherited endpoint settings from the child only.
        env = {key: value for key, value in os.environ.items()
               if not key.upper().startswith(('KESTREL__', 'KESTREL:', 'ASPNETCORE_KESTREL', 'DOTNET_KESTREL'))}
        env.update({
            'ASPNETCORE_URLS': base,
            'ASPNETCORE_ENVIRONMENT': 'Production',
            'DOTNET_ENVIRONMENT': 'Production',
            'GUIDEVAULT_DATA_PATH': tmp,
            'GUIDEVAULT_LIBRARY_PATH': os.path.join(tmp, 'manuals'),
            'GUIDEVAULT_REQUIRE_AUTHENTICATED_LAUNCHBOX_INGRESS': str(mode),
        })
        os.mkdir(os.path.join(tmp, 'manuals'))
        os.mkdir(os.path.join(tmp, 'wwwroot'))
        with open(tmp+'/server.log','w+') as log:
            print(f"mode {mode}: starting disposable GuideVault at {base}", flush=True)
            proc=subprocess.Popen([dotnet, str(dll), '--contentRoot', tmp, '--urls', base],
                                  cwd=tmp, env=env, stdout=log, stderr=subprocess.STDOUT)
            startup_complete = False
            def req(path,data=None,cookie=None,expected=200,timeout=5):
                headers={}
                if data is not None: headers['Content-Type']='application/json'
                if cookie: headers['Cookie']=cookie
                request=urllib.request.Request(base+path, None if data is None else json.dumps(data).encode(), headers)
                try: response=urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=timeout)
                except urllib.error.HTTPError as e: response=e
                with response:
                    body=response.read()
                    assert response.code==expected,(mode,path,response.code,expected,body[:300])
                    return response.headers,body
            try:
                deadline = time.monotonic() + args.startup_timeout
                last_error = None
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        raise RuntimeError(f"GuideVault exited during startup (code {proc.returncode})")
                    try:
                        req('/api/health', timeout=min(2, max(.1, deadline-time.monotonic())))
                        if proc.poll() is not None:
                            raise RuntimeError(f"GuideVault exited during startup (code {proc.returncode})")
                        startup_complete = True
                        break
                    except (OSError, urllib.error.URLError, AssertionError) as exc:
                        last_error = str(exc)
                        time.sleep(.25)
                if not startup_complete:
                    raise RuntimeError(f"GuideVault did not become healthy within {args.startup_timeout:g}s at {base}; last error: {last_error}")
                sync='/api/integrations/launchbox/sync'; op='/api/integrations/launchbox/open'; link='/api/integrations/launchbox/browser-login-link'
                game={'games':[{'id':'goldeneye','title':'007:GoldenEye','platform':'Nintendo 64'}]}
                req(sync,game,expected=401 if mode else 200)
                req(op,{'launchBoxGameId':'missing'},expected=401 if mode else 404)
                for endpoint in [sync,op]:
                    req(endpoint,{},'guidevault_session=expired',401)
                req('/api/client/launchbox/game/goldeneye/literature',expected=401)
                password='Test-only!Password123'; headers,_=req('/api/auth/setup',{'username':'testadmin','email':'test@example.test','password':password})
                cookie=headers['Set-Cookie'].split(';')[0]
                req(sync,game,cookie)
                req(op,{'launchBoxGameId':'missing'},cookie,404)
                req('/api/integrations/launchbox/open/pending',cookie=cookie)
                req('/api/client/launchbox/game/goldeneye/literature',cookie=cookie)
                req(link,{'username':'testadmin','password':'wrong','targetUrl':'/?read=goldeneye-manual'},expected=401)
                h,b=req(link,{'username':'testadmin','password':password,'targetUrl':base+'/?read=goldeneye-manual'})
                assert h['Cache-Control']=='no-store'
                obj=json.loads(b); assert obj['success']
                from urllib.parse import urlsplit
                u=urlsplit(obj['url']); target=u.path+'?'+u.query
                h,b=req(target); reader_cookie=h['Set-Cookie'].split(';')[0]
                req('/api/client/launchbox/game/goldeneye/literature',cookie=reader_cookie)
                req(target,expected=401)
                print(f'mode {mode}: HTTP route, cookie rejection, authenticated sync/literature, one-time login link and replay passed',flush=True)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=8)
                if not startup_complete:
                    # Print only pre-authentication logs, never login-link tokens.
                    log.flush()
                    log.seek(0)
                    startup_log = log.read()
                    print("--- GuideVault startup log ---", flush=True)
                    print(startup_log[-8000:] or "(no server output)", flush=True)
                    print("--- End startup log ---", flush=True)
for mode in [0,1]: run(mode)
