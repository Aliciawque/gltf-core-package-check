"""Audit core glTF image and buffer dependencies in a local release directory."""
import argparse
import json
from pathlib import Path
import re
import stat
import struct
import sys
from urllib.parse import unquote, urlsplit

MAX_JSON = 32 * 1024 * 1024


def parse(path):
    with path.open("rb") as f:
        header = f.read(12)
        total = f.seek(0, 2)
        binary = header[:4] == b"glTF"
        bin_bytes = None
        if binary:
            _, version, length = struct.unpack("<4sII", header)
            if version != 2 or length != total or total < 20:
                raise ValueError("invalid GLB header")
            f.seek(12)
            size, tag = struct.unpack("<I4s", f.read(8))
            if tag != b"JSON" or size % 4 or size > MAX_JSON or size > total - 20:
                raise ValueError("invalid GLB JSON chunk")
            data = f.read(size)
            if f.tell() < total:
                bin_size, next_tag = struct.unpack("<I4s", f.read(8))
                if bin_size % 4 or f.tell() + bin_size > total:
                    raise ValueError("invalid second GLB chunk length")
                if next_tag == b"BIN\x00":
                    bin_bytes = bin_size
        else:
            if total > MAX_JSON:
                raise ValueError("oversized glTF JSON")
            f.seek(0)
            data = f.read()
    root = json.loads(data.decode("utf-8"))
    if not isinstance(root, dict) or not isinstance(root.get("asset"), dict) or root["asset"].get("version") != "2.0":
        raise ValueError("expected a glTF 2.0 document")
    return root, binary, bin_bytes


def natural(n, minimum=0):
    if type(n) is not int or n < minimum:
        raise ValueError("invalid nonnegative integer field")
    return n


def external(uri, base, root, minimum=None):
    if not isinstance(uri, str) or not uri or any(ord(c) < 32 or ord(c) == 127 for c in uri):
        return {"storage": "invalid_uri", "ok": False}
    if uri[:5].lower() == "data:":
        return {"storage": "inline_data", "ok": "," in uri and not uri.endswith(",")}
    v = urlsplit(uri)
    if v.scheme or v.netloc or uri.startswith("//"):
        return {"storage": "nonlocal_uri", "ok": False}
    if "?" in uri or "#" in uri or re.search(r"%(?![0-9a-fA-F]{2})", uri):
        return {"storage": "unsupported_uri_path", "ok": False}
    try:
        parts = [unquote(s, errors="strict") for s in v.path.split("/")]
    except UnicodeError:
        return {"storage": "invalid_uri", "ok": False}
    if any(not s or any(c in s for c in "/\\:") or any(ord(c) < 32 or ord(c) == 127 for c in s) for s in parts):
        return {"storage": "unsupported_uri_path", "ok": False}
    local = base.joinpath(*parts)
    if not local.resolve().is_relative_to(root):
        return {"storage": "outside_release_root", "ok": False}
    # Match path components exactly even on case-insensitive filesystems.
    cur = base
    for seg in parts:
        if seg == ".":
            continue
        if seg == "..":
            cur = cur.parent
            if not cur.is_relative_to(root):
                return {"storage": "outside_release_root", "ok": False}
            continue
        if not cur.is_dir():
            return {"storage": "missing_local", "ok": False, "path": v.path}
        exact = next((p for p in cur.iterdir() if p.name == seg), None)
        if exact is None:
            mismatch = any(p.name.casefold() == seg.casefold() for p in cur.iterdir())
            return {"storage": "case_mismatch" if mismatch else "missing_local", "ok": False, "path": v.path}
        if exact.is_symlink():
            return {"storage": "symlink_not_staged", "ok": False, "path": v.path}
        cur = exact.resolve()
        if not cur.is_relative_to(root):
            return {"storage": "outside_release_root", "ok": False}
    meta = cur.stat()
    if not stat.S_ISREG(meta.st_mode):
        return {"storage": "not_a_file", "ok": False, "path": v.path}
    return {"storage": "local_file", "ok": meta.st_size >= (1 if minimum is None else minimum),
            "path": v.path, "file_bytes": meta.st_size}


def table(data, name):
    v = data.get(name, [])
    if not isinstance(v, list) or not all(isinstance(o, dict) for o in v):
        raise ValueError(f"{name} must be an array of objects")
    return v


def index(seq, i):
    return seq[i] if natural(i) < len(seq) else None


def audit(path, root, single):
    doc, binary, bin_bytes = parse(path)
    specs = table(doc, "buffers")
    views, images = table(doc, "bufferViews"), table(doc, "images")
    buffers, image_rows = [], []
    for i, spec in enumerate(specs):
        need = natural(spec.get("byteLength"), 1)
        if "uri" in spec:
            info = external(spec["uri"], path.parent, root, need)
        else:
            bound = binary and i == 0 and bin_bytes is not None
            info = {"storage": "glb_bin" if bound else "no_core_storage",
                    "ok": bound and need <= bin_bytes <= need+3}
        buffers.append({"index":i, **info})
    for i, spec in enumerate(images):
        if "uri" in spec and "bufferView" not in spec:
            info = external(spec["uri"], path.parent, root)
        elif "bufferView" in spec and "uri" not in spec:
            view = index(views, spec["bufferView"])
            source = index(buffers, view["buffer"]) if view else None
            length_ok = bool(source and natural(view.get("byteOffset", 0))+
                             natural(view.get("byteLength"), 1)<=specs[source["index"]]["byteLength"])
            info = {"storage":"buffer_view","ok":bool(source and source["ok"] and length_ok),
                    "via_buffer":source["index"] if source else None}
        else:
            info = {"storage":"invalid_image_storage","ok":False}
        image_rows.append({"index":i, **info})
    rows = buffers + image_rows
    sidecars = sum(r["storage"] == "local_file" for r in rows)
    unsupported = doc.get("extensionsRequired", [])
    if not isinstance(unsupported, list) or not all(isinstance(k,str) for k in unsupported):
        raise ValueError("extensionsRequired must be a list of names")
    passed = all(r["ok"] for r in rows) and not unsupported and (not single or not sidecars)
    return {"ok":passed,"format":"glb" if binary else "gltf","policy":"single-file" if single else "staged",
            "external_local_references":sidecars,"required_extensions_not_audited":unsupported,"buffers":buffers,"images":image_rows}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("asset",type=Path)
    p.add_argument("--root",type=Path,help="release directory, default asset's directory")
    p.add_argument("--single-file",action="store_true")
    a=p.parse_args(argv)
    try:
        path=a.asset.resolve(strict=True)
        root=a.root.resolve(strict=True) if a.root else path.parent
        if not root.is_dir() or not path.is_relative_to(root) or not path.is_file():
            raise ValueError("asset is not a regular file in the release directory")
        report=audit(path,root,a.single_file)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,struct.error):
        print("cannot inspect: invalid or unreadable input",file=sys.stderr)
        return 2
    print(json.dumps(report,indent=2,ensure_ascii=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
