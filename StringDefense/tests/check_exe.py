"""Checks a built StringDefense.exe on Windows, without the network.

    python tests/check_exe.py dist/StringDefense.exe
"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_stringdefense import JUNKYARD, djab

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    exe = Path(shutil.copy(sys.argv[1], tmp))
    moves = {k: dict(v, inputs=[k.rsplit(",", 1)[-1]]) for k, v in JUNKYARD.items()}
    cache = Path(tmp, "cache")
    cache.mkdir()
    (cache / "law.json").write_text(json.dumps({
        "version": djab.CACHE_VERSION, "slug": "law", "name": "Law", "fetched": "2027-01-01",
        "moves": moves}))
    result = subprocess.run([str(exe), "law"], timeout=120)
    drill = Path(tmp, "drills", "law_string_defense.drill.txt").read_text()
    assert result.returncode == 0
    assert "b+2,3,4 (" in drill and "low parry hit 2" in drill and "character:    law" in drill
    print("drill written")

    folder = Path(tmp, "opendojo")
    for _ in range(2):
        result = subprocess.run([str(exe), "law", "--load", "--out", str(folder)], timeout=120)
        assert result.returncode == 0
    names = sorted(p.name.split("_2")[0] for p in folder.iterdir())
    assert names == ["_autosave_enabled", "_autosave_law.drill.txt",
                     "law_string_defense.drill.txt", "law_string_defense"], names
    print("drill set to load by itself")

    # Without arguments the window has to open, not an error box.
    window = subprocess.Popen([str(exe)])
    try:
        titles = ""
        for _ in range(30):
            time.sleep(1)
            titles = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-Process StringDefense).MainWindowTitle"],
                capture_output=True, text=True).stdout.split("\n")
            titles = [t.strip() for t in titles if t.strip()]
            if titles:
                break
        assert titles == ["StringDefense"], titles
        print("window opened")
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(window.pid)], capture_output=True)
