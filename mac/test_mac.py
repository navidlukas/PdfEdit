"""PdfEdit on a Mac (GitHub's macOS runner): opens the app from its source, tries the Mac parts and takes
screenshots. Uses an invented test PDF only."""
import os, sys, time, subprocess, traceback
import pymupdf
OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "shots"); os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import pdfedit as P
tk = P.tk
results = []
def check(ok, what): results.append(("ok   " if ok else "FAIL ") + what); print(results[-1], flush=True)

# an invented test PDF: text and a picture
pdf = os.path.join(OUT, "sample.pdf")
doc = pymupdf.open(); pg = doc.new_page(width=595, height=842)
pg.insert_text((72, 90), "Site visit report", fontsize=24); pg.insert_text((72, 120), "North field, 14 November", fontsize=12)
from PIL import Image, ImageDraw
im = Image.new("RGB", (800, 500), (180, 200, 220)); dr = ImageDraw.Draw(im)
dr.ellipse((560, 60, 680, 180), fill=(240, 225, 180)); dr.rectangle((0, 380, 800, 500), fill=(170, 160, 140))
import io; b = io.BytesIO(); im.save(b, "PNG"); pg.insert_image(pymupdf.Rect(72, 150, 523, 432), stream=b.getvalue())
pg.insert_text((72, 470), "The path along the ridge was dry and easy to follow.", fontsize=11)
doc.new_page(width=595, height=842).insert_text((72, 90), "Page two", fontsize=18); doc.save(pdf)

check(P.MAC, "runs as Mac")
check(P.DATA_DIR.endswith("Library/Application Support/PdfEdit") and os.path.isdir(P.DATA_DIR), f"data folder {P.DATA_DIR}")
check(P.tk.Button is P.MacButton, "buttons are the Mac stand-in")
app = P.App(); app.geometry("1000x690+0+30")
def settle(t=0.5):
    end = time.time() + t
    while time.time() < end: app.update(); time.sleep(0.03)
def shot(name):
    app.update(); settle(0.3)
    subprocess.run(["screencapture", "-x", os.path.join(OUT, name + ".png")])
    print("shot", name, flush=True)
def kids(w):
    for c in w.winfo_children(): yield c; yield from kids(c)
try:
    settle(1.5); shot("01_start")
    check(app.ui_font.cget("size") == 13, f"text size {app.ui_font.cget('size')}")
    check(app.ui_mono.actual()["family"] in ("Menlo",), "monospace " + app.ui_mono.actual()["family"])
    app.load(pdf); settle(1.5); shot("02_open")
    check(app.doc is not None and len(app.doc) == 2, "PDF opens")
    # tools panel
    app.tools_pinned = False; app.show_tools() if hasattr(app, "show_tools") else None; settle(0.8); shot("03_tools")
    app.picture_tool("Brightness"); settle(1.5); shot("04_brightness")
    check(app.edit is not None, "Brightness opens in the panel")
    mains = [c for c in kids(app.edit.frame) if isinstance(c, P.MacButton)]
    check(len(mains) >= 2, f"{len(mains)} buttons in the panel")
    app.edit.ok(); settle(1.0); check(app.edit is None and app.dirty, "Apply works")
    app.do_undo(); settle(0.8)
    # shortcuts
    seen = app.bind()
    check("<Mod1-Key-s>" in seen or "<Command-Key-s>" in seen or any("s>" in k and ("Mod1" in k or "Command" in k) for k in seen),
          "\u2318S bound: " + ", ".join(k for k in seen if "Mod1" in k or "Command" in k)[:200])
    cvb = app.cv.bind(); check(any("Button-2" in k for k in cvb) and any("Control-Button-1" in k for k in cvb), "right-click bound")
    check("(\u2318Z)" in P.TIPS["Undo"] and "(\u21e7\u2318Z)" in P.TIPS["Redo"], "tips show \u2318: " + P.TIPS["Redo"])
    # clipboard
    seq = P.clipboard_seq(); check(isinstance(seq, int), f"clipboard change count {seq}")
    pic = {"data": b.getvalue(), "w": 200.0, "h": 125.0}
    P.copy_to_clipboard(pic); check(P.clipboard_seq() != seq, "copy changes the clipboard")
    got = P.clipboard_picture(); check(bool(got) and got.get("size") == (200.0, 125.0), f"picture back from the clipboard: {got and got.get('size')}")
    # fonts
    lib = "/System/Library/Fonts/Supplemental"
    ttf = next((os.path.join(lib, f) for f in sorted(os.listdir(lib)) if f.endswith(".ttf")), None) if os.path.isdir(lib) else None
    try: r = P.use_font_file(ttf) if ttf else None; check(r is not None, f"font registration answers ({r}, {ttf})")
    except Exception as e: check(False, f"font registration: {e!r}")
    t0 = time.time(); P.font_index(); idx = P.font_index()
    check(len(idx) > 20, f"{len(idx)} fonts indexed in {time.time() - t0:.1f}s")
    check(P.libreoffice_path() in (None, "/Applications/LibreOffice.app/Contents/MacOS/soffice"), f"LibreOffice: {P.libreoffice_path()}")
    # a message box (closes itself)
    app.after(1500, lambda: shot("05_message")); app.after(2200, lambda: [w.destroy() for w in app.winfo_children() if isinstance(w, P.Dialog)])
    app.info("PdfEdit", "This is a message box on a Mac.")
    # Add Text window
    app.after(2500, lambda: shot("06_add_text")); app.after(3200, lambda: [w.destroy() for w in app.winfo_children() if isinstance(w, P.Dialog)])
    try: app.ask_add_text()
    except Exception as e: check(False, f"Add Text window: {e!r}")
    # Text Size, Document Properties
    def text_size_shot():
        shot("07_text_size"); [w.destroy() for w in app.winfo_children() if isinstance(w, P.Dialog)]
    app.after(1500, text_size_shot); app.ask_text_size()
    app.show_info(); settle(1.5); shot("08_properties"); [w.destroy() for w in app.winfo_children() if isinstance(w, P.Dialog)]
    # Downsample and Clean Background panels
    app.downsample(); settle(2.5); shot("09_downsample"); app.end_edit(); settle(0.5)
    # save to a new file
    out = os.path.join(OUT, "saved.pdf"); app.doc.save(out); check(pymupdf.open(out).page_count == 2, "saves")
except Exception:
    check(False, "error: " + traceback.format_exc())
finally:
    with open(os.path.join(OUT, "results.txt"), "w") as f: f.write("\n".join(results) + "\n")
    print("FAILS:", [r for r in results if r.startswith("FAIL")], flush=True)
    os._exit(0)
