"""Runs install/launch.ps1 in Windows PowerShell 5.1 against a fake Steam library (the real game is never touched).

Every path contains spaces, brackets and Chinese characters. By default the scripts of the source tree are tested;
set FAMU_PACKAGE to an unpacked release (the folder with start.cmd) to test that package, tracker included."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from synth import H, W, make_hand, timeline

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

REPO = Path(__file__).resolve().parents[2]
PACKAGE = os.environ.get("FAMU_PACKAGE")
GAME = "PUKEY_GODDESS_SHOT_TRICK"
EXE = f"{GAME}-Win64-Shipping.exe"
SYSTEM32 = Path(os.environ["SystemRoot"]) / "System32"
POWERSHELL = SYSTEM32 / "WindowsPowerShell" / "v1.0" / "powershell.exe"
NO_WINDOW = 0x08000000


def snapshot(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def link_or_copy(src, dst):
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


class Env:
    def __init__(self, tmp: Path):
        self.root = tmp / "玩家 的 [解压] 目录 (1)"
        if PACKAGE:
            shutil.copytree(PACKAGE, self.root, copy_function=link_or_copy)  # 350 MB, and nothing writes to it
            self.app = self.root / "app"
            self.mod_src = self.app / "mods" / "FamuGesture"
            self.entry, self.exit = self.root / "start.cmd", self.root / "uninstall.cmd"
        else:
            shutil.copytree(REPO / "install", self.root / "install")
            shutil.copytree(REPO / "mods" / "FamuGesture", self.root / "mods" / "FamuGesture")
            shutil.copy(REPO / "start-test.cmd", self.root)
            self.app = self.root / "install"
            self.mod_src = self.root / "mods" / "FamuGesture"
            self.entry = self.exit = self.root / "start-test.cmd"
        self.payload = self.app / "ue4ss-payload"

        # Steam in one place, the game in a second library that only libraryfolders.vdf knows about
        self.steam = tmp / "Steam 主 目录"
        library = tmp / "游戏 库 & [2]"
        self.bin = library / "steamapps" / "common" / GAME / GAME / "Binaries" / "Win64"
        self.bin.mkdir(parents=True)
        (self.bin / EXE).write_bytes(b"game")
        (self.bin / "tbb12.dll").write_bytes(b"game file")
        (self.steam / "steamapps").mkdir(parents=True)
        esc = lambda p: str(p).replace("\\", "\\\\")
        (self.steam / "steamapps" / "libraryfolders.vdf").write_text(
            f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{esc(self.steam)}"\n\t}}\n'
            f'\t"1"\n\t{{\n\t\t"path"\t\t"{esc(library)}"\n\t}}\n}}\n', encoding="utf-8")

        self.profile = tmp / "用户 名"
        self.saves = self.profile / "AppData" / "LocalLow" / "AllianceArts" / GAME
        self.saves.mkdir(parents=True)
        (self.saves / "GameData.sav").write_bytes(b"GVAS save")
        self.local = self.profile / "AppData" / "Local"
        self.local.mkdir()
        self.backups = self.local / "FamuGesture" / "backup" if PACKAGE else self.root / "backup"
        self.env = {**os.environ, "USERPROFILE": str(self.profile), "LOCALAPPDATA": str(self.local)}

        self.ue4ss = self.bin / "ue4ss"
        self.mods = self.ue4ss / "Mods"
        self.before = snapshot(self.bin)

    def run(self, *args, steam=True) -> subprocess.CompletedProcess:
        cmd = [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.app / "launch.ps1"), *args]
        if steam:
            cmd += ["-SteamDir", str(self.steam)]
        return self._run(cmd)

    def _run(self, cmd) -> subprocess.CompletedProcess:
        r = subprocess.run(cmd, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, timeout=180,
                           creationflags=NO_WINDOW)
        r.text = (r.stdout + r.stderr).decode("mbcs", "replace")
        return r

    def install(self, code=0):
        r = self.run("-NoLaunch")
        assert r.returncode == code, r.text
        return r

    def uninstall(self, code=0):
        r = self.run("-Uninstall")
        assert r.returncode == code, r.text
        return r


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def player_ue4ss(env: Env, mods_txt: bytes | None, folder: str = "ue4ss") -> Path:
    """UE4SS the player installed, with an own mod and own settings."""
    root = env.bin / folder if folder else env.bin
    (root / "Mods" / "OtherMod" / "Scripts").mkdir(parents=True)
    (env.bin / "dwmapi.dll").write_bytes(b"the player's loader")
    (root / "UE4SS.dll").write_bytes(b"the player's UE4SS")
    (root / "UE4SS-settings.ini").write_bytes("; 我的设置\r\n[Overrides]\r\nModsFolderPath =\r\n[Debug]\r\nConsoleEnabled = 1\r\n".encode())
    (root / "UE4SS.log").write_bytes(b"log")
    (root / "Mods" / "OtherMod" / "Scripts" / "main.lua").write_bytes(b"print('other')")
    if mods_txt is not None:
        (root / "Mods" / "mods.txt").write_bytes(mods_txt)
    env.before = snapshot(env.bin)
    return root


def test_fresh_install_then_uninstall_leaves_the_game_as_it_was(env):
    env.install()
    now = snapshot(env.bin)
    for name, data in {**env.before, **snapshot(env.payload)}.items():
        assert now.pop(name) == data
    for name, data in snapshot(env.mod_src).items():
        assert now.pop(f"ue4ss/Mods/FamuGesture/{name}") == data
    assert list(now) == ["ue4ss/famugesture-files.txt"]
    (env.ue4ss / "UE4SS.log").write_bytes(b"written while playing")
    env.uninstall()
    assert snapshot(env.bin) == env.before and not env.ue4ss.exists()


def test_running_it_again_changes_nothing_and_backs_up_only_new_saves(env):
    env.install()
    first = snapshot(env.bin)
    env.install()
    assert snapshot(env.bin) == first
    assert [p.read_bytes() for p in env.backups.rglob("*.sav")] == [b"GVAS save"]
    time.sleep(1.1)  # backup folders are named by the second
    (env.saves / "GameData.sav").write_bytes(b"GVAS later")
    env.install()
    assert sorted(p.read_bytes() for p in env.backups.rglob("*.sav")) == [b"GVAS later", b"GVAS save"]
    assert snapshot(env.saves) == {"GameData.sav": b"GVAS later"}


@pytest.mark.parametrize("mods_txt", [
    "; 我的 mod\r\nOtherMod : 1\r\nOffMod : 0\r\n\r\n; Built-in keybinds, do not move up!\r\nKeybinds : 1\r\n".encode(),
    b"OtherMod : 1\nOffMod : 0\n",
    "OtherMod : 1\r\n; 结尾没有换行".encode("gbk"),
    b"",
    None,
], ids=["keybinds-crlf", "lf", "no-final-newline-gbk", "empty", "no-mods-txt"])
def test_player_owned_ue4ss_only_gains_and_loses_our_mod(env, mods_txt):
    player_ue4ss(env, mods_txt)
    env.install()
    env.install()
    now = snapshot(env.bin)
    ours = {k for k in now if k.startswith("ue4ss/Mods/FamuGesture/")}
    assert "ue4ss/Mods/FamuGesture/Scripts/main.lua" in ours
    changed = {k for k in now if k not in ours and now[k] != env.before.get(k)}
    if mods_txt is None:
        assert not changed and "ue4ss/Mods/FamuGesture/enabled.txt" in ours
    else:
        assert changed == {"ue4ss/Mods/mods.txt"}
        text = now["ue4ss/Mods/mods.txt"]
        assert text.count(b"FamuGesture : 1") == 1 and all(line in text for line in mods_txt.splitlines())
        if b"Keybinds" in mods_txt:
            assert text.index(b"FamuGesture") < text.index(b"; Built-in keybinds")
    env.uninstall()
    assert snapshot(env.bin) == env.before


def test_player_owned_ue4ss_in_the_old_flat_layout(env):
    player_ue4ss(env, b"OtherMod : 1\r\n", folder="")
    env.install()
    assert (env.bin / "Mods" / "FamuGesture" / "Scripts" / "main.lua").exists() and not env.ue4ss.exists()
    env.uninstall()
    assert snapshot(env.bin) == env.before


def test_our_line_switched_off_by_the_player_is_switched_on_again(env):
    player_ue4ss(env, b"FamuGesture : 0\r\nOtherMod : 1\r\n")
    env.install()
    assert (env.mods / "mods.txt").read_bytes() == b"FamuGesture : 1\r\nOtherMod : 1\r\n"


def test_player_owned_ue4ss_with_a_custom_mods_folder_is_left_alone(env):
    root = player_ue4ss(env, b"OtherMod : 1\r\n")
    (root / "UE4SS-settings.ini").write_bytes(b"[Overrides]\r\nModsFolderPath = D:\\MyMods\r\n")
    env.before = snapshot(env.bin)
    env.install(code=7)
    assert snapshot(env.bin) == env.before


def add_later(env: Env) -> dict[str, bytes]:
    """What a player may do after we installed UE4SS: add a mod, switch it on, change the settings."""
    (env.mods / "LaterMod" / "Scripts").mkdir(parents=True)
    (env.mods / "LaterMod" / "Scripts" / "main.lua").write_bytes(b"print('later')")
    (env.ue4ss / "UE4SS-settings.ini").write_bytes(b"[Debug]\r\nConsoleEnabled = 1\r\n")
    txt = env.mods / "mods.txt"
    txt.write_bytes(b"LaterMod : 1\r\n" + txt.read_bytes())
    return {"ue4ss/Mods/LaterMod/Scripts/main.lua": b"print('later')",
            "ue4ss/UE4SS-settings.ini": b"[Debug]\r\nConsoleEnabled = 1\r\n"}


def test_uninstall_keeps_what_the_player_added_later(env):
    env.install()
    later = add_later(env)
    env.install()
    assert (env.ue4ss / "UE4SS-settings.ini").read_bytes() == later["ue4ss/UE4SS-settings.ini"]
    r = env.uninstall()
    now = snapshot(env.bin)
    txt = now.pop("ue4ss/Mods/mods.txt")
    assert now == {**env.before, **later}
    assert b"LaterMod : 1" in txt and b"FamuGesture" not in txt and b"ConsoleEnablerMod" not in txt
    assert "LaterMod" in r.text

    env.install()  # and installing once more brings everything back, the player's mod still enabled
    txt = (env.mods / "mods.txt").read_bytes()
    assert b"LaterMod : 1" in txt and b"FamuGesture : 1" in txt and b"BPModLoaderMod : 1" in txt
    assert (env.ue4ss / "UE4SS-settings.ini").read_bytes() == later["ue4ss/UE4SS-settings.ini"]


def test_ue4ss_replaced_by_the_player_is_no_longer_ours(env):
    env.install()
    (env.bin / "dwmapi.dll").write_bytes(b"newer loader")
    (env.ue4ss / "UE4SS.dll").write_bytes(b"newer UE4SS")
    env.install()
    env.uninstall()
    now = snapshot(env.bin)
    assert now["ue4ss/UE4SS.dll"] == b"newer UE4SS" and now["dwmapi.dll"] == b"newer loader"
    assert "ue4ss/Mods/Keybinds/Scripts/main.lua" in now
    assert not [k for k in now if "FamuGesture" in k or "famugesture" in k]
    assert b"FamuGesture" not in now["ue4ss/Mods/mods.txt"]


def test_interrupted_install_is_completed(env):
    env.install()
    complete = snapshot(env.bin)
    (env.ue4ss / "UE4SS.dll").unlink()
    shutil.rmtree(env.mods / "Keybinds")
    env.install()
    assert snapshot(env.bin) == complete


def test_update_replaces_our_old_files(env):
    import hashlib
    env.install()
    complete = snapshot(env.bin)
    listing = env.ue4ss / "famugesture-files.txt"
    text = listing.read_text(encoding="utf-8")
    for name in ("dwmapi.dll", "ue4ss/UE4SS.dll"):  # pretend an older release had installed other versions
        old = b"old " + name.encode()
        text = text.replace(hashlib.sha256(complete[name]).hexdigest(), hashlib.sha256(old).hexdigest())
        (env.bin / name).write_bytes(old)
    gone = b"shipped by the old release only"
    (env.ue4ss / "gone.txt").write_bytes(gone)
    listing.write_text(text + f"{hashlib.sha256(gone).hexdigest()}  ue4ss/gone.txt\n", encoding="utf-8")
    (env.mods / "FamuGesture" / "Scripts" / "main.lua").write_bytes(b"old mod")
    env.install()
    now = snapshot(env.bin)
    assert {k: v for k, v in now.items() if k in complete and "famugesture-files" not in k} == \
           {k: v for k, v in complete.items() if "famugesture-files" not in k}
    env.uninstall()
    assert snapshot(env.bin) == env.before


def test_another_programs_dwmapi_dll_is_not_overwritten(env):
    (env.bin / "dwmapi.dll").write_bytes(b"some other proxy")
    env.before = snapshot(env.bin)
    env.install(code=5)
    assert snapshot(env.bin) == env.before


def test_check_only_changes_nothing(env):
    r = env.run("-CheckOnly")
    assert r.returncode == 0 and str(env.bin) in r.text
    assert snapshot(env.bin) == env.before and not env.backups.exists()


def test_game_not_found(env, tmp_path):
    (env.bin / EXE).unlink()
    assert env.install(code=2).text
    assert env.run("-NoLaunch", "-GameDir", str(tmp_path), steam=False).returncode == 2


@pytest.mark.parametrize("up", [0, 2, 3])
def test_game_folder_given_by_hand(env, up):
    folder = env.bin if up == 0 else env.bin.parents[up - 1]
    r = env.run("-NoLaunch", "-GameDir", str(folder) + "\\", steam=False)
    assert r.returncode == 0, r.text
    assert (env.mods / "FamuGesture" / "Scripts" / "main.lua").exists()


def test_uninstall_without_install(env):
    env.uninstall()
    assert snapshot(env.bin) == env.before


def test_double_click_entries(env):
    def double_click(entry, options):  # Explorer also runs a .cmd as: cmd /c ""path" options"
        return env._run(f'"{SYSTEM32}\\cmd.exe" /d /c ""{entry}" {options} -SteamDir "{env.steam}""')

    r = double_click(env.entry, "-NoLaunch")
    assert (env.mods / "FamuGesture" / "Scripts" / "main.lua").exists(), r.text
    r = double_click(env.exit, "" if PACKAGE else "-Uninstall")
    assert snapshot(env.bin) == env.before, r.text


@pytest.fixture
def running_game(env):
    shutil.copy(SYSTEM32 / "PING.EXE", env.bin / EXE)
    env.before = snapshot(env.bin)
    started = []
    yield lambda: started.append(subprocess.Popen([str(env.bin / EXE), "-n", "120", "127.0.0.1"],
                                                  stdout=subprocess.DEVNULL, creationflags=NO_WINDOW))
    for p in started:
        p.kill()
        p.wait()


def test_nothing_is_installed_or_removed_while_the_game_runs(env, running_game):
    running_game()
    env.install(code=3)
    assert snapshot(env.bin) == env.before
    env.uninstall(code=3)


@pytest.mark.skipif(not PACKAGE, reason="needs the packaged tracker")
def test_packaged_tracker_is_started_with_the_game(env, running_game, tmp_path):
    env.install()
    running_game()
    rec = tmp_path / "录 制.jsonl"
    segments = [(0.5, lambda _: [make_hand("snap_ready", cx=500)]), (0.5, lambda _: [make_hand("snap_after", cx=500)])]
    with rec.open("w", encoding="utf-8") as f:
        for t, hands in timeline(*segments):
            f.write(json.dumps({"t": t, "w": W, "h": H, "hands": [h.to_json() for h in hands]}) + "\n")
    r = env.run("--replay", str(rec), "--fast", "--no-preview", "--dry-run")
    log = (env.local / "FamuGesture" / "tracker.log").read_text(encoding="utf-8")
    assert r.returncode == 0, r.text
    assert "snap by Right" in log and "loaded config overrides" in log
