"""PdfEdit for Mac: the app's starter. It runs the newest pdfedit.py: the one inside the app, or a newer one
that PdfEdit's silent update put in ~/Library/Application Support/PdfEdit (the app itself is never changed,
so its signature stays valid)."""
import os, re, runpy, sys

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
UPDATED = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "PdfEdit", "pdfedit.py")

def version(path):
    try:
        with open(path, encoding="utf-8") as f: m = re.search(r'^APP_VERSION = "([\d.]+)"', f.read(), re.M)
        return tuple(int(x) for x in m.group(1).split("."))
    except (OSError, AttributeError, ValueError):
        return ()

os.environ["PDFEDIT_APP_DIR"] = HERE                     # the icon and the bundled files
sys.argv = [a for a in sys.argv if not a.startswith("-psn_")]   # (older macOS adds a process number)
own = os.path.join(HERE, "pdfedit.py")
script = UPDATED if version(UPDATED) > version(own) else own
try:
    runpy.run_path(script, run_name="__main__")
except ImportError:                                      # an update that needs something the app lacks
    if script == own: raise
    runpy.run_path(own, run_name="__main__")
