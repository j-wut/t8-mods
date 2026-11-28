"""Runs the Lua tests with an embedded Lua 5.4 (pip install lupa)."""
import os, shutil, sys, tempfile
from lupa import lua54

here = os.path.dirname(os.path.abspath(__file__))
mod = os.path.join(here, "..", "mod", "ReplayDrill")
total = 0

with tempfile.TemporaryDirectory() as tmp:
    os.environ["RD_TMP"] = tmp
    lua = lua54.LuaRuntime()
    lua.execute("package.path = ... .. '/?.lua;' .. package.path", os.path.join(mod, "Scripts"))
    total += lua.execute(open(os.path.join(here, "test_detector.lua")).read())

# main.lua against a stand-in UE4SS API, in a folder laid out like Win64.
with tempfile.TemporaryDirectory() as win64:
    dst = os.path.join(win64, "Mods", "ReplayDrill")
    shutil.copytree(mod, dst, ignore=shutil.ignore_patterns("dlls"))
    with open(os.path.join(dst, "ReplayDrill.ini"), "a") as f:
        f.write("\n[values]\nlevel.high = 1\nlevel.mid = 2\nlevel.low = 3\noutcome.hit = 1\noutcome.block = 2\n"
                "[characters]\n8 = Kazuya\n")
    cwd = os.getcwd()
    os.chdir(win64)
    try:
        lua = lua54.LuaRuntime()
        smoke = lua.execute(open(os.path.join(here, "test_main_smoke.lua")).read())
    finally:
        os.chdir(cwd)
    print("main.lua smoke test: " + ("ok" if smoke == 0 else f"{smoke} failed"))
    total += smoke

sys.exit(1 if total else 0)
