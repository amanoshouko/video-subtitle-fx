"""Pack only the offline workbench build, without user data or the legacy runtime."""
from pathlib import Path
import argparse, hashlib, zipfile, tempfile, os
from html.parser import HTMLParser
class Index(HTMLParser):
    def __init__(self):super().__init__();self.paths=[]
    def handle_starttag(self,tag,attrs):
        for k,v in attrs:
            if k in ("src","href") and v and tag in ("script","link"):self.paths.append(v)
def pack(dist:Path,target:Path):
    dist=dist.resolve()
    for name in ("index.html","icon.svg","THIRD_PARTY_NOTICES.txt"):
        if not (dist/name).is_file():raise SystemExit("Incomplete frontend: "+name)
    parser=Index();parser.feed((dist/"index.html").read_text("utf-8"))
    for url in parser.paths:
        if url.startswith(("https:","http:","//")):raise SystemExit("Remote runtime resource: "+url)
        source=(dist/url.split("?",1)[0].lstrip("/")).resolve()
        if not source.is_relative_to(dist) or not source.is_file():raise SystemExit("Missing local resource: "+url)
    if target.exists():raise SystemExit("Refusing to overwrite "+str(target))
    with tempfile.NamedTemporaryFile(dir=target.parent,prefix=".subfx-release-",delete=False) as handle:
        temporary=Path(handle.name)
    try:
        with zipfile.ZipFile(temporary,"w",zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
            for file in sorted(dist.rglob("*")):
                if not file.is_file():continue
                if file.is_symlink() or not file.resolve().is_relative_to(dist):raise SystemExit("Unexpected symlink")
                relative=file.relative_to(dist).as_posix()
                if relative.startswith("."):raise SystemExit("Unexpected hidden file "+relative)
                archive.write(file,"frontend/dist/"+relative)
        # Atomic no-overwrite publication, even if another process races.
        os.link(temporary,target)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"{target.name}: {target.stat().st_size} bytes SHA256 {hashlib.sha256(target.read_bytes()).hexdigest()}")
if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--dist",type=Path,default=Path(__file__).resolve().parent/"dist")
    ap.add_argument("--out",type=Path,required=True)
    args=ap.parse_args();pack(args.dist,args.out)
