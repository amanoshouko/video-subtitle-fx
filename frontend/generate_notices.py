"""Generate build-time third-party notices from the pinned runtime dependency tree."""
from pathlib import Path
import hashlib
import json
import collections
ROOT=Path(__file__).resolve().parent
lock=json.loads((ROOT/"package-lock.json").read_text("utf-8"))
apache=(ROOT/"node_modules/@swc/helpers/LICENSE").read_text("utf-8")
lit=(ROOT/"node_modules/lit/LICENSE").read_text("utf-8")
isc="""ISC License

Copyright Adobe.

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE."""
blocks=collections.OrderedDict()
def add(label,body):
    body="\n".join(line.rstrip() for line in body.strip().splitlines())
    digest=hashlib.sha256(body.encode()).hexdigest()
    if digest not in blocks:blocks[digest]=[[],body]
    blocks[digest][0].append(label)
for key,item in lock["packages"].items():
    if not key or item.get("dev"):continue
    folder=ROOT/key
    if not folder.is_dir():raise SystemExit("Missing runtime dependency: "+key)
    meta=json.loads((folder/"package.json").read_text("utf-8"))
    name=meta["name"];label=f"{name} {meta['version']} ({meta.get('license','unknown')})"
    files=sorted(f for f in folder.iterdir() if f.is_file() and f.name.lower().startswith(("license","licence","notice","copying")))
    if files:
        for f in files:add(label+" — "+f.name,f.read_text("utf-8",errors="replace"))
    elif name.startswith("@spectrum-web-components/"):
        add(label+" — Adobe Spectrum Web Components; repository license, https://github.com/adobe/spectrum-web-components/blob/main/LICENSE",apache)
        if meta.get("license")=="ISC":add(label+" — package metadata ISC",isc)
    elif name=="@lit-labs/ssr-dom-shim":
        add(label+" — Lit repository BSD-3-Clause, https://github.com/lit/lit/blob/main/LICENSE",lit)
    else:raise SystemExit("Missing license text: "+label)
lines=["SubtitleFX v0.7 — Third-party notices","Pinned runtime dependencies bundled by the offline frontend. Development-only tools are not included in shipped browser assets.",""]
for labels,body in blocks.values():
    lines.extend(["="*72,*labels,"",body,""])
(ROOT/"public"/"THIRD_PARTY_NOTICES.txt").write_text("\n".join(lines),"utf-8")
print(f"{sum(len(v[0]) for v in blocks.values())} notices; {len(blocks)} distinct complete texts")
