import sys, struct, io
sys.stdout.reconfigure(encoding="utf-8")
p = sys.argv[1]
data = open(p,"rb").read()
h = struct.unpack_from("<16sBBHIIIIIIIII", data, 0)
(_, ver, _, _, hsz, ecount, bcount, bsize, mcount, mlen, cbs, disz, pcount) = h
cid, = struct.unpack_from("<Q", data, 56); guid = data[64:80]; flags = data[80]
seeds, = struct.unpack_from("<I", data, 84); nophc, = struct.unpack_from("<I", data, 96)
print(f"ver={ver} entries={ecount} blocks={bcount} blocksize={cbs} dirIdx={disz} flags={flags:#x} (Compressed={flags&1>0} Encrypted={flags&2>0} Signed={flags&4>0} Indexed={flags&8>0}) guid={guid.hex()}")
o = hsz + ecount*12 + ecount*10 + seeds*4 + nophc*4 + bcount*bsize
names = [data[o+i*mlen:o+(i+1)*mlen].rstrip(b"\0").decode() for i in range(mcount)]
print("compression:", names); o += mcount*mlen
if flags & 4:
    hs, = struct.unpack_from("<i", data, o); o += 4 + hs*2 + bcount*20
b = io.BytesIO(data[o:o+disz])
def fstr():
    n, = struct.unpack("<i", b.read(4))
    if n == 0: return ""
    if n > 0: s=b.read(n); return (s[:-1] if s.endswith(b"\0") else s).decode("latin1")
    return b.read(-n*2).decode("utf-16le").rstrip("\0")
mount = fstr()
nd, = struct.unpack("<i", b.read(4)); dirs = [struct.unpack("<4I", b.read(16)) for _ in range(nd)]
nf, = struct.unpack("<i", b.read(4)); fil = [struct.unpack("<3I", b.read(12)) for _ in range(nf)]
ns, = struct.unpack("<i", b.read(4)); st = [fstr() for _ in range(ns)]
INV = 0xFFFFFFFF; out = []
def walk(di, path):
    name, child, sib, ff = dirs[di]
    cur = path + (st[name] + "/" if name != INV else "")
    f = ff
    while f != INV:
        out.append(cur + st[fil[f][0]]); f = fil[f][1]
    c = child
    while c != INV:
        walk(c, cur); c = dirs[c][2]
walk(0, mount)
open("toc_files.txt","w",encoding="utf-8").write("\n".join(sorted(out)))
print("mount:", mount, "files:", len(out))
