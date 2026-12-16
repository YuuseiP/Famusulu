import sys; sys.stdout.reconfigure(encoding="utf-8")
import struct, sys, re, os
G = sys.argv[1]
exe = os.path.join(G, r"PUKEY_GODDESS_SHOT_TRICK\Binaries\Win64\PUKEY_GODDESS_SHOT_TRICK-Win64-Shipping.exe")
pak = os.path.join(G, r"PUKEY_GODDESS_SHOT_TRICK\Content\Paks\PUKEY_GODDESS_SHOT_TRICK-Windows.pak")
utoc = os.path.join(G, r"PUKEY_GODDESS_SHOT_TRICK\Content\Paks\PUKEY_GODDESS_SHOT_TRICK-Windows.utoc")
# version via win32 api
import ctypes
from ctypes import wintypes
ver = ctypes.windll.version
size = ver.GetFileVersionInfoSizeW(exe, None)
buf = ctypes.create_string_buffer(size)
ver.GetFileVersionInfoW(exe, 0, size, buf)
p = ctypes.c_void_p(); l = wintypes.UINT()
ver.VerQueryValueW(buf, "\\", ctypes.byref(p), ctypes.byref(l))
ffi = ctypes.string_at(p.value, l.value)
ms, ls = struct.unpack_from("<II", ffi, 8)
print("FileVersion:", ms>>16, ms&0xffff, ls>>16, ls&0xffff)
for key in ["ProductVersion","FileDescription","ProductName","CompanyName","LegalCopyright"]:
    for lang in ["040904b0","000004b0"]:
        if ver.VerQueryValueW(buf, f"\\StringFileInfo\\{lang}\\{key}", ctypes.byref(p), ctypes.byref(l)) and l.value:
            print(key, "=", ctypes.wstring_at(p.value, l.value)); break
# pak footer
with open(pak,"rb") as f:
    f.seek(0,2); sz=f.tell()
    f.seek(sz-512); tail=f.read()
idx = tail.rfind(struct.pack("<I",0x5A6F12E1))
print("pak magic at tail offset", idx)
if idx>=0:
    pre = tail[idx-17:idx]
    print("encKeyGuid:", pre[:16].hex(), "bEncryptedIndex:", pre[16])
    mag, verp, off, isz = struct.unpack_from("<IIqq", tail, idx)
    print("pak version", verp, "indexOffset", off, "indexSize", isz)
    comp = tail[idx+20+8+20:]
    names = re.findall(rb"[A-Za-z]{3,31}", tail[idx+20:])
    print("compression names:", names[:6])
# utoc header
with open(utoc,"rb") as f: h=f.read(144)
print("utoc magic:", h[:16])
ver_t = h[16]
print("utoc version", ver_t)
# container flags offset in FIoStoreTocHeader: after ... we search approx
hdr = struct.unpack_from("<16sB3xIIIIIIQQIIIIII", h, 0)
print("hdr fields:", hdr[1:])
