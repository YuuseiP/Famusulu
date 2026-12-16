import sys, struct, io
sys.stdout.reconfigure(encoding="utf-8")
pak = sys.argv[1]
def fstr(b):
    n = struct.unpack("<i", b.read(4))[0]
    if n == 0: return ""
    if n > 0: s=b.read(n); return (s[:-1] if s.endswith(b"\0") else s).decode("latin1")
    return b.read(-n*2)[:-2].decode("utf-16le")
with open(pak, "rb") as f:
    f.seek(0,2); sz=f.tell(); f.seek(sz-512); tail=f.read()
    i = tail.rfind(struct.pack("<I",0x5A6F12E1))
    _, ver, off, isz = struct.unpack_from("<IIqq", tail, i)
    f.seek(off); b = io.BytesIO(f.read(isz))
    mount = fstr(b); n = struct.unpack("<i", b.read(4))[0]; seed = b.read(8)
    if struct.unpack("<I", b.read(4))[0]: b.read(8+8+20)
    hasfd = struct.unpack("<I", b.read(4))[0]
    fdo, fds = struct.unpack("<qq", b.read(16)); b.read(20)
    f.seek(fdo); d = io.BytesIO(f.read(fds))
print("mount:", mount, "entries:", n)
dc = struct.unpack("<i", d.read(4))[0]
files = []
for _ in range(dc):
    dn = fstr(d); fc = struct.unpack("<i", d.read(4))[0]
    for _ in range(fc):
        fn = fstr(d); d.read(4); files.append(dn+fn)
open("pak_files.txt","w",encoding="utf-8").write("\n".join(sorted(files)))
from collections import Counter
ext = Counter(x.rsplit(".",1)[-1].lower() for x in files)
print("by ext:", ext.most_common(20))
top = Counter("/".join(x.split("/")[:4]) for x in files)
print("top dirs:"); [print(" ", k, v) for k, v in top.most_common(30)]
