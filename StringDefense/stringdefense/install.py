"""Finds the TEKKEN 8 folder and OpenDojo's drill folder inside it."""
import re
from pathlib import Path

WIN64 = Path("Polaris", "Binaries", "Win64")
GAME = "TEKKEN 8"


def game_folder(chosen):
    """The TEKKEN 8 folder for a picked folder, or None.

    Accepts the game folder, anything inside it, or a Steam library folder.
    """
    if not str(chosen).strip():
        return None
    chosen = Path(chosen)
    for folder in (chosen, *chosen.parents, chosen / GAME, chosen / "common" / GAME,
                   chosen / "steamapps" / "common" / GAME):
        if (folder / WIN64).is_dir():
            return folder
    return None


def drills_folder(game):
    return Path(game) / WIN64 / "opendojo"


def has_opendojo(game):
    """OpenDojo is a single DLL next to the game's .exe."""
    return (Path(game) / WIN64 / "dinput8.dll").is_file()


def library_paths(vdf_text):
    """Steam's library folders, from libraryfolders.vdf."""
    return [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', vdf_text)]


def find_game():
    """The TEKKEN 8 folder Steam installed, or None."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
        listing = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
    except (ImportError, OSError):
        return None
    for library in [steam, *library_paths(listing)]:
        game = game_folder(library)
        if game:
            return game
    return None
