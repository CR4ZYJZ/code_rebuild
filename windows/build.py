"""Build from verified local input archives. No network, package manager or user cache."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import os
import re
import struct
import subprocess
import tempfile
from zipfile import ZipFile,ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]
WINDOWS=ROOT/"windows"
PYTHON="python-3.13.17-embed-amd64.zip"
WEBVIEW="microsoft.web.webview2.1.0.2903.40.nupkg"
INPUTS={PYTHON:"9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38",
        WEBVIEW:"ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74"}
DLLS=["Microsoft.Web.WebView2.Core.dll","Microsoft.Web.WebView2.WinForms.dll"]


def include(name):
    return bool(re.fullmatch(
        r"atlas/(?:[\w]+\.py|(?:concepts|glossary|intent|phrases)\.txt|ticket-contracts\.json|"
        r"web/[\w-]+\.(?:html|js|css))|examples/tickets/(?:review|actions|access)\.py|"
        r"evidence/deep-20270102T013300Z/(?:tickets|django|pandas|plot)\.json",name))


def git(*args):
    return subprocess.check_output(["git","-c","safe.directory="+ROOT.as_posix(),*args],cwd=ROOT)


def hashfile(p):
    return sha256(p.read_bytes()).hexdigest()


def check_inputs(inputs):
    for name,digest in INPUTS.items():
        path=inputs/name
        if not path.is_file() or hashfile(path)!=digest:
            raise ValueError("Missing or unexpected archive: "+name)


def inventory(root):
    return "".join(hashfile(p)+"  "+p.relative_to(root).as_posix()+"\n"
                   for p in sorted(root.rglob("*"),key=lambda p:p.as_posix())
                   if p.is_file() and p!=root/"SHA256SUMS")


def seal(root):
    (root/"SHA256SUMS").write_bytes(inventory(root).encode())


def verify(root):
    if not inventory(root) or (root/"SHA256SUMS").read_bytes()!=inventory(root).encode():
        raise ValueError("Incomplete or modified portable application")


def icon():
    """Draw the four-node application glyph in a 64px BGRA Windows icon resource."""
    size=64
    points=[(11,38),(30,14),(52,27),(34,51)]
    def color(x,y):
        if (max(abs(x-32)-20,0)**2+max(abs(y-32)-20,0)**2)>11**2:
            return (0,0,0,0)
        nearest=min((x-u)**2+(y-v)**2 for u,v in points)
        if nearest<40:
            return (201,242,110,255)
        if nearest>65:
            for i,(ax,ay) in enumerate(points):
                for bx,by in points[i+1:]:
                    u,v=bx-ax,by-ay
                    t=((x-ax)*u+(y-ay)*v)/(u*u+v*v)
                    if 0<=t<=1 and (ax+t*u-x)**2+(ay+t*v-y)**2<=3.3:
                        return (181,220,67,255)
        return (56,35,20,255)
    pixels=b"".join(bytes(color(x,y)) for y in reversed(range(size)) for x in range(size))
    body=struct.pack("<IiiHHIIiiII",40,size,size*2,1,32,0,len(pixels),0,0,0,0)+pixels+bytes(size*size//8)
    return struct.pack("<HHHBBBBHHII",0,1,1,size,size,0,0,1,32,len(body),22)+body


def compile_host(app,output,smoke=False,private=False):
    compiler=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory() as tmp:
        glyph=Path(tmp)/"app.ico"
        glyph.write_bytes(icon())
        cmd=[str(compiler),"/nologo","/codepage:65001","/target:winexe","/platform:x64","/optimize+",
             "/win32manifest:"+str(WINDOWS/"host.manifest"),"/win32icon:"+str(glyph),"/out:"+str(output),
             "/reference:System.Drawing.dll","/reference:System.Web.Extensions.dll","/reference:System.Windows.Forms.dll",
             *["/reference:"+str(app/d) for d in DLLS],str(WINDOWS/"Host.cs")]
        if private:
            cmd.append("/define:PRIVATE")
        if smoke:
            cmd.extend(["/define:SMOKE",str(WINDOWS/"Smoke.cs")])
        subprocess.run(cmd,check=True)


def write(root,path,data):
    out=root/path
    out.parent.mkdir(exist_ok=True,parents=True)
    with out.open("xb") as f:
        f.write(data)


def build(inputs,name,trial=False):
    if not re.fullmatch("[a-zA-Z0-9_-]{1,70}",name):
        raise ValueError("Invalid release name")
    check_inputs(inputs)
    revision=git("rev-parse","HEAD").decode().strip()
    if not trial and git("status","--porcelain","--","atlas","examples/tickets","windows"):
        raise ValueError("Commit the application and builder before release")
    dest=ROOT/".local/releases"/name
    archive=dest.with_suffix(".zip")
    if archive.exists():
        raise ValueError("Archive already exists")
    dest.mkdir(parents=True)
    app=dest/"CodeAtlas"
    app.mkdir()
    with ZipFile(inputs/PYTHON) as z:
        for file in z.namelist():
            if Path(file).name!=file:
                raise ValueError("Unexpected runtime member")
            data=b"python313.zip\n.\n..\n" if file=="python313._pth" else z.read(file)
            write(app,"runtime/"+file,data)
    with ZipFile(inputs/WEBVIEW) as z:
        for lib in DLLS:
            write(app,lib,z.read("lib/net462/"+lib))
        write(app,"WebView2Loader.dll",z.read("runtimes/win-x64/native/WebView2Loader.dll"))
        for doc in ("LICENSE.txt","NOTICE.txt"):
            write(app,"WebView2-"+doc,z.read(doc))
    sources=git("archive","--format=zip",revision,"--","atlas","examples/tickets","evidence/deep-20270102T013300Z")
    with ZipFile(BytesIO(sources)) as z:
        for path in z.namelist():
            if include(path):
                write(app,path,z.read(path))
    write(app,"READ-ME.txt",(WINDOWS/"portable.txt").read_bytes())
    write(app,"build.json",json.dumps(dict(source=revision,architecture="x64",inputs=INPUTS,
                                           trial=trial),indent=2).encode())
    compile_host(app,app/"CodeAtlas.exe")
    compile_host(app,app/"CodeAtlas-Private.exe",private=True)
    seal(app)
    verify(app)
    with ZipFile(archive,"x",compression=ZIP_DEFLATED,compresslevel=6) as z:
        for f in sorted(app.rglob("*")):
            if f.is_file():
                z.write(f,f.relative_to(dest).as_posix())
    print(json.dumps(dict(file=archive.name,bytes=archive.stat().st_size,sha256=hashfile(archive),
                          files=len(inventory(app).splitlines()),source=revision,trial=trial)))
    return archive


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("name",help="new folder and ZIP filename under .local/releases")
    cli.add_argument("--inputs",type=Path,default=ROOT/".local/windows-inputs")
    cli.add_argument("--trial",action="store_true",help="allow uncommitted Windows host code")
    cli.add_argument("--verify",type=Path,help="check extracted CodeAtlas directory instead of building")
    config=cli.parse_args()
    if config.verify:
        verify(config.verify)
    else:
        build(config.inputs,config.name,config.trial)
