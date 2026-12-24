"""Printing on Windows (GitHub's Windows runner): real jobs to "Microsoft Print to PDF" set to write a file,
checked page by page against the original. Invented test pages only."""
import os, sys, time, traceback
import pymupdf
OUT = os.path.abspath(sys.argv[1]); PRN, FILE = sys.argv[2], sys.argv[3]
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.abspath("."))
import pdfedit as P
res = []
def ok(c, t): res.append(("ok   " if c else "FAIL ") + t); print(res[-1], flush=True)

src = pymupdf.open()
for k, (w, h) in enumerate(((595, 842), (842, 595), (1191, 1684), (300, 400))):
    pg = src.new_page(width=w, height=h)
    pg.draw_rect(pymupdf.Rect(10, 10, w - 10, h - 10), color=(0, 0, 0.7), width=4)
    pg.draw_rect(pymupdf.Rect(w * 0.1, h * 0.3, w * 0.5, h * 0.6), color=None, fill=(0.9, 0.1, 0.1))
    pg.insert_text((40, 80), f"Page {k + 1}", fontsize=36)
    pg.insert_text((40, h - 40), "The path along the ridge was dry and easy to follow.", fontsize=12)
src.save(os.path.join(OUT, "source.pdf"))

def job(pages, **o):
    if os.path.exists(FILE): os.remove(FILE)
    opt = {"size": "fit", "orient": "auto", "tone": "colour", "duplex": False, "copies": 1, "collate": True, "setup": setup, **o}
    t = time.time(); P.print_pages(src, pages, PRN, opt, "PdfEdit test", lambda s: None)
    for _ in range(120):                                   # the spooler writes the file a moment later
        if os.path.exists(FILE) and os.path.getsize(FILE) > 0:
            try:
                d = pymupdf.open(FILE)
                if len(d): return d, time.time() - t
            except Exception: pass
        time.sleep(0.5)
    raise OSError("no output file")

def like(out_page, k, size, grey=False):
    """How far the printed page is from the original placed the same way (0: the same; 0-255)."""
    w, h = out_page.rect.width, out_page.rect.height
    info = {"paper": (w, h), "area": area_for(w, h)}
    exp = pymupdf.open(); e = exp.new_page(width=w, height=h)
    e.show_pdf_page(pymupdf.Rect(*P.print_place(src[k].rect.width, src[k].rect.height, info, size)), src, k)
    m = pymupdf.Matrix(0.5, 0.5)
    a = out_page.get_pixmap(matrix=m, colorspace=pymupdf.csGRAY); b = e.get_pixmap(matrix=m, colorspace=pymupdf.csGRAY)
    if (a.width, a.height) != (b.width, b.height): return 999
    return sum(abs(x - y) for x, y in zip(a.samples, b.samples)) / len(a.samples)

try:
    names, default = P.printers()
    ok(PRN in names, f"printers: {names}, default {default}")
    setup = P.printer_setup(PRN); ok(bool(setup) and len(setup) > 100, f"printer setup read ({len(setup)} bytes)")
    info = P.printer_info(PRN, setup)
    ok(P.paper_name(*info["paper"]) in ("A4", "Letter"), f"paper {P.paper_name(*info['paper'])} {info['paper']}, area {info['area']}, colour {info['colour']}, duplex {info['duplex']}")
    ok(P.setup_choices(P.setup_with(setup, colour=False, duplex=True)) == (False, True), "setup_with / setup_choices")
    # the printable area as the printer reports it, upright and turned
    def area_for(w, h): return (info if (w < h) == (info["paper"][0] < info["paper"][1]) else P.turned(info))["area"]
    d, secs = job([0, 1, 2, 3]); d.save(os.path.join(OUT, "fit_auto_colour.pdf"))
    ok(len(d) == 4, f"4 pages printed in {secs:.1f}s")
    ok(d[1].rect.width > d[1].rect.height and d[0].rect.width < d[0].rect.height, f"Auto turns the landscape page: {[tuple(round(v) for v in p.rect[2:]) for p in d]}")
    for k in range(4):
        diff = like(d[k], k, "fit"); ok(diff < 6, f"page {k + 1} fits as previewed (difference {diff:.2f})")
    d, _ = job([2, 3], size="actual"); d.save(os.path.join(OUT, "actual.pdf"))
    for j, k in enumerate((2, 3)):
        diff = like(d[j], k, "actual"); ok(diff < 6, f"actual size page {k + 1} (difference {diff:.2f})")
    d, _ = job([2, 3], size="shrink", orient="landscape"); d.save(os.path.join(OUT, "shrink_landscape.pdf"))
    ok(all(p.rect.width > p.rect.height for p in d), "Landscape: every page landscape")
    for j, k in enumerate((2, 3)):
        diff = like(d[j], k, "shrink"); ok(diff < 6, f"shrink page {k + 1} (difference {diff:.2f})")
    d, _ = job([0, 1], tone="grey", copies=2, collate=False); d.save(os.path.join(OUT, "grey_2copies.pdf"))
    ok(len(d) == 4, "2 copies, not collated: 4 pages")
    ok([round(p.rect.width) for p in d][0] == [round(p.rect.width) for p in d][1] and d[1].rect.width < d[2].rect.width, "order 1, 1, 2, 2")
    px = d[0].get_pixmap(matrix=pymupdf.Matrix(0.3, 0.3)); s = px.samples
    ok(all(s[i] == s[i + 1] == s[i + 2] for i in range(0, len(s), 3)), "greyscale has no colour")
    ok(len(set(s)) > 8, "greyscale keeps shades")
    d, _ = job([0], tone="bw"); d.save(os.path.join(OUT, "bw.pdf"))
    vals = set(d[0].get_pixmap(matrix=pymupdf.Matrix(1, 1), colorspace=pymupdf.csGRAY).samples)
    ok(sum(1 for v in vals if 30 < v < 225) < 40, f"black & white: (almost) only black and white ({len(vals)} levels)")
    d, _ = job([0, 1], copies=2, collate=True)
    ok(len(d) == 4 and d[1].rect.width > d[1].rect.height and d[2].rect.width < d[2].rect.height, "2 copies collated: 1, 2, 1, 2")
    # the Print window on Windows
    app = P.App(); app.geometry("1300x900+0+0"); app.update(); app.load(os.path.join(OUT, "source.pdf")); app.update()
    from PIL import ImageGrab
    def shoot():
        for _ in range(20): app.update(); time.sleep(0.05)
        ImageGrab.grab().save(os.path.join(OUT, "print_window.png"))
        dl = next(w for w in app.winfo_children() if isinstance(w, P.Dialog))
        names_shown = [str(w.cget("text")) for w in P.App.descendants(app, dl) if w.winfo_class() == "Label"]
        ok(any("paper" in t for t in names_shown), "window shows the paper: " + " | ".join(t for t in names_shown if "paper" in t))
        dl.destroy()
    app.after(1500, shoot); app.print_pdf()
except Exception:
    ok(False, traceback.format_exc())
with open(os.path.join(OUT, "results.txt"), "w") as f: f.write("\n".join(res) + "\n")
print("FAILS:", [r for r in res if r.startswith("FAIL")])
os._exit(0)
