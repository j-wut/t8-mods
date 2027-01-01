"""Runs a built StringDefense.exe on saved sample data, without the network.

    python tests/check_exe.py dist/StringDefense.exe
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_stringdefense import JUNKYARD, djab

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(shutil.copy(sys.argv[1], tmp))
    moves = {k: dict(v, inputs=[k.rsplit(",", 1)[-1]]) for k, v in JUNKYARD.items()}
    cache = Path(tmp, "cache")
    cache.mkdir()
    (cache / "law.json").write_text(json.dumps({
        "version": djab.CACHE_VERSION, "slug": "law", "name": "Law", "fetched": "2027-01-01",
        "moves": moves}))
    # The same answers a person would type after double-clicking it.
    result = subprocess.run([str(exe)], input="law\n\n\n\n", text=True, capture_output=True, timeout=120)
    print(result.stdout, result.stderr)
    drill = Path(tmp, "drills", "law_string_defense.drill.txt").read_text()
    assert result.returncode == 0
    assert "b+2,3,4: low parry hit 2" in drill and "character:    law" in drill
print("exe works")
