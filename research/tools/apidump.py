"""Turn a UE4SS object dump (UE4SS_ObjectDump.txt) into readable API listings for the game's classes.

usage: python apidump.py <UE4SS_ObjectDump.txt> <out_dir>

Writes <out_dir>/native.md (/Script/Bacchus + UINavigation) and <out_dir>/blueprint.md (/Game/Bacchus).
Take the dump while a match is running, so the match blueprints are loaded."""
from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

# object paths may contain spaces (blueprint names like "Watch Input"); attributes start at the first " [x: "
LINE = re.compile(r"^\[([0-9A-F]+)\] (\S+) (.*?)((?: \[\w+: [^\]]*\])*)\s*$")
BP_LOCAL = re.compile(r"^(CallFunc_|K2Node_|Temp_|Local_)|_ReturnValue(_\d+)?$|_ImplicitCast$")
ATTR = re.compile(r"\[(\w+): ([0-9A-F]+)\]")
CLASS_KINDS = {"Class", "BlueprintGeneratedClass", "WidgetBlueprintGeneratedClass", "AnimBlueprintGeneratedClass"}
NOISE_FUNC = re.compile(
    r"^(ExecuteUbergraph_|BndEvt__|UserConstructionScript$|Timeline_?\d*__(Finished|Update)Func$)"
    r"|__DelegateSignature$|_[0-9A-F]{32}$")


def short(path: str | None) -> str:
    if not path:
        return "?"
    return path.rsplit(".", 1)[-1].rsplit(":", 1)[-1]


class Dump:
    def __init__(self, path: Path):
        self.by_addr: dict[str, tuple[str, str, dict]] = {}
        self.classes: dict[str, dict] = {}
        self.funcs: dict[str, list[str]] = defaultdict(list)  # class path -> function paths (in order)
        self.members: dict[str, list[str]] = defaultdict(list)  # owner path -> property addrs (in order)
        self.func_flags: dict[str, dict] = {}
        with path.open(encoding="utf-8", errors="replace") as f:
            for raw in f:
                m = LINE.match(raw)
                if not m:
                    continue
                addr, kind, opath, rest = m.groups()
                attrs = dict(ATTR.findall(rest))
                self.by_addr[addr] = (kind, opath, attrs)
                if kind in CLASS_KINDS:
                    self.classes[opath] = attrs
                elif kind == "Function":
                    owner = opath.rsplit(":", 1)[0]
                    self.funcs[owner].append(opath)
                elif kind.endswith("Property") and ":" in opath:
                    owner = opath.rsplit(":", 1)[0]
                    if addr not in self.members[owner]:
                        self.members[owner].append(addr)

    def path_of(self, addr: str | None) -> str | None:
        e = self.by_addr.get(addr or "")
        return e[1] if e else None

    def type_of(self, addr: str) -> str:
        kind, _, a = self.by_addr[addr]
        base = kind.replace("Property", "")
        if kind in ("ObjectProperty", "WeakObjectProperty", "LazyObjectProperty", "InterfaceProperty"):
            t = short(self.path_of(a.get("pc")) or self.path_of(a.get("ic")))
            return t + ("*" if kind == "ObjectProperty" else f" ({base})")
        if kind == "SoftObjectProperty":
            return f"TSoftObjectPtr<{short(self.path_of(a.get('pc')))}>"
        if kind in ("ClassProperty", "SoftClassProperty"):
            return f"TSubclassOf<{short(self.path_of(a.get('mc')) or self.path_of(a.get('pc')))}>"
        if kind == "StructProperty":
            return "F" + short(self.path_of(a.get("ss")))
        if kind in ("EnumProperty", "ByteProperty") and a.get("em"):
            return "E:" + short(self.path_of(a.get("em")))
        if kind == "ArrayProperty" and a.get("ai") in self.by_addr:
            return f"TArray<{self.type_of(a['ai'])}>"
        if kind == "SetProperty" and a.get("ei") in self.by_addr:
            return f"TSet<{self.type_of(a['ei'])}>"
        if kind == "MapProperty" and a.get("kp") in self.by_addr and a.get("vp") in self.by_addr:
            return f"TMap<{self.type_of(a['kp'])}, {self.type_of(a['vp'])}>"
        return {"Bool": "bool", "Int": "int32", "Int64": "int64", "Float": "float", "Double": "double",
                "Byte": "uint8", "Str": "FString", "Name": "FName", "Text": "FText"}.get(base, base)

    def render_class(self, cpath: str) -> list[str]:
        attrs = self.classes[cpath]
        sup = self.path_of(attrs.get("sps"))
        out = [f"## {short(cpath)}", "", f"`{cpath}` : {short(sup)}", ""]
        props = [a for a in self.members.get(cpath, []) if not self.by_addr[a][0].startswith(("Multicast", "Delegate"))
                 and "UberGraphFrame" not in self.by_addr[a][1]]
        delegates = [a for a in self.members.get(cpath, []) if self.by_addr[a][0].startswith(("Multicast", "Delegate"))]
        if props:
            out.append("Properties:")
            for a in props:
                out.append(f"- `{short(self.by_addr[a][1])}`: {self.type_of(a)}")
            out.append("")
        if delegates:
            out.append("Events (delegates): " + ", ".join(f"`{short(self.by_addr[a][1])}`" for a in delegates))
            out.append("")
        funcs = [f for f in self.funcs.get(cpath, []) if not NOISE_FUNC.search(short(f))]
        if funcs:
            out.append("Functions:")
            for fp in funcs:
                params, ret = [], None
                for a in self.members.get(fp, []):
                    pname = short(self.by_addr[a][1])
                    if BP_LOCAL.search(pname):
                        continue  # blueprint local variable, not a parameter
                    if pname == "ReturnValue":
                        ret = self.type_of(a)
                    else:
                        params.append(f"{pname}: {self.type_of(a)}")
                out.append(f"- `{short(fp)}({', '.join(params)})`" + (f" -> {ret}" if ret else ""))
            out.append("")
        return out


def main():
    dump_path, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    d = Dump(dump_path)
    groups = {
        "native.md": lambda p: p.startswith(("/Script/Bacchus.", "/Script/UINavigation.")),
        "blueprint.md": lambda p: p.startswith("/Game/Bacchus/"),
    }
    for fname, pred in groups.items():
        paths = sorted((p for p in d.classes if pred(p)), key=lambda p: (p.rsplit("/", 1)[0], short(p)))
        lines = [f"# {fname[:-3]} classes ({len(paths)})", "",
                 f"Generated by research/tools/apidump.py from `{dump_path.name}`. "
                 "Parameter direction (in/out) is not in the dump; out-params usually show up as extra non-const args.", ""]
        for p in paths:
            lines += d.render_class(p)
        (out_dir / fname).write_text("\n".join(lines), encoding="utf-8")
        print(fname, len(paths), "classes")


if __name__ == "__main__":
    main()
