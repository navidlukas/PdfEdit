"""PdfEdit - a small PDF viewer with click-to-edit text that keeps the original font."""
import math, os, re, sys, threading, time, types

MAC = sys.platform == "darwin"
MOD = "Command" if MAC else "Control"                    # the key held for shortcuts (⌘ on a Mac)
WHEEL = 40 if MAC else 1                                 # a Mac's wheel steps are small: this makes them Windows' (120 a notch)

def keys(text):
    """Shortcut names as the keyboard shows them: Ctrl+S, on a Mac ⌘S."""
    return text.replace("Ctrl+Y", "Ctrl+Shift+Z").replace("Ctrl+Shift+", "⇧⌘").replace("Ctrl + ", "⌘ + ").replace("Ctrl+", "⌘") if MAC else text
APP_VERSION = "1.6.6"   # raise it and push to main: GitHub publishes a new release (.github/workflows/release.yml)

# ---------- right-click Combine / Convert: gather the files of all selected items ----------
# Windows starts PdfEdit once for every selected file. The first copy listens on a local-only port and
# gathers the files; every other copy hands its file to it and exits at once, before loading anything heavy.
HANDOFF_PORTS = {"--combine": 47861, "--convert": 47862}

def _handoff():
    if len(sys.argv) < 3 or sys.argv[1] not in HANDOFF_PORTS: return None
    import socket
    port = HANDOFF_PORTS[sys.argv[1]]
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        srv.bind(("127.0.0.1", port)); srv.listen(128)
        return srv                                        # this copy gathers the files
    except OSError:
        srv.close()
    data = ("\n".join(os.path.abspath(p) for p in sys.argv[2:]) + "\n").encode("utf-8")
    for _ in range(50):                                   # another copy is gathering: hand our files over
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=2) as c:
                c.sendall(data)
            sys.exit(0)
        except OSError:
            time.sleep(0.1)
    return None                                           # it couldn't be reached: do it ourselves

HANDOFF = _handoff() if __name__ == "__main__" else None   # worker processes re-run this file: not there

import tkinter as tk
from tkinter import filedialog, ttk
import tkinter.font as tkfont
import json
import pymupdf

BG = "#EFEDEA"          # light warm grey round the pages
BAR_BG = "#FFFFFF"      # the top bar and the status bar
PILL_BG = "#F4F2EF"     # the zoom pill
LINE = "#E3E0DC"        # thin lines between areas
PANEL_BG = "#FFFFFF"    # the tool panel
SCROLL_STEP = 20        # pixels per scroll step (mouse wheel notch = 3 steps, scrollbar arrow = 1)
HISTORY = 5             # undo / redo steps kept
PAGE_MARGIN = 15        # grey space round every page, on all four sides and between pages (px)
RASTER_DPI = 300        # Flatten "Standard": resolution of the page images (300 = sharp text, good for OCR later)
MAX_DPI = 600           # Flatten "As current document" / "Lossless": highest resolution used for detailed images
JPEG_QUALITY = 95       # Flatten: JPEG quality for pages with photos (95 = visually lossless)
READABLE_DPI = 150      # Flatten with a size limit: page images stay at least this sharp unless the user agrees

# ---------- core editing (no GUI) ----------

def norm(name):
    """'ABCDEF+Arial-BoldMT' -> 'arialbold' so PDF and Windows font names can be compared."""
    name = re.sub(r"^[A-Z]{6}\+", "", name or "").lower()
    name = re.sub(r"(mt|ps)$", "", re.sub(r"[^a-z0-9]", "", name))
    return name

# ---------- where PdfEdit's files are; font folders ----------
# APP_DIR: the program's own files (the Mac app tells pdfedit.py where they are: an update runs from DATA_DIR).
# DATA_DIR: settings, passwords.txt, the fonts you add and updates: next to the program on Windows (portable);
# on a Mac in the user's Application Support folder (an app's own folder may be read-only).
APP_DIR = os.environ.get("PDFEDIT_APP_DIR") or os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "PdfEdit") if MAC else APP_DIR
if MAC:
    try: os.makedirs(DATA_DIR, exist_ok=True)
    except OSError: pass
# Fonts are searched in this order: the "fonts" folder (fonts you supply yourself, may have subfolders), then
# the computer's fonts folders (Windows: the system's and the user's; Mac: the user's, the computer's, the system's).
FONT_DIRS = [os.path.join(DATA_DIR, "fonts")] + (
    [os.path.join(os.path.expanduser("~"), "Library", "Fonts"), "/Library/Fonts", "/System/Library/Fonts",
     "/System/Library/Fonts/Supplemental"] if MAC else
    [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
     os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "Windows", "Fonts") if os.environ.get("LOCALAPPDATA") else ""])
FONT_EXTS = (".ttf", ".otf", ".ttc", ".otc")

# Used only when the PDF's own font is not stored in the PDF and not found in the font folders:
# a free font with the same letter widths (or a similar look), if you put it in the fonts folder.
# (Helvetica, Times and Courier are left out: the built-in standard PDF fonts already match them.)
SUBSTITUTES = {"arial": "Arimo", "helveticaneue": "Arimo", "timesnewroman": "Tinos",   # free fonts of the same
               "couriernew": "Cousine", "calibri": "Carlito", "cambria": "Caladea",    # letter widths (or look),
               "mingliu": "Noto Serif TC", "pmingliu": "Noto Serif TC", "microsoftjhenghei": "Noto Sans TC",  # all
               "simsun": "Noto Serif SC", "nsimsun": "Noto Serif SC", "simhei": "Noto Sans SC",            # on Google
               "microsoftyahei": "Noto Sans SC", "msmincho": "Noto Serif JP", "yumincho": "Noto Serif JP",  # Fonts
               "msgothic": "Noto Sans JP", "mspgothic": "Noto Sans JP", "meiryo": "Noto Sans JP", "yugothic": "Noto Sans JP",
               "batang": "Noto Serif KR", "gulim": "Noto Sans KR", "dotum": "Noto Sans KR", "malgungothic": "Noto Sans KR",
               "suisseintl": "Inter", "sfpro": "Inter", "sfprotext": "Inter", "sfprodisplay": "Inter",
               "futura": "Jost", "gotham": "Montserrat", "proximanova": "Montserrat", "avenir": "Nunito Sans",
               "avenirnext": "Nunito Sans", "segoeui": "Selawik"}

# style words in font names -> weight (longest first, so 'semibold' is not read as 'bold')
WEIGHTS = [("extralight", 200), ("ultralight", 200), ("extrabold", 800), ("ultrabold", 800), ("semibold", 600),
           ("demibold", 600), ("hairline", 100), ("thin", 100), ("light", 300), ("medium", 500), ("heavy", 800),
           ("black", 900), ("bold", 700), ("regular", 400), ("book", 400), ("roman", 400), ("normal", 400)]
STYLE_WORDS = [w for w, _ in WEIGHTS] + ["italic", "oblique"]

def wanted_style(name, flags=0):
    """(weight, italic) the PDF font name asks for, e.g. 'SuisseIntl-Medium' -> (500, False).
    Only the style part is read ('Arial,Bold', 'Inter-SemiBold', 'InterSemiBold'), so a family name like
    'Blackadder' is not taken for Black. Shortened styles count too: '-Medi' -> Medium."""
    raw = re.sub(r"^[A-Z]{6}\+", "", name or "")
    parts = re.split(r"[-,]", raw, maxsplit=1)
    style = norm(parts[1]) if len(parts) > 1 else norm(raw)[len(family_of(raw)):]
    w = next((v for k, v in WEIGHTS if k in style), None)
    if w is None and len(style) >= 3:
        w = next((v for k, v in WEIGHTS if k.startswith(style)), None)
    w = w or 400
    if flags & 16 and w < 600: w = 700           # PDF says bold
    return w, "italic" in style or "oblique" in style or style.endswith("it") or style == "bi" or bool(flags & 2)

def family_of(name):
    """'SuisseIntl-MediumItalic' -> 'suisseintl' (style words removed from the end)."""
    n = norm(name)
    changed = True
    while changed:
        changed = False
        for w in sorted(STYLE_WORDS, key=len, reverse=True):
            if n.endswith(w) and len(n) > len(w) + 2:
                n, changed = n[:-len(w)], True
    return n

_sys_fonts, _loaded, _index_lock = None, {}, threading.Lock()
def font_index():
    """Every font file in FONT_DIRS with its names, weight and italic flag (read once; started in the
    background when the program opens, the lock makes an early edit wait until it is complete)."""
    global _sys_fonts
    with _index_lock:
        if _sys_fonts is None: _sys_fonts = build_index()
    return _sys_fonts

def build_index():
    import logging; logging.getLogger("fontTools").setLevel(logging.ERROR)   # quiet about odd timestamps etc.
    from fontTools.ttLib import TTFont, TTCollection
    found = []
    for rank, d in enumerate(FONT_DIRS):
        for root, _, files in os.walk(d) if os.path.isdir(d) else []:
            for f in sorted(files):
                if not f.lower().endswith(FONT_EXTS): continue
                path = os.path.join(root, f)
                try:
                    fh = open(path, "rb")                 # closed below, so no font file stays locked
                except OSError:
                    continue
                with fh:
                    try:
                        fonts = TTCollection(fh, lazy=True).fonts if f.lower().endswith((".ttc", ".otc")) else [TTFont(fh, lazy=True)]
                    except Exception:
                        continue
                    for i, tt in enumerate(fonts):
                        try:
                            nm = tt["name"]; get = lambda k: nm.getDebugName(k) or ""
                            fam = get(16) or get(1)
                            os2 = tt["OS/2"] if "OS/2" in tt else None
                            found.append(dict(
                                path=path, index=i, rank=rank, display=readable_name(get, f, os2, tt), famname=fam,
                                keys={norm(k) for k in (get(6), get(4), fam + (get(17) or get(2))) if k},
                                family=family_of(fam), weight=os2.usWeightClass if os2 else 400, gdi=get(1),
                                symbol=bool(os2 and getattr(os2, "ulCodePageRange1", 0) & (1 << 31)),
                                italic=bool(os2 and os2.fsSelection & 1) or bool(tt["head"].macStyle & 2),
                                variable="fvar" in tt))
                        except Exception:
                            pass
    plain = {e["famname"] for e in found if weight_step(e["weight"]) in (400, 700) or e["variable"]}
    for e in found:                                        # the font list's names: a family with Regular or Bold
        fam = e["famname"]                                 # gives its other weights their own entry
        e["listname"] = fam and (list_name(fam, e["weight"]) if fam in plain and not e["variable"] else fam)
    return found

def readable_name(get, filename, os2, tt):
    """'Liberation Sans Regular', 'Suisse Int'l Medium': family plus style, always with the style."""
    if get(16): return (get(16) + " " + (get(17) or "Regular")).strip()
    full = get(4) or get(6) or os.path.splitext(filename)[0]
    if family_of(full) != norm(full): return full                  # style already in the name
    w = os2.usWeightClass if os2 else 400
    return full + " " + style_name(w, bool(os2 and os2.fsSelection & 1) or bool(tt["head"].macStyle & 2))

def load_font(e):
    """pymupdf Font for an index entry (one font out of a .ttc collection if needed)."""
    k = (e["path"], e["index"])
    if k not in _loaded:
        try:
            if e["path"].lower().endswith((".ttc", ".otc")):
                from io import BytesIO
                from fontTools.ttLib import TTCollection
                out = BytesIO(); TTCollection(e["path"]).fonts[e["index"]].save(out)
                _loaded[k] = pymupdf.Font(fontbuffer=out.getvalue())
            else:
                _loaded[k] = pymupdf.Font(fontfile=e["path"])
        except Exception:
            _loaded[k] = None
    return _loaded[k]

def find_font(name, flags=0, family=None):
    """Best font in the folders for this PDF font name: same family, closest weight, same italic."""
    n, fam = norm(name), family or family_of(name)
    weight, italic = wanted_style(name, flags)
    best = []
    for e in font_index():
        exact = n in e["keys"] and not family
        if not (exact or same_family(e["family"], fam)): continue
        best.append(((not exact, e["family"] != fam, abs(len(e["family"]) - len(fam)),          # right family first,
                      abs(e["weight"] - weight) + 300 * (e["italic"] != italic),                # then closest weight,
                      e["variable"], e["rank"]), e))                                            # fonts folder wins ties
    for _, e in sorted(best, key=lambda b: b[0]):
        f = load_font(e)
        if f: return f, e
    return None, None

def stand_in(name):
    """The free stand-in from SUBSTITUTES for a font name (its family name), or None."""
    fam = family_of(name)
    return SUBSTITUTES.get(fam) or next((v for k, v in SUBSTITUTES.items() if fam.startswith(k)), None)

def substitute_font(name, flags=0):
    """A free stand-in from SUBSTITUTES, if it is in the font folders: (Font, index entry) or (None, None)."""
    sub = stand_in(name)
    return find_font(name, flags, family=norm(sub)) if sub else (None, None)

def covers(font, text, L=None):
    """True if the font can really draw every character. Subset fonts in PDFs often keep a character
    map entry for letters they don't contain, pointing at an empty glyph, so with the fontTools copy (L)
    the glyph's outline is checked too, not just the character map."""
    gs = None
    if L:
        try: gs = L[0].getGlyphSet()
        except Exception: gs = None
    for c in text:
        gid = font.has_glyph(ord(c))
        if not gid: return False
        if gs is not None and c.strip() and gid < len(L[1]):
            try:
                from fontTools.pens.boundsPen import BoundsPen
                pen = BoundsPen(gs); gs[L[1][gid]].draw(pen)
                if pen.bounds is None: return False      # glyph exists but has no shape
            except Exception:
                pass                                     # damaged glyph data: trust the character map
    return True

def missing(font, text, L=None):
    """The letters of text this font cannot draw."""
    return "".join(sorted({c for c in text if not covers(font, c, L)}))

_embedded, _tt, _traces = {}, {}, []
def reset_cache():
    _embedded.clear(); _tt.clear(); _traces.clear()

def traces(doc):
    """Every text run in the document with its glyph ids (read once per document)."""
    if not _traces: _traces.extend(t for p in doc for t in p.get_texttrace() if t["chars"])
    return _traces

def same_family(a, b):
    """True for one font family (names as family_of gives them): the same, or one a shortened form of the other
    ('timesnewromanps' and 'timesnew'), but not a Chinese / Japanese font's extension (PMingLiU-ExtB has only
    rare characters: it is not PMingLiU)."""
    if a == b: return True
    if not same_name(a, b): return False
    return not re.fullmatch(r".*ext[a-z]", (a if len(a) > len(b) else b)[min(len(a), len(b)):])

def same_name(a, b):
    """PDF readers shorten long font names, so 'GESSBlissTextMedium-Medi' matches '...-MediumTTF'."""
    a, b = norm(a), norm(b)
    return bool(a and b) and (a.startswith(b) or b.startswith(a))

def load_tt(doc, xref):
    """fontTools copy of an embedded TrueType font, damaged tables dropped (None if not TrueType)."""
    if xref not in _tt:
        try:
            from io import BytesIO
            from fontTools.ttLib import TTFont
            tt = TTFont(BytesIO(doc.extract_font(xref)[3]))
            for tag in list(tt.reader.keys()):  # e.g. a broken 'kern' table
                try: tt.reader[tag]
                except Exception: del tt[tag]
            _tt[xref] = (tt, tt.getGlyphOrder(), tt["head"].unitsPerEm, tt["hmtx"].metrics)
        except Exception:
            _tt[xref] = None
    return _tt[xref]

def fits(doc, xref, t):
    """Share of letters in text run t whose width equals this font's glyph width, i.e. 'did this font draw it?'"""
    L = load_tt(doc, xref)
    if not L or not t: return 0
    tt, order, upem, hm = L; ok = 0
    for u, g, o, bb in t["chars"]:
        if 0 <= g < len(order) and order[g] in hm:
            ok += abs(hm[order[g]][0] / upem * t["size"] - (bb[2] - bb[0])) < 0.02 * t["size"] + 0.05
    return ok / len(t["chars"])

def embedded_font(doc, xref, basefont):
    """Load a font from the PDF. Subset fonts often lose their character map, so rebuild it from the
    letters this exact font draws anywhere in the document (letter -> glyph)."""
    if xref not in _embedded:
        buf, f, L = doc.extract_font(xref)[3], None, load_tt(doc, xref)
        if L:
            try:
                from io import BytesIO
                from fontTools.ttLib import newTable
                from fontTools.ttLib.tables._c_m_a_p import cmap_format_12
                tt, order = L[0], L[1]; m = {}
                for t in traces(doc):
                    if same_name(t["font"], basefont) and fits(doc, xref, t) > 0.9:
                        m.update({u: order[g] for u, g, *_ in t["chars"] if 0 < g < len(order) and u > 0})
                if "cmap" in tt:
                    for st in tt["cmap"].tables:
                        if st.isUnicode(): m = {**st.cmap, **m}
                st = cmap_format_12(12); st.platformID, st.platEncID, st.format, st.reserved, st.language, st.cmap = 3, 10, 12, 0, 0, m
                tt["cmap"] = newTable("cmap"); tt["cmap"].tableVersion = 0; tt["cmap"].tables = [st]
                out = BytesIO(); tt.save(out); buf = out.getvalue()
            except Exception:
                pass
        try:
            f = pymupdf.Font(fontbuffer=buf)
        except Exception:
            pass
        _embedded[xref] = f
    return _embedded[xref]

# the 14 standard PDF fonts are often not stored in the file: use MuPDF's built-in copies, keeping bold/italic
STD_NAMES = {"helv": "Helvetica", "hebo": "Helvetica Bold", "heit": "Helvetica Oblique", "hebi": "Helvetica Bold Oblique",
             "tiro": "Times", "tibo": "Times Bold", "tiit": "Times Italic", "tibi": "Times Bold Italic",
             "cour": "Courier", "cobo": "Courier Bold", "coit": "Courier Oblique", "cobi": "Courier Bold Oblique",
             "symb": "Symbol", "zadb": "ZapfDingbats"}

def standard_font(name, flags=0):
    n = norm(name)
    if "symbol" in n: return "symb"
    if "dingbat" in n: return "zadb"
    fam = "ti" if "times" in n or "serif" in n and "sans" not in n else "co" if "courier" in n or "mono" in n else "he"
    bold = "bold" in n or "black" in n or "heavy" in n or "semibold" in n or bool(flags & 16)
    ital = "italic" in n or "oblique" in n or bool(flags & 2)
    if fam == "ti": return {(0, 0): "tiro", (1, 0): "tibo", (0, 1): "tiit", (1, 1): "tibi"}[bold, ital]
    return fam + {(0, 0): "lv" if fam == "he" else "ur", (1, 0): "bo", (0, 1): "it", (1, 1): "bi"}[bold, ital]

# ---------- Type 3 fonts ----------
# A Type 3 font has no font file: each letter is a small drawing stored in the PDF ("CharProcs"). It can't be
# loaded as a normal font, but new text can still be written with it, using only the letters it contains.

def _numbers(doc, kind_val):
    """Numbers of a PDF array value (direct or 'N 0 R')."""
    kind, val = kind_val
    if kind == "xref": val = doc.xref_object(int(val.split()[0]), compressed=True)
    return [float(v) for v in re.findall(r"-?\d*\.?\d+(?:[eE]-?\d+)?", val or "")]

class Type3Font:
    """Just enough of a font for edit_span: which letters exist, their codes and widths."""
    name = "Type 3 font"

    def __init__(self, doc, xref, span_font):
        self.xref = xref
        get = lambda k: doc.xref_get_key(xref, k)
        self.first = int(_numbers(doc, get("FirstChar"))[0]) if get("FirstChar")[0] == "int" else 0
        self.widths = _numbers(doc, get("Widths"))
        fm = _numbers(doc, get("FontMatrix")) or [0.001]
        self.fm = fm[0]
        kind, val = get("CharProcs")
        procs = doc.xref_object(int(val.split()[0]), compressed=True) if kind == "xref" else val
        drawable = set(re.findall(r"/([^\s/\[\]<>()]+)\s*\d+\s+0\s+R", procs or ""))
        kind, val = get("Encoding")
        enc = doc.xref_object(int(val.split()[0]), compressed=True) if kind == "xref" else val
        code_name, code = {}, 0
        diff = re.search(r"/Differences\s*\[(.*?)\]", enc or "", re.S)
        for tok in re.findall(r"/[^\s/\[\]<>()]+|\d+", diff.group(1) if diff else ""):
            if tok[0] == "/": code_name[code] = tok[1:]; code += 1
            else: code = int(tok)
        self.codes = {c for c, n in code_name.items() if n in drawable} or set(range(256))
        # letter -> code: from the text this font already shows (most reliable), then from glyph names
        self.map = {}
        for t in traces(doc):
            if t["font"] == span_font:
                for u, g, *_ in t["chars"]:
                    if u > 0 and 0 <= g < 256 and g in self.codes: self.map.setdefault(chr(u), g)
        try:
            from fontTools.agl import toUnicode
            for c, n in code_name.items():
                u = toUnicode(n)
                if c in self.codes and len(u) == 1: self.map.setdefault(u, c)
        except Exception:
            pass
        t = next((t for t in traces(doc) if t["font"] == span_font and t["size"]), None)
        self.space = t["spacewidth"] / t["size"] if t and t.get("spacewidth") else 0.25

    def has_glyph(self, u):
        c = chr(u)
        return 1 if c in self.map or c == " " else 0      # a missing space is drawn as a gap

    def text_length(self, c, fontsize=11):
        code = self.map.get(c)
        if code is None: return self.space * fontsize
        i = code - self.first
        w = self.widths[i] if 0 <= i < len(self.widths) else 500
        return w * self.fm * fontsize

def type3_font(doc, page, span):
    """Type3Font for this text run if it uses a usable Type 3 font, else None."""
    m = re.match(r"Type3 \((\d+) 0 R\)", span["font"])
    xref = int(m.group(1)) if m else next((x for x, ext, ftype, basefont, *_ in page.get_fonts()
                                             if ftype == "Type3" and same_name(basefont, span["font"])), None)
    if not xref or page.rotation or abs(span.get("dir", (1, 0))[1]) > 0.01: return None   # upright text only
    key = ("t3", xref, span["font"])
    if key not in _embedded:
        try: _embedded[key] = Type3Font(doc, xref, span["font"])
        except Exception: _embedded[key] = None
    return _embedded[key]

def write_type3(doc, page, font, chars, size, hs, rgb):
    """Write letters [(x, y, letter)] (page coordinates) with the PDF's own Type 3 font."""
    res = "PdfEditT3_%d" % font.xref
    kind, val = doc.xref_get_key(page.xref, "Resources")
    if kind == "xref":
        rx = int(val.split()[0]); fk, fv = doc.xref_get_key(rx, "Font")
        if fk == "xref": doc.xref_set_key(int(fv.split()[0]), res, "%d 0 R" % font.xref)
        else: doc.xref_set_key(rx, "Font/" + res, "%d 0 R" % font.xref)
    else:
        doc.xref_set_key(page.xref, "Resources/Font/" + res, "%d 0 R" % font.xref)
    to_pdf = ~page.transformation_matrix
    ops = ["q", "BT", "/%s %.4f Tf" % (res, size), "%.3f Tz" % (hs * 100), "%.4f %.4f %.4f rg" % rgb]
    for x, y, c in chars:
        code = font.map.get(c)
        if code is None: continue                          # a space without a glyph: just a gap
        p = pymupdf.Point(x, y) * to_pdf
        ops.append("1 0 0 1 %.4f %.4f Tm <%02x> Tj" % (p.x, p.y, code))
    ops += ["ET", "Q"]
    page.wrap_contents()
    cx = doc.get_new_xref(); doc.update_object(cx, "<<>>"); doc.update_stream(cx, "\n".join(ops).encode())
    kind, val = doc.xref_get_key(page.xref, "Contents")
    if kind == "array":
        doc.xref_set_key(page.xref, "Contents", val.rstrip()[:-1] + " %d 0 R]" % cx)
    elif kind == "xref" and doc.xref_is_stream(int(val.split()[0])):
        doc.xref_set_key(page.xref, "Contents", "[%s %d 0 R]" % (val, cx))
    else:
        arr = doc.xref_object(int(val.split()[0]), compressed=True)
        doc.xref_set_key(page.xref, "Contents", arr.rstrip()[:-1] + " %d 0 R]" % cx)

def pick_font(doc, page, span, text):
    """Return (Font, note, fontTools data or None, info dict for describe()): the PDF's own font if it really has every character,
    else the copy in the fonts folder / Windows fonts (closest weight), else a similar free font from
    SUBSTITUTES, else the matching standard PDF font."""
    t3 = type3_font(doc, page, span)
    if t3 and covers(t3, text):
        return t3, "original embedded font (Type 3)", None, dict(kind="original")
    cands = [(xref, basefont) for xref, ext, ftype, basefont, *_ in page.get_fonts()
             if same_name(basefont, span["font"]) and ext != "n/a" and ftype != "Type3"]
    t = span.get("trace")
    # several fonts can share a (shortened) name: try the one whose letter widths match this text first
    cands.sort(key=lambda c: (-fits(doc, c[0], t), norm(c[1]) != norm(span["font"])))
    for xref, basefont in cands:
        if load_tt(doc, xref) and t and fits(doc, xref, t) < 0.8: continue
        f, L = embedded_font(doc, xref, basefont), load_tt(doc, xref)
        if f and covers(f, text, L):
            return f, "original embedded font", L, dict(kind="original")
    flags = span.get("flags", 0)
    f, e = find_font(span["font"], flags)
    if f and covers(f, text):
        return f, "installed font " + e["display"], None, dict(e, kind="installed")
    f, e = substitute_font(span["font"], flags)
    if f and covers(f, text):
        return f, "similar font " + e["display"], None, dict(e, kind="similar")
    code = standard_font(span["font"], flags)
    return pymupdf.Font(code), "standard PDF font " + STD_NAMES[code], None, dict(kind="standard", display=STD_NAMES[code])

WEIGHT_NAMES = {100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular", 500: "Medium",
                600: "SemiBold", 700: "Bold", 800: "ExtraBold", 900: "Black"}

def weight_step(weight):
    """A font weight rounded to its step: 100 (Thin) ... 400 (Regular) ... 900 (Black)."""
    return min(900, max(100, int(round(weight / 100.0)) * 100))

def list_name(family, weight):
    """The font list's name for a family at a weight: Regular and Bold under the family name (B switches between
    them); other weights get their own entry, as in Word ('Suisse Int'l Medium'), unless the name has one."""
    w = weight_step(weight)
    return family if w in (400, 700) or family_of(family) != norm(family) else f"{family} {WEIGHT_NAMES[w]}"

def style_name(weight, italic):
    w = WEIGHT_NAMES[weight_step(weight)]
    return (w + " Italic").replace("Regular Italic", "Italic") if italic else w

def wanted_label(span):
    """Readable name of the font the PDF asks for: 'SuisseIntl' -> 'SuisseIntl Regular'."""
    if span["font"].startswith("Type3 ("): return "The PDF's Type 3 font (no name)"
    raw = re.sub(r"^[A-Z]{6}\+", "", span["font"])
    if re.search(r"[-,]", raw) or family_of(raw) != norm(raw): return raw      # style already in the name
    return raw + " " + style_name(*wanted_style(raw, span.get("flags", 0)))

def describe(span, text, info, orig=None, oinfo=None, oL=None):
    """(headline, details, colour) for the edit dialog: is the PDF's font available, and if not,
    exactly what will be used instead and how it differs."""
    GREEN, ORANGE, RED = SUCCESS, "#b26a00", ERROR
    want, kind, name = wanted_label(span), info["kind"], info.get("display", "")
    flags = span.get("flags", 0)
    weight, italic = wanted_style(span["font"], flags)
    lost = ""
    if oinfo and oinfo["kind"] in ("original", "installed") and orig is not None:
        lost = missing(orig, text, oL)
    where = "stored in the PDF" if oinfo and oinfo["kind"] == "original" else "in " + (oinfo or {}).get("display", "the font")
    letters = f"Letters not {where}: {lost}\n" if lost else ""
    if kind == "original":
        return "✔  Original font found (stored in the PDF)", "", GREEN
    if isinstance(orig, Type3Font) or span["font"].startswith("Type3 ("):     # font is in the PDF, letters are not
        unavailable = ("⚠  Letters not in the PDF's Type 3 font" if isinstance(orig, Type3Font)
                       else "⚠  The PDF's Type 3 font can't be used for this text (rotated or vertical)")
    else:
        unavailable = f"⚠  {want} is not available on this PC"
    if kind == "installed":
        same_fam = same_family(info["family"], family_of(span["font"]))
        same_style = abs(info["weight"] - weight) < 50 and info["italic"] == italic
        if same_fam and same_style:
            head = "●  Using your installed copy of the same font: " + name
            return head, (letters + "Looks the same; the letters come from your PC, not from the PDF.").strip(), ORANGE
        diff = f"{style_name(info['weight'], info['italic'])} instead of {style_name(weight, italic)}"
        return (unavailable,
                f"{letters}Will use {name} instead: same font family, different style ({diff}).", RED)
    if kind == "similar":
        return (unavailable,
                f"{letters}Will use {name} instead: a different font that looks similar (from the fonts folder).", RED)
    return (unavailable,
            f"{letters}Will use {name} instead: the built-in standard PDF font, closest basic match.", RED)

def text_style(span, font):
    """(size, horizontal stretch, letter spacing, rgb) the original text run used, measured with this font."""
    col = span["color"]
    size, ch = span.get("vsize", span["size"]), span.get("chars", [])
    adv = lambda c: font.text_length(c, fontsize=size)
    co, si = span.get("dir", (1, 0))                 # measured along the text (it can run up or down)
    if abs(co) >= 0.99: ext = lambda b: b[2] - b[0]
    elif abs(si) >= 0.99: ext = lambda b: b[3] - b[1]
    else: ext = None                                 # slanted: letter boxes say nothing about the stretch
    # stretch the original used = real letter length / the font's own length
    real = sum(ext(c["bbox"]) for c in ch if c["c"].strip()) if ext else 0
    own = sum(adv(c["c"]) for c in ch if c["c"].strip())
    hs = real / own if own and real else 1
    if abs(hs - 1) < 0.02: hs = 1
    # letter spacing the original used = real gap between letters minus the (stretched) letter length
    gaps = [(b["origin"][0] - a["origin"][0]) * co + (b["origin"][1] - a["origin"][1]) * si - hs * adv(a["c"])
            for a, b in zip(ch, ch[1:])]
    tc = sum(gaps) / len(gaps) if gaps else 0
    if abs(tc) < 0.05 * size: tc = 0
    return size, hs, tc, ((col >> 16 & 255) / 255, (col >> 8 & 255) / 255, (col & 255) / 255)

def put_chars(doc, page, font, pos, size, hs, rgb, direction=(1, 0)):
    """Draw letters [(x, y, letter)] at these exact page positions (glyphs stretched by hs). direction: the
    way the text runs as stored in the PDF ((1, 0) = left to right; text on a turned page often runs up
    or down)."""
    if not pos: return
    if isinstance(font, Type3Font):         # the PDF's own Type 3 letters
        return write_type3(doc, page, font, pos, size, hs, rgb)
    co, si = direction
    n = math.hypot(co, si) or 1; co, si = co / n, si / n
    ox, oy = pos[0][0], pos[0][1]           # stretch and turn are applied around the first letter
    tw = pymupdf.TextWriter(page.rect)
    for x, y, c in pos:
        lx, ly = (x - ox) * co + (y - oy) * si, -(x - ox) * si + (y - oy) * co   # along / across the text
        tw.append((ox + lx / hs, oy + ly), c, font=font, fontsize=size)
    turn = pymupdf.Matrix(co, -si, si, co, 0, 0)          # (TextWriter turns the other way round)
    tw.write_text(page, morph=(pymupdf.Point(ox, oy), pymupdf.Matrix(hs, 1) * turn), color=rgb)

def same_run(a, b):
    return a["text"] == b["text"] and a["chars"][0]["origin"] == b["chars"][0]["origin"]

def page_letters(page):
    """Every visible letter on the page: {letter: [(x, y), ...]}."""
    found = {}
    for s in spans(page):
        for c in s["chars"]:
            if c["c"].strip(): found.setdefault(c["c"], []).append(c["origin"])
    return found

def edit_span(doc, pno, span, text, shift=None):
    """Replace one text run with new text, same position, size, colour and (if possible) font.
    Erasing works by area, so neighbouring text that overlaps that area (e.g. a separate 'İ' inside
    'TARİH') is erased too; such letters are drawn again afterwards, in their own font and place."""
    page = doc[pno]
    font, note, *_ = pick_font(doc, page, span, text)
    r = pymupdf.Rect(span["bbox"])
    co, si = span.get("dir", (1, 0))
    if abs(si) > abs(co):                   # text running up or down: shrink across it, not along it
        w = r.width * 0.2; area = pymupdf.Rect(r.x0 + w, r.y0, r.x1 - w, r.y1)
    else:
        h = r.height * 0.2                  # shrink box so neighbouring lines are not touched
        area = pymupdf.Rect(r.x0, r.y0 + h, r.x1, r.y1 - h)
    # neighbours that may be hit, with their font chosen now (while the page still lists it)
    others = []
    for o in spans(page):
        if not same_run(o, span) and pymupdf.Rect(o["bbox"]).intersects(area):
            of = pick_font(doc, page, o, o["text"])[0]
            others.append((o, of, text_style(o, of)))
    page.add_redact_annot(area)
    apply_redactions(page, images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    if others:                              # put back neighbouring letters that were erased by mistake
        left = page_letters(page)
        for o, of, (osize, ohs, _, orgb) in others:
            lost = [(c["origin"][0], c["origin"][1], c["c"]) for c in o["chars"] if c["c"].strip()
                    and not any(abs(x - c["origin"][0]) < 0.3 and abs(y - c["origin"][1]) < 0.3 for x, y in left.get(c["c"], []))]
            put_chars(doc, page, of, lost, osize, ohs, orgb, o.get("dir", (1, 0)))
    if text:
        size, hs, _, rgb = text_style(span, font)
        if shift:                           # moved: every letter exactly as it was, just somewhere else
            dx, dy = shift
            pos = [(c["origin"][0] + dx, c["origin"][1] + dy, c["c"]) for c in span["chars"]]
        else:                               # the run's own spacing kept (a justified or tightened line stays as long)
            pos = laid_out(span, font, text, spacing=_spacing_of(span, font))[0]
        put_chars(doc, page, font, pos, size, hs, rgb, (co, si))
    return note

def _spacing_of(span, font):
    """The spacing between letters the run really has with this font: its own (Tc), plus what its letters were
    moved closer or apart (kerning, justification), shared out evenly, so new text laid out with it keeps the
    run's tightness."""
    tc, chars = text_style(span, font)[2], span["chars"]
    if len(chars) < 2: return tc
    co, si = span.get("dir", (1, 0)); (x0, y0), (x1, y1) = chars[0]["origin"], chars[-1]["origin"]
    natural = laid_out(span, font, span["text"])[0][-1]
    gap = ((x1 - x0) * co + (y1 - y0) * si) - ((natural[0] - x0) * co + (natural[1] - y0) * si)
    extra = gap / (len(chars) - 1)
    return tc + extra if abs(extra) < span["size"] * 0.3 else tc

def laid_out(span, font, text, start=None, spacing=None):
    """Where edit_span puts the letters of text in place of span: ([(x, y, letter)], length along the text), letter
    by letter from the span's start (or start), with its original stretch and spacing (or this spacing)."""
    size, hs, tc, _ = text_style(span, font)
    if spacing is not None: tc = spacing
    co, si = span.get("dir", (1, 0))
    (x0, y0), along, pos = start or span["origin"], 0.0, []
    for c in text:
        pos.append((x0 + along * hs * co, y0 + along * hs * si, c))
        along += font.text_length(c, fontsize=size) + tc / hs
    return pos, along * hs

def font_families():
    """Names of the font families in the fonts folder and installed on the computer, sorted."""
    return sorted({e["listname"] for e in font_index() if e.get("listname")}, key=str.lower)

DOC_FONTS = {}       # font list names of fonts found only inside the open PDF -> dict(doc, styles {(bold, italic): (xref, name)})
_extra_previews = {} # such a font, made usable by the window (Windows) -> (family name for Tk, False)

def stored_font_name(doc, xref):
    """(family, bold, italic) read from inside a font stored in the PDF, or None. PDFs made by Word often
    call their fonts 'CIDFont+F2': the font file itself still knows it is 'Times New Roman Bold'."""
    try:
        from io import BytesIO
        _, ext, _, buf = doc.extract_font(xref)
        if not buf: return None
        if ext in ("ttf", "otf"):
            from fontTools.ttLib import TTFont
            tt = TTFont(BytesIO(buf), lazy=True); get = lambda k: re.sub(r"^[A-Z]{6}\+", "", tt["name"].getDebugName(k) or "")
            fam = get(16) or get(1)                        # (a subset's names can carry its 'ABCDEF+' tag too)
            os2 = tt["OS/2"] if "OS/2" in tt else None
            sub = (get(17) or get(2)).lower()
            if os2 and fam: fam = list_name(fam, os2.usWeightClass)   # Medium, Light...: as in the font list
            bold = weight_step(os2.usWeightClass) == 700 if os2 else "bold" in sub
            italic = bool(os2 and os2.fsSelection & 1) or "italic" in sub or "oblique" in sub
            return (fam, bold, italic) if fam else None
        if ext == "cff":
            from fontTools.cffLib import CFFFontSet
            c = CFFFontSet(); c.decompile(BytesIO(buf), None); top = c[c.fontNames[0]]
            full = getattr(top, "FullName", "") or c.fontNames[0]
            fam = getattr(top, "FamilyName", "") or re.split(r"[-,]", c.fontNames[0])[0]
            return (fam, "bold" in full.lower(), "italic" in full.lower()) if fam else None
    except Exception:
        return None

def doc_fonts(doc, top=3, max_pages=40):
    """The fonts most used in the document, by number of letters, most used first: [(name in the font list,
    'pc' | 'pdf' | 'standard')]. A family on this computer is listed under its installed name; one that is
    only stored in the PDF gets its own entry (its letters are used for new text). Reads up to max_pages
    pages spread over the document."""
    n = len(doc)
    pages = sorted({round(k * (n - 1) / max(1, max_pages - 1)) for k in range(min(n, max_pages))}) if n else []
    real = {}                                          # font name used in the text -> (family, bold, italic, xref)
    for pno in pages:
        for xref, ext, ftype, basefont, *_ in doc[pno].get_fonts():
            bf = re.sub(r"^[A-Z]{6}\+", "", basefont)
            if norm(bf) in real or ext in ("n/a", "") or ftype == "Type3": continue
            got = stored_font_name(doc, xref)
            ob, oi = span_style({"font": bf, "flags": 0})
            real[norm(bf)] = (got[0], got[1], got[2], xref) if got else (re.split(r"[-,]", bf)[0], ob, oi, xref)
    by_family = {}                                     # the same, found by family ('Liberation Sans Narrow Regular')
    for bf, v in real.items(): by_family.setdefault(family_of(bf), v)
    count, sample, styles = {}, {}, {}
    for pno in pages:
        try: d = doc[pno].get_text("dict", flags=0)
        except Exception: continue
        for b in d.get("blocks", []):
            for l in b.get("lines", []):
                for sp in l.get("spans", []):
                    k = len(sp["text"].replace(" ", ""))
                    if not k: continue
                    name = re.sub(r"^[A-Z]{6}\+", "", sp["font"])
                    short = min((k for k in real if same_name(k, name)), key=lambda k: abs(len(k) - len(norm(name))), default=None)
                    got = real.get(norm(name)) or real.get(short) or by_family.get(family_of(name))   # (written with or
                                                    # without - and spaces, or shortened: 'Medium Regu', the closest)
                    if got:
                        fam, bo, it, xref = got
                        if xref != real.get(norm(name), (0, 0, 0, None))[3]:    # found by family: style from the name
                            bo, it = span_style(sp)
                        styles.setdefault(fam, {}).setdefault((bo, it), (xref, name))
                    else:
                        fam = re.split(r"[-,]", name)[0]
                    if not fam: continue
                    count[fam] = count.get(fam, 0) + k
                    sample.setdefault(fam, (name, sp.get("flags", 0)))
    installed = {}
    for e in font_index():
        if e.get("listname"): installed.setdefault(norm(e["listname"]), e["listname"])
    out, seen = [], set()
    for fam in sorted(count, key=lambda f: -count[f]):
        if norm(fam) in installed:                       # on this computer: its installed name
            label, kind = installed[norm(fam)], "pc"
        else:
            f, e = find_font(*sample[fam])
            if f and e and e.get("famname") and family_of(e["famname"]) == family_of(fam):
                label, kind = e["listname"], "pc"
            elif fam in styles:                          # only stored in the PDF
                label, kind = f"{fam}  (in this PDF)", "pdf"
                DOC_FONTS[label] = dict(doc=doc, styles=styles[fam])
                preview_pdf_font(doc, label, styles[fam])
            else:
                label, kind = fam, "standard"
        if label in seen: continue
        seen.add(label); out.append((label, kind))
        if len(out) == top: break
    return out

def use_font_file(path):
    """Let PdfEdit's window draw with the font in this file (only inside PdfEdit: nothing is installed). True if
    it worked (Windows and Mac)."""
    import ctypes
    if sys.platform == "win32": return bool(ctypes.windll.gdi32.AddFontResourceExW(path, 0x10, 0))   # FR_PRIVATE
    if not MAC: return False
    cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ct = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreText.framework/CoreText")
    cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
    cf.CFURLCreateFromFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool]
    ct.CTFontManagerRegisterFontsForURL.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    raw = os.fsencode(path)
    url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), False)
    try: return bool(ct.CTFontManagerRegisterFontsForURL(url, 1, None))      # 1: for this process only
    finally: cf.CFRelease(url)

def preview_pdf_font(doc, label, styles):
    """Let the window show a font that is only stored in the PDF (in the font list and text box)."""
    if not (sys.platform == "win32" or MAC) or label in _extra_previews: return
    xref, bf = styles.get((False, False)) or next(iter(styles.values()))
    try:
        import tempfile
        name, ext, _, buf = doc.extract_font(xref)
        if ext not in ("ttf", "otf") or not buf: return
        path = os.path.join(tempfile.gettempdir(), f"pdfedit-preview-{abs(hash((label, len(buf))))}.{ext}")
        with open(path, "wb") as fh: fh.write(buf)
        from fontTools.ttLib import TTFont
        gdi = TTFont(path, lazy=True)["name"].getDebugName(1)
        if gdi and use_font_file(path):
            _extra_previews[label] = (gdi, False)
            if hasattr(FontPicker, "_tk"): del FontPicker._tk     # look again at the fonts the window can use
    except Exception:
        pass

def pdf_font_for(label, bold, italic):
    """(Font, name) from a font stored in the PDF, closest style; None if it can't be loaded."""
    got = DOC_FONTS.get(label)
    if not got: return None
    st = got["styles"]
    key = min(st, key=lambda k: (k[0] != bold) * 2 + (k[1] != italic))
    xref, bf = st[key]
    try:
        f = embedded_font(got["doc"], xref, bf)
        return (f, bf + " (from this PDF)") if f else None
    except Exception:
        return None

def font_for(family, bold, italic):
    """pymupdf Font for a family name and style (from the fonts folder / installed fonts), or the built-in
    standard PDF font that looks most like it. Returns (Font, readable name)."""
    if family in DOC_FONTS:                                 # a font only stored in the open PDF
        got = pdf_font_for(family, bold, italic)
        if got: return got
        family = family.split("  (")[0]
    named = [e for e in font_index() if e.get("listname") == family]   # 'Suisse Int'l' or 'Suisse Int'l Medium'
    base = min((e["weight"] for e in named if not e["italic"]), key=lambda w: abs(w - 400), default=400)
    want_w = 700 if bold and base < 600 else base                   # (B: Medium -> Bold too)
    cands = [e for e in font_index() if named and e.get("famname") == named[0]["famname"]]
    for e in sorted(cands, key=lambda e: (abs(e["weight"] - want_w) + 300 * (e["italic"] != italic), e["variable"], e["rank"])):
        f = load_font(e)
        if f: return f, e["display"]
    code = standard_font(family + (" bold" if bold else "") + (" italic" if italic else ""))
    return pymupdf.Font(code), {"he": "Helvetica", "ti": "Times", "co": "Courier"}.get(code[:2], "Helvetica")

def write_runs(page, pivot, x0, y0, lines, size, rgb, font_of, morph=None):
    """Write styled text: lines = [[(text, bold, italic, underline[, colour]), ...], ...] (a piece without its
    own colour uses rgb), the first baseline starting
    at (x0, y0), further lines 1.25 x size lower; font_of(bold, italic) -> pymupdf Font. Everything is
    turned by morph around pivot (page coordinates as stored), the way TextWriter turns text: Matrix(a) turns it a
    degrees anticlockwise as shown, which for points (y down) is ~morph. Underlines are thin lines below the letters."""
    writers, underlines = {}, []
    for k, line in enumerate(lines):
        x, y = x0, y0 + k * size * 1.25
        for piece in line:
            t, bo, it, un = piece[:4]; col = tuple(piece[4]) if len(piece) > 4 and piece[4] else tuple(rgb)
            if not t: continue
            f = font_of(bo, it)
            tw = writers.setdefault((bo, it, col), pymupdf.TextWriter(page.rect))
            tw.append((x, y), t, font=f, fontsize=size)
            w = f.text_length(t, fontsize=size)
            if un: underlines.append((x, x + w, y + size * 0.12, col))
            x += w
    for (bo, it, col), tw in writers.items():
        tw.write_text(page, color=col, morph=(pivot, morph) if morph else None)
    if underlines:
        sh = page.new_shape()
        for xa, xb, y, col in underlines:                  # one shape per underline: each can go on its own later
            a_, b_ = pymupdf.Point(xa, y), pymupdf.Point(xb, y)
            if morph: a_, b_ = pivot + (a_ - pivot) * ~morph, pivot + (b_ - pivot) * ~morph   # (along the text)
            sh.draw_line(a_, b_); sh.finish(color=col, width=max(0.5, size * 0.06))
        sh.commit()

def _check_letters(lines, font_of, name_of):
    for line in lines:
        for t, bo, it, *_ in line:
            lost = missing(font_of(bo, it), t)
            if lost:
                raise ValueError(f"the font {name_of(bo, it)} has no letters for: {' '.join(sorted(set(lost)))[:60]}\n"
                                 "Choose another font (for example Arial or Times New Roman).")

def add_text(doc, pno, at, lines, family, size, rgb, baseline=False):
    """Write new text on page pno, its top-left corner at point at (page coordinates as shown), upright on
    the screen also on rotated pages. baseline: at is where the first line's letters sit (its left end). lines: [[(text, bold, italic, underline), ...], ...] - each line is
    written below the previous one, each piece in its own style. Returns the font names used."""
    page = doc[pno]
    fonts = {}
    def pick(bo, it):
        if (bo, it) not in fonts: fonts[bo, it] = font_for(family, bo, it)
        return fonts[bo, it]
    _check_letters(lines, lambda b, i: pick(b, i)[0], lambda b, i: pick(b, i)[1])
    p = pymupdf.Point(at) * page.derotation_matrix          # as stored in the PDF
    asc = 0 if baseline else (pick(False, False)[0].ascender or 0.8)
    write_runs(page, p, p.x, p.y + asc * size, lines, size, rgb, lambda b, i: pick(b, i)[0],
               pymupdf.Matrix(page.rotation) if page.rotation else None)
    return ", ".join(sorted({name for _, name in fonts.values()}))

def span_style(span):
    """(bold, italic) of a text run, from its font flags and name."""
    n, fl = span["font"].lower(), span.get("flags", 0)
    bold = bool(fl & 16) or any(w in n for w in ("bold", "black", "heavy", "semibold", "demi"))
    italic = bool(fl & 2) or "italic" in n or "oblique" in n
    return bold, italic

def underline_marks(page, span):
    """Lines drawn just below a text run (underlines, also under only some of its words): [Rect]. Not the top
    of a box or table cell under it (a line with upright sides from its ends, as a tick box below a word)."""
    r = pymupdf.Rect(span["bbox"]); y = span["origin"][1]; size = span["size"]
    rects = [dr["rect"] for dr in page.get_drawings()]
    upright = [v for v in rects if v.width <= 2 and v.height >= size * 0.4]
    def boxed(q): return any(v.y0 <= q.y1 + 1 and v.y1 >= q.y0 - 1 and min(abs(v.x0 - q.x0), abs(v.x1 - q.x1),
                                                                            abs(v.x1 - q.x0), abs(v.x0 - q.x1)) <= 1.5 for v in upright)
    return [q for q in rects if q.height <= max(2, size * 0.15) and y - 1 <= q.y0 <= r.y1 + size * 0.3 and q.width >= 2
            and q.x0 >= r.x0 - 2 and q.x1 <= r.x1 + 2 and not boxed(q)]

def underlined_chars(page, span):
    """For each letter of the run: True if a line is drawn below it."""
    m = underline_marks(page, span)
    return [any(q.x0 - 0.5 <= (c["bbox"][0] + c["bbox"][2]) / 2 <= q.x1 + 0.5 for q in m) for c in span["chars"]]

def restyle_span(doc, pno, span, lines, size, rgb, family=None):
    """Rewrite one text run with new styles (bold / italic / underline per word), size and colour, at the same
    place. Parts in the run's own style keep its own font (when it has all the letters); bold or italic parts
    use that family's bold / italic from the computer (or the closest standard PDF font). family: another
    font family from the computer to write the whole run in (None = keep the run's own)."""
    page = doc[pno]
    ob, oi = span_style(span)
    text = "".join(t for line in lines for t, *_ in line)
    found = find_font(span["font"], span.get("flags", 0))[1]           # (a piece's own colour wins over rgb)
    own = not family
    family = family or (found.get("listname") if found else None) or span["font"]
    fonts = {}
    def pick(bo, it):
        if (bo, it) not in fonts:
            f = None
            if own and (bo, it) == (ob, oi):
                f = pick_font(doc, page, span, text)[0]          # the run's own font
                if isinstance(f, Type3Font) or not hasattr(f, "text_length"): f = None
            fonts[bo, it] = (f, span["font"]) if f else font_for(family, bo, it)
        return fonts[bo, it]
    _check_letters(lines, lambda b, i: pick(b, i)[0], lambda b, i: pick(b, i)[1])
    old_lines = underline_marks(page, span)
    edit_span(doc, pno, span, "")                            # remove the old run (neighbours stay)
    if old_lines:                                            # and its old underlines (drawn again below as set)
        for q in old_lines: page.add_redact_annot(q + (-2, -2, 2, 2), fill=False, cross_out=False)
        redact(page)
    import math
    o = pymupdf.Point(span["origin"])
    dx, dy = span.get("dir", (1, 0))
    ang = math.degrees(math.atan2(-dy, dx))                  # a slanted / vertical run keeps its direction
    write_runs(page, o, o.x, o.y, lines, size, rgb, lambda b, i: pick(b, i)[0],
               pymupdf.Matrix(ang) if abs(ang) > 0.5 else None)
    return ", ".join(sorted({name for _, name in fonts.values()}))

def move_span(doc, pno, span, dx, dy):
    """Move one text run by (dx, dy) on the page as shown (same letters, font, size and colour)."""
    page = doc[pno]
    m = page.derotation_matrix                # shown on screen -> as stored in the PDF (rotated pages)
    d = pymupdf.Point(dx, dy) * m - pymupdf.Point(0, 0) * m
    return edit_span(doc, pno, span, span["text"], shift=(d.x, d.y))

FLATTEN_MODES = {      # Flatten window: options from the smallest file to the largest
    "standard": ("Standard (smallest)",
                 "Resolution: capped at 300 DPI.\nCompression: high-quality JPEG; text-only pages black and white,\n"
                 "packed as scanners and fax machines do (Group 4).\nFile size: smallest."),
    "document": ("As current document (medium)",
                 "Resolution: unchanged (300\u2013600 DPI).\nCompression: high-quality JPEG.\nFile size: medium."),
    "lossless": ("Lossless (best)",
                 "Resolution: unchanged (300\u2013600 DPI).\nCompression: lossless PNG.\nFile size: largest."),
}

SCAN_COVER = 0.85       # a page is a scan when one picture covers this share of it

def unturned(page):
    """The page's box as stored, before its rotation: pictures' boxes (get_image_info, get_image_rects) are in it."""
    return page.rect * page.derotation_matrix

def image_dpi(page):
    """(highest image resolution on the page in dpi or 0, True if the page is a scan:
    one image covering most of the page)."""
    best, scan, area = 0, False, abs(page.rect)
    for im in page.get_image_info():
        r = pymupdf.Rect(im["bbox"]) & unturned(page)
        if r.is_empty or r.width < 18 or r.height < 18: continue          # ignore icons under 1/4 inch
        dpi = max(im["width"] / (r.width / 72), im["height"] / (r.height / 72))
        best = max(best, dpi)
        if abs(r) > SCAN_COVER * area: scan = True
    return round(best), scan

def page_plan(page, mode):
    """(dpi, 'png' or 'jpeg') for one page in the chosen Flatten mode."""
    dpi, scan = image_dpi(page)
    has_images = dpi > 0
    if mode == "standard":
        res = RASTER_DPI
    elif scan:
        res = min(MAX_DPI, max(72, dpi))                                # keep a scan at its own resolution
    else:
        res = min(MAX_DPI, max(RASTER_DPI, dpi))
    return res, "jpeg" if has_images and mode != "lossless" else "png"

def encode_jpeg(pix, dpi):
    """High-quality JPEG. With Pillow: full colour detail (no chroma subsampling), so coloured text and
    thin lines stay crisp. Without Pillow: PyMuPDF's own JPEG at the same quality."""
    try:
        from io import BytesIO
        from PIL import Image
        out = BytesIO()
        Image.frombytes("RGB", (pix.width, pix.height), pix.samples).save(
            out, "JPEG", quality=JPEG_QUALITY, subsampling=0, dpi=(dpi, dpi))
        return out.getvalue()
    except ImportError:
        return pix.tobytes("jpeg", jpg_quality=JPEG_QUALITY)

def flatten_page(page, mode="document"):
    """One page as an image (annotations and form fields included): (image bytes, dpi, format).
    Standard: a page with only text and drawings uses the compact formats of flatten_page_jpeg (black and
    white, or few colours), about 20 KB instead of about 650 KB; the image is then a tuple for insert_page_image."""
    if mode == "standard" and not image_dpi(page)[0]:
        img = flatten_page_jpeg(page, RASTER_DPI, JPEG_QUALITY)
        fmt = img[0] if img[0] == "jpeg" else "black and white" if img[0] == "g4" or img[1][2] == 1 else "few colours"
        return img, RASTER_DPI, fmt
    dpi, fmt = page_plan(page, mode)
    pix = page.get_pixmap(dpi=dpi, annots=True, alpha=False, colorspace=pymupdf.csRGB)
    return (pix.tobytes("png") if fmt == "png" else encode_jpeg(pix, dpi)), dpi, fmt

def flatten_doc(doc, mode="document", progress=None, password=None):
    """Return (new document, list of (dpi, format) per page) where every page is a single image of the
    original page: no text, fonts, links, annotations or form fields remain (OCR is needed to get text back).
    Big documents are done on several processor cores."""
    out, used = pymupdf.open(), []
    with Workers(doc, password, jobs=len(doc)) as w:
        pages = w.map(_w_flatten, lambda a: flatten_page(doc[a[0]], a[1]), [(i, mode) for i in range(len(doc))])
        for i, (data, dpi, fmt) in enumerate(pages):
            if progress: progress(i)
            r = doc[i].rect                             # size as displayed (rotation already applied)
            new = out.new_page(width=r.width, height=r.height)
            if isinstance(data, tuple): insert_page_image(new, data)       # compact text page (Standard)
            else: new.insert_image(new.rect, stream=data)
            used.append((dpi, fmt))
    copy_metadata(doc, out)                             # same Title, Author, dates, XMP, ID as before
    return out, used

def spans(page):
    # rawdict = text with each letter's position; INHIBIT_SPACES = don't invent spaces in letter-spaced text
    # true letter height: the extractor's "size" blends height and stretch, the trace has the stretched width
    tr = {tuple(round(v, 1) for v in t["chars"][0][2]): t for t in page.get_texttrace() if t["chars"]}
    for b in page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT | pymupdf.TEXT_INHIBIT_SPACES)["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                s["dir"] = l.get("dir", (1, 0))
                for c in s["chars"]:
                    if c["c"] == "\xa0": c["c"] = " "         # a no-break space (some fonts share its shape): a space
                s["text"] = "".join(c["c"] for c in s["chars"])
                if s["text"].strip():
                    t = s["trace"] = tr.get(tuple(round(v, 1) for v in s["chars"][0]["origin"]))
                    if t and 0.3 < t["size"] / s["size"] < 3: s["vsize"] = s["size"] ** 2 / t["size"]
                    yield s

# ---------- password-protected PDFs ----------
# passwords.txt next to the program: one password per line. When a PDF needs a password, every line is
# tried in turn; only if none works does PdfEdit ask (and can add the new one to the file).
PASSWORDS_FILE = os.path.join(DATA_DIR, "passwords.txt")
PASSWORDS_HEADER = ("# PdfEdit passwords: one password per line (the whole line is the password, spaces included).\n"
                    "# PdfEdit tries every line when a PDF needs a password. Keep this file private.\n")

def saved_passwords():
    """Lines of passwords.txt (without the line ending), in order; [] if there is no file."""
    try:
        with open(PASSWORDS_FILE, "rb") as f: raw = f.read()
    except OSError:
        return []
    try: text = raw.decode("utf-8-sig")
    except UnicodeDecodeError: text = raw.decode("cp1252", "replace")      # saved by Notepad in ANSI
    return [l.rstrip("\r\n") for l in text.splitlines() if l.rstrip("\r\n")]

def remember_password(pw):
    """Add a password to passwords.txt (created if missing), unless it is already there."""
    if not pw or pw in saved_passwords(): return
    new = not os.path.exists(PASSWORDS_FILE)
    try:
        with open(PASSWORDS_FILE, "rb") as f: ends_ok = f.read().endswith(b"\n")
    except OSError:
        ends_ok = True
    with open(PASSWORDS_FILE, "a", encoding="utf-8", newline="\r\n") as f:
        f.write((PASSWORDS_HEADER if new else "" if ends_ok else "\n") + pw + "\n")

def unlock(doc, known=None):
    """Try a known password, then each line of passwords.txt. Returns (password, line number or 0) or (None, None)."""
    if known and doc.authenticate(known): return known, 0
    for n, pw in enumerate(saved_passwords(), 1):
        if doc.authenticate(pw): return pw, n
    return None, None

# ---------- metadata ----------
# A normal Save keeps all metadata exactly as it was: the Info dictionary (Title, Author, dates, Creator,
# Producer, custom fields), the XMP metadata and the file ID. Only the Sanitize button removes them.
METADATA_KEYS = ("Metadata", "PieceInfo", "LastModified")   # XMP streams, app private data, change dates
mupdf = pymupdf.mupdf

def _missing(obj):
    return obj is None or not obj.m_internal or mupdf.pdf_is_null(obj)

def drop_key(doc, xref, key):
    """Delete a key from a dictionary (xref -1 = the trailer). Falls back to setting it to null, which the PDF
    standard treats the same as a missing key (also where deleting doesn't hold, such as the trailer of a file whose
    cross-reference table is a stream)."""
    try:
        pdf = pymupdf._as_pdf_document(doc)
        obj = mupdf.pdf_trailer(pdf) if xref == -1 else mupdf.pdf_load_object(pdf, xref)
        mupdf.pdf_dict_dels(obj, key)
    except Exception: pass
    if doc.xref_get_key(xref, key)[0] != "null": doc.xref_set_key(xref, key, "null")

def _dict_xrefs(doc):
    for xref in range(1, doc.xref_length()):
        try:
            if doc.xref_is_stream(xref) or doc.xref_object(xref, compressed=True).startswith("<<"):
                yield xref
        except Exception:                                  # free or broken object
            continue

def metadata_found(doc):
    """Short description of the metadata in a document, for the Sanitize dialog ([] if there is none)."""
    found = []
    try:
        t = doc.xref_get_key(-1, "Info")
        if t[0] == "xref":
            keys = [k for k in doc.xref_get_keys(int(t[1].split()[0]))]
            if keys: found.append("Document info: " + ", ".join(keys))
        elif t[0] == "dict": found.append("Document info")
    except Exception: pass
    if doc.xref_get_key(doc.pdf_catalog(), "Metadata")[0] != "null": found.append("XMP metadata")
    n = sum(1 for x in _dict_xrefs(doc) if x != doc.pdf_catalog()
            for k in METADATA_KEYS if doc.xref_get_key(x, k)[0] != "null")
    if n: found.append(f"{n} XMP / application data / change date entr{'y' if n == 1 else 'ies'} on pages, images or fonts")
    return found

def sanitize(doc):
    """Remove all document information: the Info dictionary (Title, Author, Subject, Keywords, Creator,
    Producer, CreationDate, ModDate, any custom entries), the document's XMP metadata, and the XMP,
    PieceInfo (application private data) and LastModified entries on pages, images, fonts and other objects.
    The file ID is replaced by a random one, so the result can't be matched with the original file (except in
    a PDF that keeps its own encryption, which needs its ID). Removed objects are left unreferenced, so the
    garbage collection on save drops them from the file."""
    drop_key(doc, -1, "Info")                              # trailer /Info: the document information dictionary
    cat = doc.pdf_catalog()
    for xref in _dict_xrefs(doc):
        for key in METADATA_KEYS + (("Info",) if xref == cat else ()):   # PyMuPDF puts a Producer in the
            try:                                                         # catalog of documents it creates
                if doc.xref_get_key(xref, key)[0] != "null": drop_key(doc, xref, key)
            except Exception: continue
    if not doc.metadata.get("encryption"):
        doc.xref_set_key(-1, "ID", "[<%s><%s>]" % (os.urandom(16).hex(), os.urandom(16).hex()))

def copy_metadata(src, dst):
    """Give a new document (made by Flatten) the original's metadata unchanged: Info dictionary, XMP,
    file ID, and each page's application data and change date. Removes PyMuPDF's own Producer entry."""
    drop_key(dst, dst.pdf_catalog(), "Info")
    try:
        sp, dp = pymupdf._as_pdf_document(src), pymupdf._as_pdf_document(dst)
        gm = mupdf.pdf_new_graft_map(dp)
        def copy(sobj, dobj, key):
            v = mupdf.pdf_dict_gets(sobj, key)
            if _missing(v): mupdf.pdf_dict_dels(dobj, key)
            else: mupdf.pdf_dict_puts(dobj, key, mupdf.pdf_graft_mapped_object(gm, v))
        st, dt = mupdf.pdf_trailer(sp), mupdf.pdf_trailer(dp)
        for key in ("Info", "ID"): copy(st, dt, key)
        copy(mupdf.pdf_load_object(sp, src.pdf_catalog()), mupdf.pdf_load_object(dp, dst.pdf_catalog()), "Metadata")
        for i in range(min(len(src), len(dst))):
            for key in ("PieceInfo", "LastModified"):
                copy(mupdf.pdf_load_object(sp, src[i].xref), mupdf.pdf_load_object(dp, dst[i].xref), key)
    except Exception:                                      # fallback: Info fields and XMP only
        dst.set_metadata({k: v for k, v in src.metadata.items() if k not in ("format", "encryption")})
        drop_key(dst, dst.pdf_catalog(), "Info")
        xmp = src.get_xml_metadata()
        if xmp: dst.set_xml_metadata(xmp)

def strip_writer_comment(path):
    """MuPDF writes a "% Written by MuPDF <version>" comment near the top of the file. Blank it with
    the same number of spaces, so every byte offset in the file (the xref table) stays valid."""
    with open(path, "r+b") as f:
        head = f.read(1024)
        m = re.search(rb"%[ \t]*Written by [^\r\n]*", head)
        if m:
            f.seek(m.start()); f.write(b"%" + b" " * (m.end() - m.start() - 1))

PERMS = (("Print", "print", pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ),    # (Protect's ticks: what others
         ("Copy text", "copy text", pymupdf.PDF_PERM_COPY),                         #  may do, the words for its
         ("Edit", "edit", pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ASSEMBLE),     #  password, the PDF's bits)
         ("Fill in forms", "fill in", pymupdf.PDF_PERM_FORM | pymupdf.PDF_PERM_ANNOTATE))

def limits_of(doc):
    """What an opened protected PDF doesn't allow: (a new secret password for them, its permissions), or None. Kept so
    Flatten, Shrink or Undo (fresh copies, without the PDF's own protection) don't drop them when saved."""
    if not doc.metadata.get("encryption") or all(doc.permissions & bits == bits for _, _, bits in PERMS): return None
    import secrets
    return secrets.token_urlsafe(18), doc.permissions

def save_pdf(doc, path, password=None, compact=False, limits=None):
    """Save, keeping password protection: the PDF's own protection (same passwords and permissions) if this
    document still has it, otherwise (after Protect, Undo or Flatten, which make a fresh copy) the open password and
    limits (their password, permissions) again, with 256-bit AES. Metadata and the file ID are written exactly as
    they are in the document (unchanged from the original unless Sanitize was used), and PdfEdit leaves no trace."""
    kw = dict(garbage=3, deflate=True, no_new_id=True)
    if compact: kw.update(garbage=4, use_objstms=1)        # shrunk / already compact files stay compact
    owner, perms = limits or (password, -1)
    if doc.metadata.get("encryption"):
        kw["encryption"] = pymupdf.PDF_ENCRYPT_KEEP
    elif password or limits:
        kw.update(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password or "", owner_pw=owner, permissions=perms)
    file_id = doc.xref_get_key(-1, "ID")                   # before saving: new encryption changes it in memory too
    doc.save(path, **kw)
    if kw.get("encryption") == pymupdf.PDF_ENCRYPT_AES_256 and file_id[0] == "array":
        # New encryption always gets a new file ID; put the document's own ID back (256-bit AES doesn't use it)
        tmp = path + ".id"
        with pymupdf.open(path) as out:
            out.authenticate(owner)
            if out.xref_get_key(-1, "ID")[1] != file_id[1]:
                out.xref_set_key(-1, "ID", file_id[1])
                out.save(tmp, garbage=4 if compact else 3, deflate=True, no_new_id=True,
                         encryption=pymupdf.PDF_ENCRYPT_KEEP, **({"use_objstms": 1} if compact else {}))
        if os.path.exists(tmp): os.replace(tmp, path)
    strip_writer_comment(path)

# ---------- File > Document Properties ----------
PAPER = {(595, 842): "A4", (842, 1191): "A3", (420, 595): "A5", (612, 792): "Letter", (612, 1008): "Legal",
         (792, 1224): "Tabloid", (499, 709): "B5", (522, 756): "Executive"}
INFO_LABELS = {"Title": "Title", "Author": "Author", "Subject": "Subject", "Keywords": "Keywords",
               "Creator": "Application (Creator)", "Producer": "PDF producer", "CreationDate": "Created",
               "ModDate": "Modified", "Trapped": "Trapped"}
PERMISSIONS = [("PDF_PERM_PRINT", "Print"), ("PDF_PERM_PRINT_HQ", "Print in high quality"),
               ("PDF_PERM_COPY", "Copy text and images"), ("PDF_PERM_MODIFY", "Change the document"),
               ("PDF_PERM_ANNOTATE", "Add comments"), ("PDF_PERM_FORM", "Fill in form fields"),
               ("PDF_PERM_ACCESSIBILITY", "Extract for accessibility"), ("PDF_PERM_ASSEMBLE", "Insert, rotate, delete pages")]

def nice_size(n, exact=False):
    """A file size as shown everywhere: 491.2 KB up to 1 MB, then 1.1 MB; exact (Document Properties): with the bytes,
    2.2 KB  (2,300 bytes)."""
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            if unit == "bytes": return f"{round(n):,} bytes"
            return f"{n:,.1f} {unit}" + (f"  ({int(n * 1024 ** ('bytes KB MB GB'.split().index(unit))):,} bytes)" if exact else "")
        n /= 1024

def pdf_date(s):
    """D:20230301100000+01'00' -> 2023-03-01 10:00:00 +01:00 (the raw text if it doesn't parse)."""
    m = re.match(r"(?:D:)?(\d{4})(\d\d)?(\d\d)?(\d\d)?(\d\d)?(\d\d)?([Zz+\-])?(\d\d)?'?(\d\d)?", s or "")
    if not m: return s
    y, mo, d, h, mi, se, z, zh, zm = m.groups()
    out = f"{y}-{mo or '01'}-{d or '01'} {h or '00'}:{mi or '00'}:{se or '00'}"
    if z in ("Z", "z"): out += " UTC"
    elif z: out += f" {z}{zh or '00'}:{zm or '00'}"
    return out

def paper_name(w, h):
    a, b = sorted((round(w), round(h)))
    for (pw, ph), name in PAPER.items():
        if abs(a - pw) <= 2 and abs(b - ph) <= 2: return name
    return ""

PAPER_MAX = 3370             # points: the long side of A0 (1189 mm); no document paper is larger
SCAN_PAPER_MAX = 1215        # points: just over A3's long side (420 mm); no office scanner takes more: a larger scan is
                             # a photo of a page kept at the photo's own size (1080 x 1440 points)
OFFICE_PAPERS = ("A4", "Letter", "Legal")   # what an odd-sized page of exactly their shape is taken to be, in this order

def real_paper(w, h, scan=False):
    """The real paper a page (w, h in points) stands for: (its name, page points per real point). A standard size
    is that paper; a page of exactly an office paper's shape but another size (a phone scan of an A4 sheet saved
    as 256 \u00d7 362 mm) is that paper, enlarged or reduced; a page larger than any paper (PAPER_MAX: a scan saved
    at 72 dpi, 1.9 m tall), or a scan larger than any scanner takes (SCAN_PAPER_MAX), is the office paper within 2 %
    of its shape, else A4, enlarged; any other page is itself ("", 1)."""
    name = paper_name(w, h)
    if name: return name, 1.0
    a, b = sorted((w, h))
    office = [(size, name) for size, name in PAPER.items() if name in OFFICE_PAPERS]
    for (pw, ph), name in office:
        if abs(a / b - pw / ph) < 0.003 * pw / ph: return name, a / pw
    if b > (SCAN_PAPER_MAX if scan else PAPER_MAX):
        near = [o for o in office if abs(a / b - o[0][0] / o[0][1]) < 0.02 * o[0][0] / o[0][1]]
        (pw, ph), name = min(near, key=lambda p: abs(a / b - p[0][0] / p[0][1])) if near else office[0]   # (A4)
        return name, a / pw
    return "", 1.0

def paper_scale(page):
    """Page points per real point for a page larger than any paper, or a scan larger than a scanner takes
    (real_paper), else 1: its pictures' real dpi is their dpi on the page times this."""
    w, h = page.rect.width, page.rect.height
    big = max(w, h) > PAPER_MAX or max(w, h) > SCAN_PAPER_MAX and image_dpi(page)[1]
    return real_paper(w, h, True)[1] if big else 1.0

SIZE_UNITS = {"mm": (25.4, 0), "cm": (2.54, 1), "in": (1, 2)}   # unit: (per inch, decimals), in the order clicks go

def page_size(w, h, unit):
    """A page's size (w, h in points) as the top bar writes it in unit: 256 \u00d7 362 mm, 25.6 \u00d7 36.2 cm, 10.08 \u00d7 14.25 in."""
    k, d = SIZE_UNITS[unit]
    return f"{w / 72 * k:.{d}f} \u00d7 {h / 72 * k:.{d}f} {unit}"

def page_info(page):
    """What the top bar shows about a page: its paper's name ("A4", "Letter landscape", "A4, enlarged 9.2 \u00d7" for a
    page larger than any paper, or "" for another size), width and height in points, the dpi of its pictures (0: none;
    on the real paper) and a scan's pixels ("" if not a scan)."""
    w, h = page.rect.width, page.rect.height
    name, f = paper_name(w, h), paper_scale(page)
    dpi, scan = image_dpi(page); dpi = round(dpi * f)
    if f > 1: name = real_paper(w, h, True)[0]
    pixels = ""
    if scan:
        im = max(page.get_image_info(), key=lambda m: abs(pymupdf.Rect(m["bbox"]) & unturned(page)))
        pixels = f"Scan: {im['width']} \u00d7 {im['height']} pixels"
    return (name + (" landscape" if w > h else "") + (f", enlarged {f:.1f} \u00d7" if f > 1 else "")) if name else "", w, h, dpi, pixels

def xmp_fields(xmp):
    """The useful fields of an XMP packet, as (label, value)."""
    out = []
    for tag, label in [("dc:title", "Title"), ("dc:creator", "Author"), ("dc:description", "Subject"),
                       ("pdf:Keywords", "Keywords"), ("xmp:CreatorTool", "Application (Creator)"),
                       ("pdf:Producer", "PDF producer"), ("xmp:CreateDate", "Created"), ("xmp:ModifyDate", "Modified"),
                       ("xmp:MetadataDate", "Metadata changed"), ("dc:format", "Format"),
                       ("pdfaid:part", "PDF/A part"), ("pdfaid:conformance", "PDF/A conformance"),
                       ("pdfuaid:part", "PDF/UA part"), ("xmpMM:DocumentID", "Document ID"),
                       ("xmpMM:InstanceID", "Instance ID"), ("xmpMM:OriginalDocumentID", "Original document ID")]:
        m = (re.search(r"<%s\b[^>]*>(.*?)</%s>" % (tag, tag), xmp, re.S)
             or re.search(r"\b%s\s*=\s*[\"']([^\"']*)[\"']" % tag, xmp))
        if m:
            v = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip()
            if v: out.append((label, v))
    return out

def pdf_info(doc, path, password=None, unsaved=False, new=False):
    """Everything PdfEdit can tell about the open PDF, as [(section, [(label, value), ...]), ...]."""
    S = []
    def sec(name): rows = []; S.append((name, rows)); return rows
    def safe(f, default=None):
        try: return f()
        except Exception: return default
    meta, cat = doc.metadata or {}, doc.pdf_catalog()

    rows = sec("File")
    rows += [("Name", os.path.basename(path)), ("Folder", os.path.dirname(os.path.abspath(path)))]
    st = safe(lambda: os.stat(path))
    if st:
        rows += [("Size on disk", nice_size(st.st_size, exact=True)),
                 ("File created", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_ctime))),
                 ("File modified", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))),
                 ("Read-only", "Yes" if not os.access(path, os.W_OK) else "No")]
    if new: rows.append(("Saved", "Not yet: this PDF only exists in PdfEdit until you save it"))
    else: rows.append(("Unsaved changes", "Yes (Save to write them)" if unsaved else "No"))

    rows = sec("Document")
    rows.append(("PDF version", meta.get("format", "")))
    rows.append(("Pages", str(len(doc))))
    rows.append(("Fast web view (linearized)", "Yes" if safe(lambda: doc.is_fast_webaccess) else "No"))
    rows.append(("Tagged (accessible structure)", "Yes" if "true" in safe(lambda: doc.xref_get_key(cat, "MarkInfo/Marked")[1], "") else "No"))
    lang = safe(lambda: doc.xref_get_key(cat, "Lang"), ("null", ""))
    if lang[0] != "null": rows.append(("Language", lang[1]))
    rows.append(("Page layout", safe(lambda: doc.pagelayout, "") or "(default)"))
    rows.append(("Page mode", safe(lambda: doc.pagemode, "") or "(default)"))
    vc = safe(lambda: doc.version_count, 0)
    if vc: rows.append(("Saved versions", str(vc)))
    fid = safe(lambda: doc.xref_get_key(-1, "ID"), ("null", ""))
    rows.append(("File ID", fid[1].strip("[]").replace("><", ">  <") if fid[0] != "null" else "(none)"))
    if safe(lambda: doc.is_repaired): rows.append(("Damaged", "Yes: the file had errors and was repaired when opened"))

    rows = sec("Document information")
    t = safe(lambda: doc.xref_get_key(-1, "Info"), ("null", ""))
    keys = []
    if t[0] == "xref":
        ix = int(t[1].split()[0])
        keys = [(k, doc.xref_get_key(ix, k)) for k in safe(lambda: doc.xref_get_keys(ix), [])]
    for k, (typ, v) in keys:
        label = INFO_LABELS.get(k, k + " (custom)")
        if k in ("CreationDate", "ModDate"): v = f"{pdf_date(v)}    ({v})"
        rows.append((label, v if v != "" else "(empty)"))
    if not keys: rows.append(("", "(none)"))

    rows = sec("XMP metadata")
    xmp = safe(lambda: doc.get_xml_metadata(), "") or ""
    if xmp:
        rows.append(("Size", nice_size(len(xmp.encode()), exact=True)))
        rows += xmp_fields(xmp)
    else:
        rows.append(("", "(none)"))

    rows = sec("Security")
    enc = meta.get("encryption")
    if enc or password:
        rows.append(("Encryption", enc or "Will be added on Save: 256-bit AES with the same password"))
        rows.append(("Open password", f"Yes:  \u201c{password}\u201d" if password else "No (opens without a password)"))
        for k, label in [("Filter", "Security handler"), ("V", "Algorithm version (V)"), ("R", "Revision (R)"),
                         ("Length", "Key length (bits)"), ("CF/StdCF/CFM", "Cipher"),
                         ("EncryptMetadata", "Metadata encrypted")]:
            v = safe(lambda: doc.xref_get_key(-1, "Encrypt/" + k), ("null", ""))   # Encrypt: direct or indirect
            if v[0] != "null": rows.append((label, v[1].lstrip("/")))
        perm = safe(lambda: doc.permissions, -1)
        for const, label in PERMISSIONS:
            bit = getattr(pymupdf, const, None)
            if bit is not None and perm != -1:
                rows.append(("  " + label, "Allowed" if perm & bit else "Not allowed"))
    else:
        rows.append(("Encryption", "None"))
        rows.append(("Open password", "No"))
        rows.append(("Restrictions", "None (printing, copying and editing allowed)"))
    sigs = []
    for p in doc:
        for w in safe(lambda: list(p.widgets()), []) or []:
            if w.field_type == getattr(pymupdf, "PDF_WIDGET_TYPE_SIGNATURE", 6):
                sigs.append(w.field_name)
    rows.append(("Digital signature fields", f"{len(sigs)}: " + ", ".join(sigs) if sigs else "None"))
    if sigs:
        flags = safe(lambda: doc.get_sigflags(), -1)
        rows.append(("Signed", "Yes" if flags in (1, 3) else "No" if flags == 0 else "Unknown"))

    rows = sec("Pages")
    groups = []                                          # runs of pages with the same size and rotation
    for i, p in enumerate(doc):
        r = p.rect; key = (round(r.width, 1), round(r.height, 1), p.rotation)
        if groups and groups[-1][2] == key: groups[-1][1] = i
        else: groups.append([i, i, key])
    for a, b, (w, h, rot) in groups:
        name = paper_name(w, h)
        desc = (f"{w:g} \u00d7 {h:g} pt  ({w / 72 * 25.4:.0f} \u00d7 {h / 72 * 25.4:.0f} mm"
                f"{', ' + name if name else ''}, {'portrait' if h >= w else 'landscape'})"
                + (f", rotated {rot}\u00b0" if rot else ""))
        rows.append((f"Page {a + 1}" if a == b else f"Pages {a + 1}-{b + 1}", desc))
    if safe(lambda: doc.get_page_labels()): rows.append(("Page labels", "Yes (custom page numbering)"))

    rows = sec("Content")
    fonts, images, annots, links, fields = {}, set(), {}, 0, {}
    for p in doc:
        for f in safe(lambda: p.get_fonts(full=True), []):
            fonts.setdefault(f[0], f)
        for im in safe(lambda: p.get_images(full=True), []):
            images.add(im[0])
        for a in safe(lambda: list(p.annots() or []), []):
            if a.type[1] not in ("Widget", "Link"): annots[a.type[1]] = annots.get(a.type[1], 0) + 1
        links += len(safe(lambda: p.get_links(), []))
        for w in safe(lambda: list(p.widgets() or []), []):
            fields[w.field_type_string] = fields.get(w.field_type_string, 0) + 1
    rows.append(("Images", str(len(images))))
    rows.append(("Links", str(links)))
    rows.append(("Comments / annotations", ", ".join(f"{n} {k}" for k, n in sorted(annots.items())) or "None"))
    rows.append(("Form fields", ", ".join(f"{n} {k}" for k, n in sorted(fields.items())) or "None"))
    toc = safe(lambda: doc.get_toc(), [])
    rows.append(("Bookmarks", str(len(toc)) if toc else "None"))
    ocgs = safe(lambda: doc.get_ocgs(), {}) or {}
    rows.append(("Layers", ", ".join(v.get("name", "?") for v in ocgs.values()) if ocgs else "None"))
    names = safe(lambda: doc.embfile_names(), []) or []
    if names:
        for n in names:
            fi = safe(lambda: doc.embfile_info(n), {}) or {}
            rows.append(("Attached file", f"{fi.get('filename') or n},  {nice_size(fi.get('size') or fi.get('length') or 0, exact=True)}"))
    else:
        rows.append(("Attached files", "None"))
    js = 0
    for x in range(1, safe(lambda: doc.xref_length(), 1)):
        if safe(lambda: doc.xref_get_key(x, "S"), ("", ""))[1] == "/JavaScript": js += 1
    if safe(lambda: doc.xref_get_key(cat, "Names/JavaScript")[0], "null") != "null": js = js or 1
    if safe(lambda: doc.xref_get_key(cat, "OpenAction/S")[1], "") == "/JavaScript": js += 1   # direct action dict
    rows.append(("JavaScript", f"Yes ({js} script{'s' if js != 1 else ''})" if js else "None"))
    oa = safe(lambda: doc.xref_get_key(cat, "OpenAction"), ("null", ""))
    if oa[0] != "null": rows.append(("Action when opened", oa[1][:120]))
    if safe(lambda: doc.xref_get_key(cat, "AcroForm/XFA")[0], "null") != "null":
        rows.append(("XFA form", "Yes (Adobe XML form; other apps may show it differently)"))

    rows = sec(f"Fonts ({len(fonts)})")
    for xref, ext, typ, base, name, enc_, *_ in sorted(fonts.values(), key=lambda f: f[3]):
        subset = "+" in base[:7]
        clean = base.split("+", 1)[1] if subset else base
        how = "not embedded" if ext in ("n/a", "") else "embedded subset" if subset else "embedded"
        rows.append((clean or name, f"{typ}, {how}" + (f", {enc_}" if enc_ else "")))
    if not fonts: rows.append(("", "(none)"))

    if xmp: S.append(("XMP metadata (raw)", [("", xmp.strip())]))
    return S

# ---------- File > Set As Default (Windows) ----------
PROG_ID = "PdfEdit.pdf"
ICON_FILE = os.path.join(APP_DIR, "PdfEdit.ico")         # maroon PDF icon: PDF files, the window, the taskbar

def icon_value(exe):
    """What Windows shows for PDF files: PdfEdit.ico next to the program, else the program's own icon."""
    return ICON_FILE if os.path.exists(ICON_FILE) else f"{exe},0"

def launcher_command(flag=""):
    """The command Windows runs to open a PDF with PdfEdit (or, with --convert / --combine, for the
    right-click menu)."""
    flag = flag + " " if flag else ""
    exe = os.path.join(APP_DIR, "PdfEdit.exe")
    if os.path.exists(exe): return exe, f'"{exe}" {flag}"%1"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw): pyw = sys.executable
    return pyw, f'"{pyw}" -I "{os.path.join(APP_DIR, "pdfedit.py")}" {flag}"%1"'

def register_pdf_app():
    """Register PdfEdit for .pdf files for the current user (no admin rights needed), as Windows asks apps to.
    Windows doesn't let any app make itself the default: the user confirms that in Settings."""
    import winreg
    exe, cmd = launcher_command()
    icon = icon_value(exe)
    def put(key, values):
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_WRITE) as k:
            for name, (typ, val) in values.items(): winreg.SetValueEx(k, name, 0, typ, val)
    SZ, NONE = winreg.REG_SZ, winreg.REG_NONE
    put(rf"Software\Classes\{PROG_ID}", {"": (SZ, "PDF Document"), "FriendlyTypeName": (SZ, "PDF Document")})
    put(rf"Software\Classes\{PROG_ID}\DefaultIcon", {"": (SZ, icon)})
    put(rf"Software\Classes\{PROG_ID}\shell\open\command", {"": (SZ, cmd)})
    put(r"Software\Classes\.pdf\OpenWithProgids", {PROG_ID: (NONE, b"")})
    put(r"Software\Classes\Applications\PdfEdit.exe", {"FriendlyAppName": (SZ, "PdfEdit")})
    put(r"Software\Classes\Applications\PdfEdit.exe\SupportedTypes", {".pdf": (SZ, "")})
    put(r"Software\Classes\Applications\PdfEdit.exe\shell\open\command", {"": (SZ, cmd)})
    put(r"Software\PdfEdit\Capabilities", {"ApplicationName": (SZ, "PdfEdit"),
                                           "ApplicationDescription": (SZ, "Small portable PDF editor"),
                                           "ApplicationIcon": (SZ, icon)})
    put(r"Software\PdfEdit\Capabilities\FileAssociations", {".pdf": (SZ, PROG_ID)})
    put(r"Software\RegisteredApplications", {"PdfEdit": (SZ, r"Software\PdfEdit\Capabilities")})
    try:                                                   # tell Explorer that file associations changed
        import ctypes; ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except Exception: pass

def is_default_pdf_app():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice") as k:
            return winreg.QueryValueEx(k, "ProgId")[0] == PROG_ID
    except Exception:
        return False

def refresh_registration():
    """If PdfEdit was registered and has since been moved to another folder (or got its icon file),
    point Windows at the new place and icon."""
    if sys.platform != "win32": return
    try:
        import winreg
        exe, cmd = launcher_command()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}\shell\open\command") as k:
            current_cmd = winreg.QueryValueEx(k, "")[0]
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}\DefaultIcon") as k:
            current_icon = winreg.QueryValueEx(k, "")[0]
        if current_cmd != cmd or current_icon != icon_value(exe): register_pdf_app()
    except OSError:
        pass                                               # never registered: leave the registry alone
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _verb_keys()[-1][0] + r"\command") as k:
            if winreg.QueryValueEx(k, "")[0] != launcher_command("--combine")[1]: set_context_menu(True)
    except OSError:
        pass

# ---------- Erase ----------
def surrounding_color(page, r):
    """The most common colour just outside rectangle r (as the page shows it), so an erased area blends in:
    white on white paper, the page colour on a coloured page."""
    ring = (r + (-6, -6, 6, 6)) & page.rect
    if ring.is_empty or ring == r: return (1, 1, 1)
    pix = page.get_pixmap(clip=ring, alpha=False, colorspace=pymupdf.csRGB)        # 72 dpi is plenty
    sx, sy = pix.width / ring.width, pix.height / ring.height
    ix0, iy0 = int((r.x0 - ring.x0) * sx), int((r.y0 - ring.y0) * sy)
    ix1, iy1 = int((r.x1 - ring.x0) * sx + 0.999), int((r.y1 - ring.y0) * sy + 0.999)
    data, n, stride, count = pix.samples, pix.n, pix.stride, {}
    for y in range(pix.height):
        inside_rows = iy0 <= y < iy1
        xs = list(range(0, ix0)) + list(range(ix1, pix.width)) if inside_rows else range(pix.width)
        for x in xs:
            o = y * stride + x * n
            rgb = (data[o], data[o + 1], data[o + 2])
            count[rgb] = count.get(rgb, 0) + 1
    if not count: return (1, 1, 1)
    groups = {}                                            # group nearly equal shades (scans, gradients) ...
    for rgb, k in count.items():
        g = (rgb[0] >> 3, rgb[1] >> 3, rgb[2] >> 3); groups[g] = groups.get(g, 0) + k
    best = max(groups, key=groups.get)                     # ... then take the exact colour seen most in the group
    rgb = max((c for c in count if (c[0] >> 3, c[1] >> 3, c[2] >> 3) == best), key=count.get)
    return tuple(v / 255 for v in rgb)

COPY_DPI = 300                  # Copy Area: resolution of the copy (capped at COPY_MAX pixels on its long side)
COPY_MAX = 4000

def copy_area(doc, pno, rect):
    """Copy Area: everything inside rect (page coordinates as shown) as one flat picture, upright as seen.
    Returns dict(data=PNG or JPEG bytes, w, h = its size on the page in points, pixel size)."""
    page = doc[pno]
    rect = pymupdf.Rect(rect) & page.rect
    if rect.is_empty: raise ValueError("the area is outside the page")
    dpi = min(COPY_DPI, COPY_MAX * 72 / max(rect.width, rect.height))
    pix = page.get_pixmap(clip=rect, dpi=dpi, alpha=False)
    png = pix.tobytes("png")
    jpg = pix.tobytes("jpeg", jpg_quality=92)
    data = jpg if len(png) > 2.5 * len(jpg) else png       # photos as JPEG, text and drawings stay sharp as PNG
    return dict(data=data, w=rect.width, h=rect.height, px=(pix.width, pix.height), pix=pix)

def copy_text_run(doc, pno, span):
    """Copy one text run as real text: its font, size, stretch, spacing, colour and letters, the letters'
    places measured from the top-left of its box as shown on the screen. None if it can't be (a Type 3 font)."""
    page = doc[pno]
    font = pick_font(doc, page, span, span["text"])[0]
    if isinstance(font, Type3Font) or not hasattr(font, "text_length"): return None
    size, hs, tc, rgb = text_style(span, font)
    m = page.rotation_matrix
    box = (pymupdf.Rect(span["bbox"]) * m).normalize()
    letters = []
    for c in span["chars"]:
        q = pymupdf.Point(c["origin"]) * m
        letters.append((q.x - box.x0, q.y - box.y0, c["c"]))
    o = pymupdf.Point(span["origin"]); d = span.get("dir", (1, 0))
    way = pymupdf.Point(o.x + d[0], o.y + d[1]) * m - o * m        # the way it runs, as shown
    return dict(font=font, size=size, hs=hs, rgb=rgb, letters=letters, way=(way.x, way.y), text=span["text"])

def paste_text_run(doc, pno, t, at):
    """Write a copied text run on page pno with the top-left of its box at at (page coordinates as shown)."""
    page = doc[pno]
    m = page.derotation_matrix
    pos = []
    for x, y, c in t["letters"]:
        q = pymupdf.Point(at[0] + x, at[1] + y) * m
        pos.append((q.x, q.y, c))
    w = pymupdf.Point(t["way"]) * m - pymupdf.Point(0, 0) * m   # the way it runs, as stored in this page
    put_chars(doc, page, t["font"], pos, t["size"], t["hs"], t["rgb"], (w.x, w.y))

def paste_area(doc, pno, copied, at):
    """Put a Copy Area copy on page pno, its top-left corner at at (page coordinates as shown), upright on
    the screen also on rotated pages. It becomes an ordinary picture (move it, or delete it with the bin)."""
    page = doc[pno]
    shown = pymupdf.Rect(at[0], at[1], at[0] + copied["w"], at[1] + copied["h"])
    stored = (shown * page.derotation_matrix).normalize()
    page.insert_image(stored, stream=copied["data"], rotate=page.rotation)
    return shown

# ---------- Add Image ----------
ADD_IMAGE_DPI = 300          # an added picture is kept at most this sharp where it is placed (sharp in print, and when
                             # made half as big again), then packed by smart_level at ADD_LEVELS
PICTURE_FILES = ("*.png", "*.jpg", "*.jpeg", "*.gif", "*.bmp", "*.tif", "*.tiff", "*.webp")

def read_picture(data=None, im=None):
    """A picture file's bytes (or a Pillow image, from the clipboard) -> dict(im = upright Pillow image, RGB or
    L, RGBA when it has transparency; src = the file's bytes when they can be stored unchanged (JPEG or PNG,
    not turned by its camera); lossy = a photo format (JPEG, WebP); dpi = the sharpness it says it has; scanned =
    that dpi is a scanner's (150 or more, not a screen's 192), so it gives the real size)."""
    from PIL import Image, ImageOps
    import io
    if data is not None: im = Image.open(io.BytesIO(data))
    fmt = im.format
    turned = im.getexif().get(0x0112, 1) not in (1, None)
    dpi = float(im.info.get("dpi", (0, 0))[0] or 0)
    im = ImageOps.exif_transpose(im)
    clear = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
    im = im.convert("RGBA" if clear else "L" if im.mode in ("1", "L", "I;16", "I") else "RGB")
    return dict(im=im, src=data if fmt in ("JPEG", "PNG") and not turned else None, lossy=fmt in ("JPEG", "WEBP"),
                dpi=dpi if 50 <= dpi <= 2400 else 96, scanned=150 <= dpi <= 2400 and round(dpi) != 192)

def picture_stream(pic, width_pt):
    """What to store for a picture placed width_pt wide, silently as small as it can be while it looks the same:
    at most ADD_IMAGE_DPI sharp there (its own file if it is no sharper, else JPEG 92 for photos, PNG for everything
    else, or its own file if that is smaller), then a JPEG of it if one at ADD_LEVELS looks the same at that
    sharpness and is smaller (smart_level).
    A see-through picture stays PNG."""
    from PIL import Image
    import io
    im, dpi, data = pic["im"], pic["im"].width / (width_pt / 72), pic["src"]
    if dpi > ADD_IMAGE_DPI * 1.05 or not data:
        if dpi > ADD_IMAGE_DPI * 1.05:
            f, dpi = ADD_IMAGE_DPI / dpi, ADD_IMAGE_DPI
            im = im.resize((max(1, round(im.width * f)), max(1, round(im.height * f))), Image.LANCZOS)
        b = io.BytesIO()
        if pic["lossy"] and im.mode != "RGBA": im.save(b, "JPEG", quality=92, optimize=True)
        else: im.save(b, "PNG")
        if not data or b.tell() < len(data): data = b.getvalue()   # (never more than its own file)
    packed = None if im.mode == "RGBA" else smart_level(im, dpi, len(data), ADD_LEVELS, look=ADD_IMAGE_DPI)
    return packed[0][0] if packed else data

COPY_SIZE = "PdfEdit copy size"   # clipboard format beside a copy's picture: its size on the page ("w h", points)

def win_clipboard(put=None, get=None):
    """Windows clipboard, all at once: put = [(format number or name, bytes)] replaces what is on it; get = a
    format name: its bytes, or None."""
    import ctypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    k.GlobalAlloc.restype = k.GlobalLock.restype = u.GetClipboardData.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = k.GlobalSize.argtypes = [ctypes.c_void_p]
    u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    if not u.OpenClipboard(None): return None
    try:
        if get:
            h = u.GetClipboardData(u.RegisterClipboardFormatW(get)); p = h and k.GlobalLock(h)
            if not p: return None
            data = ctypes.string_at(p, k.GlobalSize(h)); k.GlobalUnlock(h); return data
        u.EmptyClipboard()
        for fmt, data in put:
            h = k.GlobalAlloc(0x0002, len(data)); p = k.GlobalLock(h)          # (moveable memory, then the system's)
            ctypes.memmove(p, data, len(data)); k.GlobalUnlock(h)
            u.SetClipboardData(u.RegisterClipboardFormatW(fmt) if isinstance(fmt, str) else fmt, h)
    finally:
        u.CloseClipboard()

MAC_COPY_SIZE = "com.pdfedit.copy-size"                  # (the same on a Mac's clipboard)

def mac_pasteboard(put=None, get=None):
    """The Mac clipboard (the general pasteboard), like win_clipboard: put = [(type, bytes)] replaces what is on
    it; get = a type: its bytes, or None. With neither: its change count (it goes up with every copy)."""
    import ctypes
    objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.dylib")
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
    def send(obj, sel, *args, restype=ctypes.c_void_p, argtypes=()):
        f = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(("objc_msgSend", objc))
        return f(obj, objc.sel_registerName(sel.encode()), *args)
    cls = lambda name: objc.objc_getClass(name.encode())
    text = lambda t: send(cls("NSString"), "stringWithUTF8String:", t.encode(), argtypes=(ctypes.c_char_p,))
    pb = send(cls("NSPasteboard"), "generalPasteboard")
    if get:
        data = send(pb, "dataForType:", text(get), argtypes=(ctypes.c_void_p,))
        if not data: return None
        return ctypes.string_at(send(data, "bytes"), send(data, "length", restype=ctypes.c_ulong))
    if put:
        send(pb, "clearContents", restype=ctypes.c_long)
        for kind, b in put:
            data = send(cls("NSData"), "dataWithBytes:length:", b, len(b), argtypes=(ctypes.c_char_p, ctypes.c_ulong))
            send(pb, "setData:forType:", data, text(kind), restype=ctypes.c_bool, argtypes=(ctypes.c_void_p, ctypes.c_void_p))
        return None
    return send(pb, "changeCount", restype=ctypes.c_long)

def copy_to_clipboard(c):
    """A PdfEdit copy as a picture on the clipboard, so another PdfEdit window (or any program) can paste it: PNG
    at its full copy quality (see-through parts kept), on Windows also a plain picture (DIB) for older programs,
    and its size on the page for PdfEdit."""
    if not (sys.platform == "win32" or MAC): return
    from PIL import Image
    import io
    im = Image.open(io.BytesIO(c["data"])); png, bmp = io.BytesIO(), io.BytesIO()
    im.save(png, "PNG"); size = f"{c['w']} {c['h']}".encode()
    try:
        if MAC: return mac_pasteboard(put=[("public.png", png.getvalue()), (MAC_COPY_SIZE, size)])
        im.convert("RGB").save(bmp, "BMP")
        win_clipboard(put=[("PNG", png.getvalue()), (8, bmp.getvalue()[14:]), (COPY_SIZE, size)])
    except Exception: pass

def clipboard_picture():
    """A picture copied in another program, another PdfEdit window (with its size: "size") or a copied picture
    file, as read_picture's dict, or None."""
    try:
        from PIL import ImageGrab
        got = ImageGrab.grabclipboard()
    except Exception:
        return None
    try:
        if isinstance(got, list):                          # files copied in Explorer: the first picture
            for f in got:
                if os.path.splitext(f)[1].lower() in {p[1:] for p in PICTURE_FILES}:
                    with open(f, "rb") as fh: return read_picture(fh.read())
            return None
        if got is None: return None
        pic = read_picture(im=got)
        size = (win_clipboard(get=COPY_SIZE) if sys.platform == "win32" else
                mac_pasteboard(get=MAC_COPY_SIZE) if MAC else None)
        if size: pic["size"] = tuple(float(v) for v in size.split(b"\0")[0].split())
        return pic
    except Exception:
        return None

def clipboard_seq():
    """The clipboard's change counter (Windows and Mac; None elsewhere): tells whether something was copied since."""
    try:
        if MAC: return mac_pasteboard()
        import ctypes
        return ctypes.windll.user32.GetClipboardSequenceNumber()
    except Exception:
        return None

def corners(box):
    """A box's corners: top-left, top-right, bottom-right, bottom-left."""
    x0, y0, x1, y1 = box
    return (x0, y0), (x1, y0), (x1, y1), (x0, y1)

def point_in(pts, x, y):
    """Is (x, y) inside the convex outline pts?"""
    side = [(b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]) for a, b in zip(pts, pts[1:] + pts[:1])]
    return all(v >= 0 for v in side) or all(v <= 0 for v in side)

def near_outline(pts, x, y, g):
    """Is (x, y) within g of the outline pts (a turned frame's corners)?"""
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        if math.hypot(x - ax - t * dx, y - ay - t * dy) <= g: return True
    return False

def colorref(rgb):
    """0..1 RGB as a Windows colour value (0x00BBGGRR)."""
    r, g, b = (round(v * 255) for v in rgb)
    return r | g << 8 | b << 16

def turn_points(pts, centre, degrees):
    """Points turned by degrees (clockwise on screen) round centre."""
    (cx, cy), a = centre, math.radians(degrees)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * ca - (y - cy) * sa, cy + (x - cx) * sa + (y - cy) * ca) for x, y in pts]

def centre_of(pts):
    return sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts)

def erase_area(doc, pno, rect):
    """Delete everything inside rect (page coordinates as displayed) for good: text, the covered part of
    images, line art, and comments, form fields and links that sit inside it. The area is then filled with
    the surrounding page colour. Returns a short description of what was removed."""
    page = doc[pno]
    r = pymupdf.Rect(rect) & page.rect
    if r.is_empty: return "nothing"
    def inside(box):                                       # an object counts if its centre is inside
        b = pymupdf.Rect(box); return r.contains(pymupdf.Point((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2))
    removed = {"comment": 0, "form field": 0, "link": 0}
    for a in list(page.annots() or []):
        if a.type[0] != pymupdf.PDF_ANNOT_REDACT and inside(a.rect):
            page.delete_annot(a); removed["comment"] += 1
    for w in list(page.widgets() or []):
        if inside(w.rect): page.delete_widget(w); removed["form field"] += 1
    for l in page.get_links():
        if inside(l["from"]): page.delete_link(l); removed["link"] += 1
    rs = (r * page.derotation_matrix).normalize()          # the same area in stored coordinates (rotated pages)
    letters = sum(1 for b in page.get_text("rawdict", clip=rs)["blocks"] for l in b.get("lines", [])
                  for sp in l["spans"] for c in sp["chars"] if c["c"].strip() and rs.intersects(c["bbox"]))
    images = sum(1 for im in page.get_images(full=True) for ir in page.get_image_rects(im[0]) if rs.intersects(ir))
    fill = surrounding_color(page, r)
    page.add_redact_annot((r * page.derotation_matrix).normalize(), fill=fill, cross_out=False)   # (stored coordinates)
    apply_redactions(page, images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                     text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    parts = [f"{letters} letter{'s' if letters != 1 else ''}"] if letters else []
    parts += [f"{n} {k}{'s' if n != 1 else ''}" for k, n in removed.items() if n]
    if images: parts.append("part of an image" if images == 1 else f"part of {images} images")
    return ", ".join(parts) or "lines and shapes only"

# ---------- Erase Content: remove what sits on top, keep (or rebuild) the background ----------
def _pushpull(img, known):
    """Fill the unknown pixels of img (known: 'L', 255 = keep) smoothly from the known ones around them.
    Unknown pixels never leak into the result (weighted averages over an image pyramid)."""
    from PIL import Image
    cur = img.convert("RGB"); cur.putalpha(known)
    levels = [cur]
    while min(cur.size) > 2:
        cur = cur.convert("RGBa").resize(((cur.width + 1) // 2, (cur.height + 1) // 2), Image.BOX).convert("RGBA")
        cur.putalpha(cur.getchannel("A").point(lambda v: 255 if v else 0))
        levels.append(cur)
    out = levels[-1]
    for lv in reversed(levels[:-1]):
        up = out.resize(lv.size, Image.BILINEAR)
        out = Image.composite(lv, up, lv.getchannel("A")); out.putalpha(255)
    return out.convert("RGB")

def _maxdiff(a, b):
    """Per pixel, the biggest difference between a and b in any colour channel ('L')."""
    from PIL import ImageChops
    r, g, b_ = ImageChops.difference(a, b).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b_)

def _threshold(diff, where, k=4.0, floor=8):
    """A level that the background's own grain rarely reaches, learnt from diff over where. Only the median
    is used (grain levels are spread like a half bell curve, so k * 1.5 medians is about k times the grain),
    so neighbouring letters covering up to half of the surroundings don't raise the level."""
    if not where.getbbox(): return floor * 2
    hist = diff.histogram(mask=where)
    total, run, med = sum(hist), 0, 0
    for v, n in enumerate(hist):
        run += n
        if run >= 0.5 * total: med = v; break
    return max(floor, med * 1.5 * k + k)

def _lum_offset(a, b, blur=2):
    """|brightness of a - brightness of b|, averaged over a few pixels so the paper's grain cancels out
    and only shapes that are consistently lighter or darker (also white or pale text) remain ('L')."""
    from PIL import ImageChops, ImageFilter
    up = ImageChops.subtract(a.convert("L"), b.convert("L"))          # a lighter than b
    down = ImageChops.subtract(b.convert("L"), a.convert("L"))        # a darker than b
    return ImageChops.lighter(up.filter(ImageFilter.BoxBlur(blur)), down.filter(ImageFilter.BoxBlur(blur)))

def _grow(mask, r):
    """mask (0 / 255) widened by r pixels on every side, as MaxFilter(2r + 1) but fast at any size: a box blur
    across, then anything touched, then the same down (one way at a time, so a lone pixel is never rounded away)."""
    from PIL import ImageFilter
    if r <= 0: return mask
    for box in ((r, 0), (0, r)): mask = mask.filter(ImageFilter.BoxBlur(box)).point(lambda v: 255 if v else 0)
    return mask

def _ink_mask(crop, inner):
    """Mask ('L', 255 = remove) of the marks inside box inner of crop (RGB): anything that clearly differs
    from the background texture around it, darker or lighter (black, coloured or white text, stamps,
    signatures, lines), including its soft edges. None if nothing stands out."""
    from PIL import Image, ImageFilter, ImageChops, ImageStat
    w, h = crop.size
    bw, bh = inner[2] - inner[0], inner[3] - inner[1]
    inside = Image.new("L", (w, h), 0); inside.paste(255, inner)
    outside = ImageChops.invert(inside)
    # strong marks: strokes darker than the background around them (black or coloured text), or lighter (white
    # text on a coloured bar). The background is found by closing up every stroke thinner than a window, which
    # works however densely the letters are packed; wider areas (bars, boxes, bands) stay background.
    eff = max(9, min(61, int(min(bw, bh) / 3)))
    f = max(1, eff // 9)                                    # on a small copy: fast at any size
    k = max(3, (eff // f) | 1)
    small = crop.resize((max(1, w // f), max(1, h // f)), Image.BOX)
    def rank(im, f):                                       # a k x k min / max filter, as repeated 3 x 3 ones (quicker)
        for _ in range(k // 2): im = im.filter(f(3))
        return im
    found = []
    for dark in (True, False):
        grow_, shrink = ImageFilter.MaxFilter, ImageFilter.MinFilter
        bg = rank(rank(small, grow_ if dark else shrink), shrink if dark else grow_)
        bg = bg.filter(ImageFilter.BoxBlur(1)).resize((w, h), Image.BILINEAR)
        r_, g_, b_ = (ImageChops.subtract(bg, crop) if dark else ImageChops.subtract(crop, bg)).split()
        d = ImageChops.lighter(ImageChops.lighter(r_, g_), b_).filter(ImageFilter.BoxBlur(1))
        t = _threshold(d, outside, 4.0, 20)
        level = 255 - hist_at(d.histogram(mask=inside)[::-1], 0.03)   # the strongest strokes in the area: the words
        if level > t: found.append((level, d, t))
    top = max((v for v, _, _ in found), default=0)
    m1 = others = Image.new("L", (w, h), 0)
    for level, d, t in found:
        if level < 0.5 * top: continue                     # (the words' kind of stroke: dark or light, or both)
        # weaker strokes (a pattern, stripes, thin rules of the background) are left alone, and so is only what
        # is as strong as the words outside the area (neighbouring letters) kept away from
        m1 = ImageChops.lighter(m1, ImageChops.multiply(d.point(lambda v: 255 if v > max(t, 0.25 * level) else 0), inside))
        others = ImageChops.lighter(others, ImageChops.multiply(d.point(lambda v: 255 if v > max(t, 0.6 * level) else 0),
                                                                outside))
    others = _grow(others, 3)
    faint = not m1.getbbox()
    if faint:
        # nothing strong: look for faint marks (white or pale text on a light background). The background
        # is rebuilt from around the area only, so even big letters that fill it are found.
        bg = _pushpull(crop, outside)
        grain = _lum_offset(crop, crop.filter(ImageFilter.GaussianBlur(6)))
        t1 = _threshold(grain, outside, 1.75, 5)            # just above the grain (about 7 on typical paper)
        d1 = _lum_offset(crop, bg)
        m1 = ImageChops.multiply(d1.point(lambda v: 255 if v > t1 else 0), inside)
        m1 = m1.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))   # drop single specks
        if not m1.getbbox(): return None, None
    # stroke width (2 * area / outline) sets how far the soft edges reach
    area = ImageStat.Stat(m1).sum[0] / 255
    edge = ImageStat.Stat(ImageChops.subtract(m1, m1.filter(ImageFilter.MinFilter(3)))).sum[0] / 255
    stroke = 2 * area / max(1, edge)
    grow = 2 + int(stroke / 4)
    near = _grow(m1, grow)
    # second look: background rebuilt from everything except the marks; marks = what still stands out
    bg2 = _pushpull(crop, ImageChops.invert(near))
    d2 = _lum_offset(crop, bg2, 1) if faint else _maxdiff(crop, bg2).filter(ImageFilter.BoxBlur(1))
    clean = ImageChops.multiply(ImageChops.invert(_grow(near, 2)), inside)
    t2 = _threshold(d2, clean if clean.getbbox() else outside, 4.0, 4 if faint else 8)
    m2 = d2.point(lambda v: 255 if v > t2 else 0)
    m2 = ImageChops.multiply(m2, _grow(near, grow))   # only around real marks
    mask = ImageChops.lighter(m1, m2)
    mask = _grow(mask, grow)                                # take in the soft edge, glow and JPEG ringing
    return ImageChops.multiply(mask, inside), others

COPY_MATCH = 8           # Smart Erase fills a hole piece by piece from different places only if each matches the
                         # hole's edge this well (mean difference, 0-255): patterns and lines do; a photo's scenery doesn't

def _pattern_shifts(crop, hole, band):
    """Shifts (dx, dy) under which the background repeats itself round the hole: the band round it matches the
    picture that far away (a pattern's period, the run of a line or edge, plain grain), best first; only ones
    that really match (no worse than the band's own variety: a flat colour or gradient with nothing like it
    nearby is better filled smoothly). Searched on a small copy, then refined."""
    from PIL import Image, ImageChops, ImageStat
    w, h = crop.size
    def costs(img, hl, bd, shifts):                        # (compared only where the band is: quick)
        x0, y0, x1, y1 = bd.getbbox()                      # [(cost, dx, dy, whether all of the hole can come
        known, lum = ImageChops.invert(hl), img.convert("L")   #  from there)], best first
        b_c, l_c, h_c = bd.crop((x0, y0, x1, y1)), lum.crop((x0, y0, x1, y1)), hl.crop((x0, y0, x1, y1))
        need = ImageStat.Stat(b_c).sum[0] / 255 * 0.3
        out = []
        for dx, dy in shifts:
            there = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)   # (outside the picture: nothing known there)
            kn = known.crop(there)
            ok = ImageChops.multiply(b_c, kn)
            if ImageStat.Stat(ok).sum[0] / 255 < need: continue   # (too little of the band to compare)
            whole = not ImageChops.subtract(h_c, kn).getbbox()
            out.append((ImageStat.Stat(ImageChops.difference(l_c, lum.crop(there)), ok).mean[0], dx, dy, whole))
        return sorted(out)
    s = max(1, max(w, h) // 160)
    small = lambda im: im.resize((max(1, w // s), max(1, h // s)), Image.BOX)
    hs = small(hole).point(lambda v: 255 if v else 0)
    bs = ImageChops.subtract(small(band).point(lambda v: 255 if v else 0), hs)
    if not bs.getbbox(): return []
    box = hole.getbbox(); R = max(box[2] - box[0], box[3] - box[1]) // s + 8
    step = max(1, R // 24)
    coarse = costs(small(crop), hs, bs, [(dx, dy) for dy in range(-R, R + 1, step) for dx in range(-R, R + 1, step)
                                       if abs(dx) + abs(dy) >= 2])
    fine, r = [], s * step
    for c, dx, dy, whole in coarse[:10] + [c for c in coarse if c[3]][:3]:   # the best few (and the best few that
        # can fill all of the hole on their own), refined at full size
        fine += costs(crop, hole, band, [(dx * s + a, dy * s + b) for b in range(-r, r + 1, max(1, r // 3))
                                         for a in range(-r, r + 1, max(1, r // 3))])[:1]
    if not fine: return []
    lum = crop.convert("L")
    mid = hist_at(lum.histogram(mask=band), 0.5)
    spread = ImageStat.Stat(ImageChops.difference(lum, Image.new("L", lum.size, mid)), band).mean[0]
    # nearby wins over far away when they match about as well (a scan's texture changes across it), and along the
    # hole over across it (lines, bars and edges run along a line of words); a shift of a few pixels only smears
    bw, bh = box[2] - box[0], box[3] - box[1]
    fine = sorted((c + spread * (abs(dx) / bw + abs(dy) / bh) / 2, dx, dy, whole)
                  for c, dx, dy, whole in fine if max(abs(dx), abs(dy)) >= 6)
    if not fine: return []
    limit = min(3 * spread + 10, max(fine[0][0] * 1.5, fine[0][0] + 3))
    # and nothing stronger than the band round the hole may come in with the copy (a rule or edge further away)
    away = ImageChops.difference(lum, Image.new("L", lum.size, mid))
    most = hist_at(away.histogram(mask=band), 0.98) * 1.5 + 6
    known = ImageChops.invert(hole)
    def brings(dx, dy):
        there = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
        part = ImageChops.multiply(hole.crop(box), known.crop(there))
        return part.getbbox() and hist_at(away.crop(there).histogram(mask=part), 0.98) > most
    good = [f for f in fine if f[0] <= limit and not brings(*f[1:3])]
    if not good: return []
    one = [f for f in good if f[3] and f[0] <= good[0][0] * 1.3 + 1]   # one copy for all of the hole, if one fits about
    if one: return [one[0][1:3]]                                       # as well: seamless
    return list(dict.fromkeys(f[1:3] for f in good if f[0] <= COPY_MATCH))   # pieces only where they match closely
    # (a photo doesn't repeat: pieces of its scenery side by side look patched, so it is filled smoothly)

def _rebuild(crop, mask, extra=2, avoid=None, inner=None):
    """crop with the masked pixels replaced by background: copied as it is from where the background repeats
    (paper grain, patterns, lines and edges stay sharp: _pattern_shifts), else filled smoothly from round the hole
    (a flat colour or gradient), with a smooth correction so it meets the colours all round (nothing of the old
    marks leaks in). The repair reaches extra pixels further and fades out there, so a tinted rim around the marks
    (JPEG colour bleed, glow) blends away instead of outlining them."""
    from PIL import Image, ImageFilter, ImageChops
    region = _grow(mask, extra)
    if avoid is not None: avoid = ImageChops.subtract(avoid, mask)         # other letters: not part of the hole
    allowed = Image.new("L", crop.size, 255 if inner is None else 0)       # only inside the user's box ...
    if inner is not None: allowed.paste(255, inner)
    if avoid is not None: allowed = ImageChops.subtract(allowed, avoid)    # ... and never over other letters
    region = ImageChops.lighter(mask, ImageChops.multiply(region, allowed))
    # colours are learnt from a narrow band round the hole: a few pixels away from the marks (their soft, glowing
    # or JPEG-blurred edge would leave a pale ghost of the letters), and close by (so a bar or box the words sit on
    # keeps its colour; the page beyond it doesn't wash in)
    hole = _grow(region if avoid is None else ImageChops.lighter(region, avoid), 3)
    known = ImageChops.subtract(_grow(hole, 4), hole)
    # each part of the hole (and the band round it) copied from where the background repeats: the best shift first,
    # others where it would copy from the hole; first from the background itself, then from what was just filled
    # (the pattern runs on); anything left smoothly; then the correction (shading, gradients)
    shifts = _pattern_shifts(crop, hole, known)
    tex, todo, free = crop.copy(), _grow(hole, 4), ImageChops.invert(hole)
    for _ in range(8 if shifts else 0):
        before, filled = todo.histogram()[255], free
        for dx, dy in shifts:
            move = (1, 0, dx, 0, 1, dy)
            take = ImageChops.multiply(todo, filled.transform(free.size, Image.AFFINE, move))
            if not take.getbbox(): continue
            tex.paste(tex.transform(tex.size, Image.AFFINE, move), mask=take)
            todo = ImageChops.subtract(todo, take); free = ImageChops.lighter(free, take)
        if not todo.getbbox() or todo.histogram()[255] == before: break
    if todo.getbbox(): tex.paste(_pushpull(crop, known).filter(ImageFilter.GaussianBlur(2)), mask=todo)
    lift, drop = (_pushpull(ImageChops.subtract(a, b), known) for a, b in ((crop, tex), (tex, crop)))
    fill = ImageChops.subtract(ImageChops.add(tex, lift), drop)
    fade = ImageChops.lighter(ImageChops.multiply(_grow(mask, 1), allowed),
                              ImageChops.multiply(region.filter(ImageFilter.GaussianBlur(max(1, extra / 2))), allowed))
    fade = ImageChops.lighter(fade, mask)
    return Image.composite(fill, crop, fade)

def paper_tone(lum):
    """The paper's tone across a greyscale picture, following uneven light and shadows: worked out on a copy
    BG_PAPER_SIZE wide (any picture size gives the same result), the lightest tone around wins (ink taken away),
    smoothed."""
    from PIL import Image, ImageFilter
    f = BG_PAPER_SIZE / max(lum.size)
    small = lum.resize((max(1, round(lum.width * f)), max(1, round(lum.height * f))), Image.BOX)
    return small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(3)).resize(lum.size, Image.BILINEAR)

def even_light(a, paper):
    """a / paper * 255 (greyscale pictures): the paper becomes white, uneven light evened out."""
    from PIL import ImageMath
    return ImageMath.lambda_eval(lambda x: x["convert"](x["a"] * 255 / (x["b"] + 1), "L"), a=a, b=paper)

def _set_image_pixels(doc, xref, im, was_jpeg, one_bit, quality=92):
    """Store PIL image im (any size) as the pixels of image xref. Its place on the page, transparency
    mask and other uses stay as they were."""
    import io
    gray = im.mode == "L"
    if was_jpeg:
        b = io.BytesIO(); im.save(b, "JPEG", quality=quality, subsampling=0); data, filt = b.getvalue(), "/DCTDecode"
        doc.update_stream(xref, data, compress=False)
        doc.xref_set_key(xref, "Filter", filt)
        bpc = 8
    else:
        if one_bit: im = im.convert("L").point(lambda v: 255 if v >= 128 else 0).convert("1"); bpc = 1
        else: bpc = 8
        doc.update_stream(xref, im.tobytes(), compress=True)
    for key in ("DecodeParms", "Decode", "JBIG2Globals", "ImageMask"):
        drop_key(doc, xref, key)
    doc.xref_set_key(xref, "ColorSpace", "/DeviceGray" if gray or one_bit else "/DeviceRGB")
    doc.xref_set_key(xref, "BitsPerComponent", str(bpc))
    doc.xref_set_key(xref, "Width", str(im.width)); doc.xref_set_key(xref, "Height", str(im.height))

def _private_image(doc, page, xref):
    """If image xref is also used on another page, give this page its own copy (so cleaning it here
    leaves the other pages alone). Returns the xref to change."""
    others = any(xref in (im[0] for im in doc[n].get_images(full=True)) for n in range(len(doc)) if n != page.number)
    if not others: return xref
    for im in page.get_images(full=True):
        if im[0] == xref and im[9] == 0:                  # used directly by the page (not inside a form)
            new = doc.get_new_xref(); doc.update_object(new, "<<>>"); doc.xref_copy(xref, new)
            kind, res = doc.xref_get_key(page.xref, "Resources")
            if kind == "xref":                             # shared resources: give the page its own
                res = doc.xref_object(int(res.split()[0]), compressed=True)
            if kind in ("xref", "dict"):
                doc.xref_set_key(page.xref, "Resources", res)
                k2, xo = doc.xref_get_key(page.xref, "Resources/XObject")
                if k2 == "xref":
                    doc.xref_set_key(page.xref, "Resources/XObject", doc.xref_object(int(xo.split()[0]), compressed=True))
                doc.xref_set_key(page.xref, f"Resources/XObject/{im[7]}", f"{new} 0 R")
                return new
    return xref                                           # inside a shared form: change it everywhere

def _clean_image(doc, page, xref, matrix, r):
    """Remove the marks inside r (page coordinates) from image xref and rebuild its background there.
    Returns True if something was removed."""
    from PIL import Image
    info = doc.extract_image(xref) or {}
    if doc.xref_get_key(xref, "ImageMask")[1] == "true": return False
    pix = pymupdf.Pixmap(doc, xref)
    if pix.alpha: pix = pymupdf.Pixmap(pix, 0)
    if pix.n not in (1, 3): pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    W, H = pix.width, pix.height
    inv = ~pymupdf.Matrix(matrix)
    pts = [p * inv for p in (r.tl, r.tr, r.bl, r.br)]
    x0, x1 = max(0, int(min(p.x for p in pts) * W)), min(W, int(max(p.x for p in pts) * W + 0.999))
    y0, y1 = max(0, int(min(p.y for p in pts) * H)), min(H, int(max(p.y for p in pts) * H + 0.999))
    if x1 - x0 < 3 or y1 - y0 < 3: return False
    m = max(x1 - x0, y1 - y0, 24)                         # room around the area to learn the background from
    c0, c1 = (max(0, x0 - m), max(0, y0 - m)), (min(W, x1 + m), min(H, y1 + m))
    im = Image.frombytes("L" if pix.n == 1 else "RGB", (W, H), pix.samples)
    crop = im.crop((*c0, *c1)).convert("RGB")
    inner = (x0 - c0[0], y0 - c0[1], x1 - c0[0], y1 - c0[1])
    mask, others = _ink_mask(crop, inner)
    if mask is None: return False
    jpeg = info.get("ext") in ("jpeg", "jpg", "jpx")
    fixed = _rebuild(crop, mask, extra=8 if jpeg else 2, avoid=others, inner=inner)    # JPEG: colours bleed up to a block (8 px) around marks
    im.paste(fixed.convert(im.mode), c0)
    one_bit = info.get("bpc") == 1 and pix.n == 1
    _set_image_pixels(doc, _private_image(doc, page, xref), im, info.get("ext") in ("jpeg", "jpg"), one_bit)
    return True

def erase_content(doc, pno, rect):
    """Remove what sits on top inside rect (page coordinates as displayed): text, pictures, lines, comments,
    form fields and links. The background stays: an underlying picture is kept exactly, and when the marks
    are part of a scanned picture they are taken out of it and the background is rebuilt from around them.
    Returns a short description of what was removed."""
    page = doc[pno]
    rd = pymupdf.Rect(rect) & page.rect
    if rd.is_empty: return "nothing"
    r = (rd * page.derotation_matrix).normalize()          # PDF coordinates (as stored, before page rotation)
    def centre_in(box):
        b = pymupdf.Rect(box); return rd.contains(pymupdf.Point((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2))
    removed = {"comment": 0, "form field": 0, "link": 0}
    for a in list(page.annots() or []):
        if a.type[0] != pymupdf.PDF_ANNOT_REDACT and centre_in(a.rect):
            page.delete_annot(a); removed["comment"] += 1
    for w in list(page.widgets() or []):
        if centre_in(w.rect): page.delete_widget(w); removed["form field"] += 1
    for l in page.get_links():
        if centre_in(l["from"]): page.delete_link(l); removed["link"] += 1
    letters = hidden = 0                                    # visible letters / invisible ones (a scan's OCR layer)
    for sp in page.get_texttrace():
        see = sp.get("type", 0) != 3 and sp.get("opacity", 1) > 0
        for ch in sp["chars"]:
            if chr(ch[0]).strip() and r.intersects(ch[3]):
                if see: letters += 1
                else: hidden += 1
    lines = sum(1 for dr in page.get_drawings() if not dr["rect"].is_infinite
                and r.contains(dr["rect"].tl) and r.contains(dr["rect"].br))   # (a straight line has no area)
    on_top, under = [], []                                  # pictures inside the area / pictures behind it
    for im in page.get_images(full=True):
        for box, mat in page.get_image_rects(im[0], transform=True):
            part = box & r
            if part.is_empty: continue
            (on_top if abs(part) >= 0.8 * abs(box) else under).append((im[0], box, mat))
    pictures = 0
    if letters or lines or on_top:                          # real objects on top: remove them, keep the rest
        for xref, box, mat in on_top:
            used_elsewhere = any(xref in (i[0] for i in doc[n].get_images(full=True)) for n in range(len(doc)) if n != pno)
            if not used_elsewhere and len(page.get_image_rects(xref)) == 1:
                page.delete_image(xref); pictures += 1
        if letters or lines or hidden:
            page.add_redact_annot(r, fill=False, cross_out=False)   # (redaction takes stored coordinates)
            redact(page, text=True)
        parts = [f"{letters} letter{'s' if letters != 1 else ''}"] if letters else []
        if pictures: parts.append(f"{pictures} picture{'s' if pictures != 1 else ''}")
        if lines: parts.append(f"{lines} line{'s' if lines != 1 else ''} or shape{'s' if lines != 1 else ''}")
        parts += [f"{n} {k}{'s' if n != 1 else ''}" for k, n in removed.items() if n]
        kept = len(on_top) - pictures
        note = "; background kept" + (f" ({kept} picture{'s' if kept != 1 else ''} also used elsewhere left in place)" if kept else "")
        return (", ".join(parts) or "nothing") + note
    cleaned = 0                                             # nothing on top: the marks are part of a picture
    for xref, box, mat in sorted(under, key=lambda t: -abs(t[1])):
        try:
            if _clean_image(doc, page, xref, mat, r): cleaned += 1
        except Exception:
            pass
    if hidden:                                              # the scan's hidden OCR text for those words too
        page.add_redact_annot(r, fill=False, cross_out=False)
        apply_redactions(page, images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                         text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    parts = [f"{n} {k}{'s' if n != 1 else ''}" for k, n in removed.items() if n]
    if cleaned: parts.insert(0, "marks removed from the picture, background rebuilt")
    return ", ".join(parts) or "nothing that stands out from the background"

# ---------- Convert to PDF / Combine PDF files (Explorer right-click menu) ----------
WORD_TYPES = (".doc", ".docx", ".docm", ".dot", ".dotx", ".rtf", ".odt")
TEXT_TYPES = (".txt", ".log", ".csv", ".md", ".ini")
IMAGE_TYPES = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff")
CONVERT_TYPES = WORD_TYPES + (".txt",) + IMAGE_TYPES     # get "Convert to PDF" in the right-click menu
NO_WINDOW = 0x08000000                                    # run helpers (PowerShell, LibreOffice) without a console

class HandoffQueue:
    """Files handed over by the other PdfEdit copies Windows starts for the other selected items."""
    def __init__(self, srv, first):
        self.srv, self.items, self.lock = srv, [os.path.abspath(p) for p in first], threading.Lock()
        self.last = time.time()
        if srv: threading.Thread(target=self._serve, daemon=True).start()
    def _serve(self):
        while True:
            try: c, _ = self.srv.accept()
            except OSError: return                         # closed
            try:
                c.settimeout(3); buf = b""
                while True:
                    part = c.recv(65536)
                    if not part or len(buf) > 1 << 20: break   # (file names only: 1 MB is thousands of them)
                    buf += part
            except OSError: pass
            finally: c.close()
            with self.lock:
                for p in buf.decode("utf-8", "replace").splitlines():
                    if p.strip() and os.path.isfile(p): self.items.append(p)
                self.last = time.time()
    def take(self):
        with self.lock:
            out, self.items = self.items, []
            return out
    def close(self):
        try: self.srv and self.srv.close()
        except OSError: pass

def same_file(a, b):
    """Whether two paths name the same file (Windows: letter case and / or \\ don't matter)."""
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))

def natural_key(path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", os.path.basename(path))]

def unique_pdf_path(src, taken=()):
    """report.docx -> report.pdf, or report (2).pdf ... if that name is already used."""
    base = os.path.splitext(src)[0]; p, i = base + ".pdf", 2
    while os.path.exists(p) or p.lower() in taken:
        p, i = f"{base} ({i}).pdf", i + 1
    return p

def clean_new_pdf(data, out):
    """Save a PDF that PyMuPDF created, without PyMuPDF's own Producer entry or writer comment."""
    doc = pymupdf.open("pdf", data)
    drop_key(doc, doc.pdf_catalog(), "Info")
    save_pdf(doc, out); doc.close()

def read_text_file(path):
    raw = open(path, "rb").read()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")): return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try: return raw.decode(enc)
        except UnicodeDecodeError: continue

def paper():
    """Letter in the US and Canada, A4 elsewhere (from the Windows region setting)."""
    try:
        import locale
        loc = (locale.getlocale()[0] or "").lower()
        if any(k in loc for k in ("united states", "en_us", "canada", "en_ca", "fr_ca", "mexico", "es_mx")):
            return pymupdf.paper_rect("letter")
    except Exception: pass
    return pymupdf.paper_rect("a4")

def text_to_pdf(src, out):
    """A text file as clean pages (like printing from Notepad): monospaced, long lines wrapped."""
    import html, io
    text = read_text_file(src).replace("\r\n", "\n").replace("\r", "\n").expandtabs(4)
    body = "<pre>" + html.escape(text) + "</pre>" if text.strip() else "<pre> </pre>"
    css = "pre { font-family: monospace; font-size: 10pt; line-height: 1.25; white-space: pre-wrap; margin: 0; }"
    story, buf = pymupdf.Story(html=body, user_css=css), io.BytesIO()
    writer, page = pymupdf.DocumentWriter(buf), paper()
    where, more = page + (54, 54, -54, -54), True
    while more:
        dev = writer.begin_page(page); more, _ = story.place(where); story.draw(dev); writer.end_page()
    writer.close()
    clean_new_pdf(buf.getvalue(), out)

def image_to_pdf(src, out):
    """An image (every frame of a multi-page TIFF) as PDF pages, its pixels exactly as they are (a JPEG byte for
    byte). The page has the size the image's dpi gives it; where that is no real size (a page under 2 or over 17
    inches long, from a missing or wrong dpi) the page is the image fitted on A4 / Letter instead."""
    with pymupdf.open(src) as img, pymupdf.open("pdf", img.convert_to_pdf()) as pdf:
        paper_rect = paper()
        for page in pdf:
            w, h = page.rect.width, page.rect.height
            if 2 * 72 <= max(w, h) <= 17 * 72: continue
            a, b = sorted((paper_rect.width, paper_rect.height))[::1 if w <= h else -1]
            f = min(a / w, b / h)                          # the page and its drawing scaled (the image stays a
            page.set_mediabox(pymupdf.Rect(0, 0, w * f, h * f))   # picture of the page itself)
            page.clean_contents(); x = page.get_contents()[0]
            pdf.update_stream(x, b"q %.6f 0 0 %.6f 0 0 cm\n" % (f, f) + pdf.xref_stream(x) + b"\nQ")
        clean_new_pdf(pdf.tobytes(), out)

def word_installed():
    if sys.platform != "win32": return False
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID")); return True
    except OSError:
        return False

def libreoffice_path():
    mac = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    if MAC: return mac if os.path.exists(mac) else None
    if sys.platform != "win32": return None
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        p = os.path.join(base, "LibreOffice", "program", "soffice.exe")
        if os.path.exists(p): return p
    return None

# ---------- printing. Windows: each page goes straight to the printer (GDI) as a picture, PRINT_DPI fine at most,
# a band of rows at a time (memory stays small); nothing goes through another program. Mac (and Linux): a PDF of
# the pages goes to the system's printing (CUPS: lp). ----------
PRINT_DPI = {True: 300, False: 600}                      # colour / grey (1 byte a dot: finer for the same size)
PRINT_BAND = 1000                                        # rows of dots sent at a time
_WP = None

def win_print_api():
    """Windows' printing functions, with their argument types (handles are 64-bit). Once."""
    global _WP
    if _WP: return _WP
    import ctypes
    from ctypes import wintypes as W
    g, s, P, I = ctypes.windll.gdi32, ctypes.WinDLL("winspool.drv"), ctypes.c_void_p, ctypes.c_int
    U = ctypes.POINTER(W.DWORD)
    for f, res, args in ((g.CreateDCW, P, (W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, P)), (g.CreateICW, P, (W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, P)),
                         (g.ResetDCW, P, (P, P)), (g.StartDocW, I, (P, P)), (g.StartPage, I, (P,)), (g.EndPage, I, (P,)),
                         (g.EndDoc, I, (P,)), (g.AbortDoc, I, (P,)), (g.DeleteDC, W.BOOL, (P,)), (g.GetDeviceCaps, I, (P, I)),
                         (g.SetStretchBltMode, I, (P, I)), (g.SetBrushOrgEx, W.BOOL, (P, I, I, P)),
                         (g.StretchDIBits, I, (P,) + (I,) * 8 + (P, P, W.UINT, W.DWORD)),
                         (s.OpenPrinterW, W.BOOL, (W.LPCWSTR, ctypes.POINTER(W.HANDLE), P)), (s.ClosePrinter, W.BOOL, (W.HANDLE,)),
                         (s.DocumentPropertiesW, W.LONG, (W.HWND, W.HANDLE, W.LPCWSTR, P, P, W.DWORD)),
                         (s.DeviceCapabilitiesW, I, (W.LPCWSTR, W.LPCWSTR, W.WORD, P, P)),
                         (s.EnumPrintersW, W.BOOL, (W.DWORD, W.LPCWSTR, W.DWORD, P, W.DWORD, U, U)),
                         (s.GetDefaultPrinterW, W.BOOL, (W.LPWSTR, U))):
        f.restype, f.argtypes = res, args
    _WP = types.SimpleNamespace(g=g, s=s, ct=ctypes)
    return _WP

def run_quiet(args):
    """A command's output ("" if it can't run)."""
    import subprocess
    try: return subprocess.run(args, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError): return ""

def printers():
    """The printers' names, and the default one's (or None)."""
    if sys.platform != "win32":
        names = run_quiet(["lpstat", "-e"]).split()
        d = run_quiet(["lpstat", "-d"]).rpartition(":")[2].strip()
        return names, d if d in names else None
    A = win_print_api(); ct = A.ct
    need, count = ct.c_ulong(), ct.c_ulong()
    A.s.EnumPrintersW(6, None, 4, None, 0, ct.byref(need), ct.byref(count))    # local and network printers
    buf = ct.create_string_buffer(need.value or 1)
    if not A.s.EnumPrintersW(6, None, 4, buf, need, ct.byref(need), ct.byref(count)): return [], None
    step = 3 * ct.sizeof(ct.c_void_p)                    # PRINTER_INFO_4: its name first
    names = [ct.wstring_at(ct.c_void_p.from_buffer(buf, k * step).value) for k in range(count.value)]
    n = ct.c_ulong(0); A.s.GetDefaultPrinterW(None, ct.byref(n))
    d = ct.create_unicode_buffer(n.value or 1)
    return names, d.value if n.value and A.s.GetDefaultPrinterW(d, ct.byref(n)) and d.value in names else None

def printer_setup(name, setup=None, window=None):
    """Windows: a printer's setup (its DEVMODE, as bytes): the printer's own, or setup changed in the printer's own
    window (window: the pop-up it opens over; None if Cancel is clicked there)."""
    A = win_print_api(); ct = A.ct
    h = ct.c_void_p()
    if not A.s.OpenPrinterW(name, ct.byref(h), None): raise OSError(f"{name} can't be reached")
    try:
        size = A.s.DocumentPropertiesW(None, h, name, None, None, 0)
        if size <= 0: raise OSError(f"{name} doesn't give its settings")
        out = ct.create_string_buffer(size)
        given = ct.create_string_buffer(setup, max(size, len(setup))) if setup else None
        r = A.s.DocumentPropertiesW(window, h, name, out, given, 2 | (8 if setup else 0) | (4 if window else 0))
    finally: A.s.ClosePrinter(h)
    return None if r != 1 else out.raw                   # (1: OK)

def setup_with(setup, landscape=None, colour=None, duplex=None):
    """A copy of a printer setup (DEVMODE) with these set, and one copy (PdfEdit sends each copy itself)."""
    import struct
    b = bytearray(setup)
    fields = struct.unpack_from("<I", b, 72)[0] | 0x100  # dmFields: copies, and what is set
    struct.pack_into("<h", b, 86, 1)
    for value, at, flag in ((landscape, 76, 0x1), (colour, 92, 0x800), (duplex, 94, 0x1000)):
        if value is not None: struct.pack_into("<h", b, at, 2 if value else 1); fields |= flag
    struct.pack_into("<I", b, 72, fields)
    return bytes(b)

def setup_choices(setup):
    """Colour and both sides as a printer setup has them."""
    import struct
    colour, duplex = struct.unpack_from("<hh", setup, 92)
    return colour != 1, duplex > 1

def dc_paper(dc):
    """A printer's page (Windows): its paper and printable area in points, and its dots per point."""
    g = win_print_api().g
    pw, ph, ox, oy, hr, vr, dx, dy = (g.GetDeviceCaps(dc, k) for k in (110, 111, 112, 113, 8, 10, 88, 90))
    return {"paper": (pw * 72 / dx, ph * 72 / dy), "area": (ox * 72 / dx, oy * 72 / dy, (ox + hr) * 72 / dx, (oy + vr) * 72 / dy),
            "dots": (dx / 72, dy / 72)}

def printer_info(name, setup=None):
    """What a printer prints on, upright: {"paper": (w, h), "area": printable (x0, y0, x1, y1), in points;
    "colour", "duplex": whether it can}. (Mac and Linux: the paper set for it, a small margin, both can.)"""
    if sys.platform != "win32":
        opts = run_quiet(["lpoptions", "-p", name])
        m = re.search(r"media=\S*?(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)(mm|in)", opts)
        got = re.search(r"media=(\w+)", opts)
        w, h = ((float(m[1]) * (72 if m[3] == "in" else 72 / 25.4), float(m[2]) * (72 if m[3] == "in" else 72 / 25.4)) if m else
                next((size for size, n in PAPER.items() if got and n.lower() == got[1].lower()), (595, 842)))
        return {"paper": (w, h), "area": (12, 12, w - 12, h - 12), "colour": True, "duplex": True}
    A = win_print_api()
    dc = A.g.CreateICW("WINSPOOL", name, None, A.ct.create_string_buffer(setup_with(setup, landscape=False), len(setup)))
    if not dc: raise OSError(f"{name} doesn't answer")
    try: info = dc_paper(dc)
    finally: A.g.DeleteDC(dc)
    info.update(colour=A.s.DeviceCapabilitiesW(name, None, 32, None, None) == 1,       # DC_COLORDEVICE
                duplex=A.s.DeviceCapabilitiesW(name, None, 7, None, None) == 1)        # DC_DUPLEX
    return info

def turned(info):
    """The same paper the other way up (its printable area turned with it)."""
    (w, h), (x0, y0, x1, y1) = info["paper"], info["area"]
    return {**info, "paper": (h, w), "area": (y0, w - x1, y1, w - x0)}

def print_landscape(page, orient):
    return orient == "landscape" or orient == "auto" and page.rect.width > page.rect.height

def print_place(page_w, page_h, info, size):
    """Where a page goes on the paper (x0, y0, x1, y1 in points), in the middle of its printable area: as large as
    fits (fit), its real size (actual), or its real size unless that doesn't fit (shrink)."""
    x0, y0, x1, y1 = info["area"]
    s = min((x1 - x0) / page_w, (y1 - y0) / page_h)
    if size == "actual" or size == "shrink" and s > 1: s = 1
    cx, cy, w, h = (x0 + x1) / 2, (y0 + y1) / 2, page_w * s / 2, page_h * s / 2
    return cx - w, cy - h, cx + w, cy + h

def print_pages(doc, pages, printer, opt, title, progress):
    """Print pages (0-based, in order) of doc. opt: setup (Windows), size, orient, tone (colour, grey, or bw: made
    black and white first, as the Black & White tool does, on a copy), duplex, copies, collate."""
    if opt["tone"] == "bw":
        doc = pymupdf.open("pdf", doc.tobytes()); convert_colours(doc, sorted(set(pages)), "bw", progress)
    order = [k for c in range(opt["copies"]) for k in pages] if opt["collate"] else [k for k in pages for c in range(opt["copies"])]
    if sys.platform != "win32":                          # a PDF of the pages to the system's printing
        import subprocess, tempfile
        part = pymupdf.open("pdf", doc.tobytes()); part.select(pages)
        fd, path = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
        try:
            part.save(path)
            args = ["lp", "-d", printer, "-t", title, "-n", str(opt["copies"]), "-o", "collate=" + str(opt["collate"]).lower(),
                    "-o", "print-scaling=" + {"fit": "fit", "actual": "none", "shrink": "auto-fit"}[opt["size"]],
                    "-o", "sides=" + ("two-sided-long-edge" if opt["duplex"] else "one-sided")]
            if opt["orient"] != "auto": args += ["-o", "orientation-requested=" + ("4" if opt["orient"] == "landscape" else "3")]
            if opt["tone"] != "colour": args += ["-o", "print-color-mode=monochrome", "-o", "ColorModel=Gray"]
            progress("sending\u2026")
            r = subprocess.run(args + [path], capture_output=True, text=True, timeout=120)
            if r.returncode: raise OSError(r.stderr.strip() or "the printer didn't take the pages")
        finally: os.remove(path)
        return
    from PIL import Image
    import struct
    A = win_print_api(); g, ct = A.g, A.ct
    grey = opt["tone"] != "colour"
    def setup(landscape):
        b = setup_with(opt["setup"], landscape=landscape, colour=not grey, duplex=opt["duplex"])
        return ct.create_string_buffer(b, len(b))
    class DOCINFO(ct.Structure):
        _fields_ = [("size", ct.c_int), ("name", ct.c_wchar_p), ("output", ct.c_wchar_p), ("kind", ct.c_wchar_p), ("flags", ct.c_ulong)]
    di = DOCINFO(ct.sizeof(DOCINFO), title, None, None, 0)
    landscape = print_landscape(doc[order[0]], opt["orient"])
    dc = g.CreateDCW("WINSPOOL", printer, None, setup(landscape))
    if not dc: raise OSError(f"{printer} doesn't answer")
    palette = b"".join(bytes((v, v, v, 0)) for v in range(256)) if grey else b""
    try:
        if g.StartDocW(dc, ct.byref(di)) <= 0: raise OSError("the printer didn't start the job")
        for done, k in enumerate(order, 1):
            progress(f"page {done} of {len(order)}\u2026")
            page = doc[k]
            if print_landscape(page, opt["orient"]) != landscape:        # (turned between pages)
                landscape = not landscape; g.ResetDCW(dc, setup(landscape))
            if g.StartPage(dc) <= 0: raise OSError("the printer didn't take a page")
            g.SetStretchBltMode(dc, 4); g.SetBrushOrgEx(dc, 0, 0, None)  # (HALFTONE: smooth when stretched)
            info = dc_paper(dc); (dx, dy), (ax, ay) = info["dots"], info["area"][:2]
            pw, ph = page.rect.width, page.rect.height
            x0, y0, x1, y1 = print_place(pw, ph, info, opt["size"])
            s = (x1 - x0) / pw                            # points on the paper for each point of the page
            z = min(s * dx, PRINT_DPI[not grey] / 72)    # the picture's dots for each point of the page
            band = PRINT_BAND / z
            left, right = round((x0 - ax) * dx), round((x1 - ax) * dx)
            t = 0
            while t < ph - 0.01:
                b = min(ph, t + band)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=pymupdf.Rect(0, t, pw, b),
                                      colorspace=pymupdf.csGRAY if grey else pymupdf.csRGB, alpha=False)
                w, h = pix.width, pix.height
                im = Image.frombytes("L" if grey else "RGB", (w, h), pix.samples)
                stride = (w * (1 if grey else 3) + 3) // 4 * 4                 # (rows of 4-byte steps)
                bits = im.tobytes("raw", "L" if grey else "BGR", stride, 1)
                head = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 8 if grey else 24, 0, 0, 0, 0, 256 if grey else 0, 0)
                top, bottom = round((y0 + t * s - ay) * dy), round((y0 + b * s - ay) * dy)
                if not g.StretchDIBits(dc, left, top, right - left, bottom - top, 0, 0, w, h, bits, head + palette, 0, 0x00CC0020):
                    raise OSError("the printer didn't take a page's picture")
                t = b
            if g.EndPage(dc) <= 0: raise OSError("the printer didn't finish a page")
        if g.EndDoc(dc) <= 0: raise OSError("the printer didn't finish the job")
    except Exception:
        g.AbortDoc(dc); raise
    finally: g.DeleteDC(dc)

POWERSHELL = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]

# ---------- Scan (Windows): Windows' own scanner support (WIA) gives the pictures, PdfEdit makes the pages ----------
SCAN_SOURCES = {"glass": 2, "feeder": 1, "duplex": 5}   # WIA document handling: flatbed, feeder, feeder + both sides
SCAN_PAPERS = {n: {"width": w * 1000 // 72, "height": h * 1000 // 72}          # the paper's area, in 1/1000 inch
               for (w, h), n in PAPER.items() if n in ("A4", "Letter", "Legal")}
SCAN_DPIS = (150, 200, 300, 600)                       # the resolutions offered
SCAN_JPEG = 85                                         # scanned pages: JPEG about as scanners save them
SCAN_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$dm = New-Object -ComObject WIA.DeviceManager
function Prop($props, $id) { foreach ($p in $props) { if ($p.PropertyID -eq $id) { return $p } } }
function Set-Prop($props, $id, $value) {          # (a setting the scanner doesn't have is left alone)
  $p = Prop $props $id; if ($p) { try { $p.Value = $value } catch {} }
}
if ($env:PDFEDIT_SCAN -eq 'list') {                # each scanner: its sources and each one's resolutions ("2=75,..;1=..")
  foreach ($d in $dm.DeviceInfos) { if ($d.Type -eq 1) {
    $dpis, $caps = @(), 2
    try {
      $dev = $d.Connect(); $p = Prop $dev.Properties 3086; if ($p) { $caps = $p.Value }
      foreach ($s in 2, 1, 5) { if (($caps -band $s) -eq $s) {
        Set-Prop $dev.Properties 3088 $s; $p = Prop $dev.Items.Item(1).Properties 6147
        if ($p -and $p.SubType -eq 2) { $dpis += "$s=" + (($p.SubTypeValues | ForEach-Object { $_ }) -join ",") }
      } }
    } catch {}
    "SCANNER`t" + $d.DeviceID + "`t" + $d.Properties.Item('Name').Value + "`t" + ($dpis -join ";") + "`t" + $caps
  } }
  exit
}
$info = $null
foreach ($d in $dm.DeviceInfos) { if ($d.DeviceID -eq $env:PDFEDIT_DEVICE) { $info = $d } }
if (-not $info) { "ERROR`tThe scanner can't be found. Is it switched on and connected?"; exit }
try { $dev = $info.Connect() } catch { "ERROR`tThe scanner doesn't answer (it may be busy or asleep): " + $_.Exception.Message; exit }
$source = [int]$env:PDFEDIT_SOURCE
Set-Prop $dev.Properties 3088 $source              # glass / feeder / feeder, both sides
if ($source -ne 2) { Set-Prop $dev.Properties 3096 1 }   # the feeder: a page at a time, until it's empty (some refuse 0: all)
$item = $dev.Items.Item(1)
$dpi = [int]$env:PDFEDIT_DPI
Set-Prop $item.Properties 6146 ([int]$env:PDFEDIT_INTENT)   # colour / greyscale
Set-Prop $item.Properties 6147 $dpi
Set-Prop $item.Properties 6148 $dpi
$p = Prop $item.Properties 6147; if ($p) { $dpi = [int]$p.Value; "DPI`t$dpi" }   # (what it scans at, if it refused that)
$reg = Prop $dev.Properties $(if ($source -eq 2) { 3079 } else { 3078 })   # where the paper lies: left, centre or right
foreach ($a in @(@(6149, 6151, $env:PDFEDIT_WIDTH, $(if ($reg) { $reg.Value } else { 0 })), @(6150, 6152, $env:PDFEDIT_HEIGHT, 0))) {
  $ext = Prop $item.Properties $a[1]                 # the paper's area only (a scanner reads its longest page)
  if ($ext -and $ext.SubType -eq 1) {
    $max = $ext.SubTypeMax; $size = [Math]::Min($max, [int]([double]$a[2] * $dpi / 1000))
    Set-Prop $item.Properties $a[0] 0; Set-Prop $item.Properties $a[1] $size
    Set-Prop $item.Properties $a[0] ([int](($max - $size) * $a[3] / 2))
  }
}
$format = '{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}'      # BMP, which every scanner gives, or the scanner's own choice
$p = Prop $item.Properties 4105; if ($p -and $p.Value) { $format = $p.Value }
$n = 0
while ($true) {
  try { $img = $item.Transfer($format) }
  catch {
    $e = $_.Exception; if ($e.InnerException) { $e = $e.InnerException }   # (PowerShell wraps the scanner's error)
    if ($e.HResult -eq -2145320957) {                  # 0x80210003: no (more) paper in the feeder
      if ($n -eq 0) { "ERROR`tThe feeder is empty: put the pages in it, then Scan." }
      break
    }
    "ERROR`t" + $e.Message; break
  }
  $n++; $path = Join-Path $env:PDFEDIT_OUT ("page{0:D3}.img" -f $n)
  $img.SaveFile($path); "PAGE`t" + $path
  if ($source -eq 2) { break }                       # the glass: one page at a time
}
"""

def run_powershell(script, work, what, on_line=None, **settings):
    """Run a PowerShell script (in folder work) with these settings (as PDFEDIT_ variables, also PDFEDIT_OUT=work): the
    lines it printed, split at tabs ([kind, ...]), each also handed to on_line as it comes. what: for the message if
    PowerShell can't be started ("Windows' scanning")."""
    import subprocess, threading
    path = os.path.join(work, "script.ps1")
    with open(path, "w", encoding="utf-8-sig") as f: f.write(script)
    env = dict(os.environ, PDFEDIT_OUT=work, **{"PDFEDIT_" + k.upper(): str(v) for k, v in settings.items()})
    lines = []
    try:
        p = subprocess.Popen(POWERSHELL + [path], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        stop = threading.Timer(900, p.kill); stop.daemon = True; stop.start()   # (a script that hangs: stopped)
        for raw in p.stdout:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if "\t" in line:
                lines.append(line.split("\t"))
                if on_line: on_line(lines[-1])
        p.wait(timeout=60); stop.cancel()
    except (OSError, subprocess.SubprocessError) as e:
        lines.append(["ERROR", f"{what} could not be started: {e}"])
    return lines

def run_scan(**settings):
    """Run SCAN_SCRIPT with these settings (scan="list", or device, source, intent, dpi): the folder it wrote the
    pictures in, and the lines it printed, split at tabs ([kind, ...])."""
    import tempfile
    work = tempfile.mkdtemp(prefix="pdfedit_scan_")
    return work, run_powershell(SCAN_SCRIPT, work, "Windows' scanning", **settings)

def scan_pages(files, dpi, tone, straighten, clean, compact=False, read=None, progress=lambda text: None):
    """Scanned pictures (files) as a new PDF, a page each (its size from the resolution dpi the scanner used), then straightened
    (Deskew), cleaned (Clean Background), their text read (Read Text, in language read) and made black and white
    (tone "bw") or compact (Compact scans) as chosen."""
    import io
    from PIL import Image
    doc = pymupdf.open()
    for f in files:
        im = Image.open(f); res = dpi or (im.info.get("dpi") or (300, 300))[0]   # (the scanner's word first)
        im = im.convert("RGB" if tone == "colour" else "L")
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=SCAN_JPEG)
        page = doc.new_page(width=im.width * 72 / res, height=im.height * 72 / res)
        page.insert_image(page.rect, stream=buf.getvalue())
    pages = list(range(len(doc)))
    if straighten: deskew_pages(doc, pages, progress)
    if clean: clean_background(doc, pages, progress)
    if read: ocr_pages(doc, pages, read, progress)
    if tone == "bw": convert_colours(doc, pages, "bw", progress)
    elif compact: compact_scans(doc, pages, progress)
    return doc

WORD_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ins = $env:PDFEDIT_IN -split "`n"; $outs = $env:PDFEDIT_OUT -split "`n"
# Word's methods take their options "by reference", which PowerShell can't pass directly: call them through
# InvokeMember, with every option given by name
function Invoke-Word($target, [string]$method, [object[]]$values, [string[]]$names) {
  $target.GetType().InvokeMember($method, [Reflection.BindingFlags]::InvokeMethod, $null, $target, $values,
                                 $null, $null, $names)
}
function Get-Reason($err) {
  $e = $err.Exception; while ($e.InnerException) { $e = $e.InnerException }
  return ($e.Message -split "`n")[0].Trim()
}
# note which Word program we start, so PdfEdit can close exactly that one if it stops responding
$before = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
$w = New-Object -ComObject Word.Application
Get-Process WINWORD -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id } |
  ForEach-Object { [Console]::Out.WriteLine("PID`t" + $_.Id) }
[Console]::Out.Flush()
$w.Visible = $false; $w.DisplayAlerts = 0
try { $w.AutomationSecurity = 3 } catch {}              # macros off: no macro warnings
try { $w.Options.ConfirmConversions = $false } catch {}
try {
  for ($i = 0; $i -lt $ins.Count; $i++) {
    [Console]::Out.WriteLine("START`t$i"); [Console]::Out.Flush()
    try {
      # read-only, not in Recent files, no encoding dialog; a dummy password makes a protected
      # document fail instead of asking for its password
      $d = Invoke-Word $w.Documents 'Open' @($ins[$i], $false, $true, $false, 'PdfEdit-no-password', $true) `
             @('FileName', 'ConfirmConversions', 'ReadOnly', 'AddToRecentFiles', 'PasswordDocument', 'NoEncodingDialog')
      try {
        Invoke-Word $d 'ExportAsFixedFormat' @($outs[$i], 17) @('OutputFileName', 'ExportFormat') | Out-Null
        [Console]::Out.WriteLine("OK`t$i")
      } finally { Invoke-Word $d 'Close' @(0) @('SaveChanges') | Out-Null }
    } catch { [Console]::Out.WriteLine("ERR`t$i`t" + (Get-Reason $_)) }
    [Console]::Out.Flush()
  }
} finally {
  try { Invoke-Word $w 'Quit' @(0) @('SaveChanges') | Out-Null } catch {}
  [void][Runtime.InteropServices.Marshal]::ReleaseComObject($w)
}
"""
WORD_START_LIMIT, WORD_FILE_LIMIT = 60, 90                # seconds before PdfEdit gives up on Word

def word_pids():
    """Process ids of the Word programs running now (Windows)."""
    import subprocess, csv
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq WINWORD.EXE", "/FO", "CSV", "/NH"], capture_output=True,
                             timeout=15, creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
        return {int(r[1]) for r in csv.reader(out.splitlines()) if len(r) > 1 and r[1].isdigit()}
    except Exception:
        return set()

def _kill(pids):
    import subprocess
    for pid in pids:
        try: subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=15,
                            creationflags=NO_WINDOW)
        except Exception: pass

def word_to_pdf(pairs, cancel=None, status=lambda src, text: None):
    """Convert Word documents with Microsoft Word itself (exact layout), one Word session for all of them.
    Word runs hidden; it works on temporary copies (no OneDrive, lock or "downloaded file" prompts), and if it
    stops responding (a hidden message waiting for an answer) PdfEdit closes that Word and says so.
    pairs: [(src, out)]. Returns {src: None if done, or an error message}."""
    import subprocess, tempfile, shutil, queue as _q
    work = tempfile.mkdtemp(prefix="pdfedit_word_")
    copies = []
    for k, (src, out) in enumerate(pairs):
        c = os.path.join(work, f"doc{k}{os.path.splitext(src)[1].lower()}")
        try: shutil.copyfile(src, c)
        except OSError: c = src                           # can't copy: let Word open the original
        copies.append(c)
    before = word_pids()                                  # Word programs already open (the user's own): never touched
    script = os.path.join(work, "convert.ps1")
    with open(script, "w", encoding="utf-8-sig") as f: f.write(WORD_SCRIPT)
    env = dict(os.environ, PDFEDIT_IN="\n".join(copies), PDFEDIT_OUT="\n".join(o for _, o in pairs))
    res = {s: "Word did not convert it" for s, _ in pairs}
    try:
        proc = subprocess.Popen(POWERSHELL + [script], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
    except Exception as e:
        shutil.rmtree(work, ignore_errors=True)
        return {s: f"Word could not be started: {e}" for s, _ in pairs}
    lines = _q.Queue()
    threading.Thread(target=lambda: [lines.put(l) for l in iter(proc.stdout.readline, b"")] + [lines.put(None)],
                     daemon=True).start()
    pids, current, deadline, why = [], None, time.time() + WORD_START_LIMIT, None
    for src, _ in pairs: status(src, "Waiting for Microsoft Word\u2026")
    while True:
        try: raw = lines.get(timeout=0.5)
        except _q.Empty:
            if cancel is not None and cancel.is_set(): why = "cancelled"
            elif time.time() > deadline:
                why = ("Microsoft Word did not start. It may be showing a hidden message (first start, sign-in "
                       "or activation): open Word once yourself, close it, then try again") if current is None else \
                      ("Microsoft Word stopped responding. It may be waiting for a hidden message: open the "
                       "document in Word once to see what it asks, then try again")
            else: continue
            _kill(set(pids) | (word_pids() - before)); proc.kill(); break
        if raw is None: break                              # finished
        parts = raw.decode("utf-8", "replace").strip().split("\t")
        if parts[0] == "PID" and len(parts) > 1 and parts[1].isdigit(): pids.append(int(parts[1])); continue
        if len(parts) < 2 or not parts[1].isdigit() or int(parts[1]) >= len(pairs): continue
        src, out = pairs[int(parts[1])]
        if parts[0] == "START":
            current, deadline = src, time.time() + WORD_FILE_LIMIT
            status(src, "Converting with Microsoft Word\u2026")
        elif parts[0] == "OK" and os.path.exists(out): res[src] = None; status(src, "\u2714  Done")
        elif parts[0] == "ERR":
            msg = parts[2] if len(parts) > 2 else "error"
            res[src] = "it is password protected" if "password" in msg.lower() else msg
    if why:                                                # the file Word was on and the ones after it
        hit = False
        for src, _ in pairs:
            hit = hit or src == current or current is None
            if hit and res[src] is not None: res[src] = why
    try: proc.wait(timeout=10)
    except Exception: pass
    shutil.rmtree(work, ignore_errors=True)
    return res

def libreoffice_to_pdf(soffice, src, out):
    """Convert with LibreOffice (when Word isn't installed), using its own temporary profile."""
    import subprocess, tempfile, shutil, pathlib
    tmp = tempfile.mkdtemp(prefix="pdfedit_")
    try:
        profile = pathlib.Path(tmp, "profile").as_uri()
        subprocess.run([soffice, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf",
                        "--outdir", tmp, src], capture_output=True, timeout=300, creationflags=NO_WINDOW)
        made = os.path.join(tmp, os.path.splitext(os.path.basename(src))[0] + ".pdf")
        if not os.path.exists(made): return "LibreOffice could not convert it"
        shutil.move(made, out); return None
    except Exception as e:
        return f"LibreOffice: {e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def convert_files(files, report, out_dir, cancel=None):
    """Convert files to PDF in out_dir (a temporary folder). report(src, status, out_or_error) is called as it goes."""
    taken, word = set(), []
    plan = []
    for src in files:
        out = unique_pdf_path(os.path.join(out_dir, os.path.basename(src)), taken); taken.add(out.lower()); plan.append((src, out))
    for src, out in plan:
        ext = os.path.splitext(src)[1].lower()
        if ext in WORD_TYPES: word.append((src, out)); continue
        report(src, "busy", None)
        try:
            if ext in IMAGE_TYPES: image_to_pdf(src, out)
            elif ext in TEXT_TYPES: text_to_pdf(src, out)
            else: raise ValueError("this file type can't be converted")
            report(src, "done", out)
        except Exception as e:
            report(src, "error", str(e) or e.__class__.__name__)
    if word:
        for src, _ in word: report(src, "busy", None)
        if word_installed(): res = word_to_pdf(word, cancel, lambda src, text: report(src, "busy", text))
        elif libreoffice_path(): res = {s: libreoffice_to_pdf(libreoffice_path(), s, o) for s, o in word}
        else: res = {s: "needs Microsoft Word or LibreOffice installed" for s, _ in word}
        for src, out in word:
            if res.get(src) is None: report(src, "done", out)
            else: report(src, "error", res[src])

def combine_pdfs(entries):
    """Combine PDFs in order; returns the new PDF's bytes (not saved anywhere). entries: [(path, open, unlocked
    document)]. Each file gets a bookmark with its name; its own bookmarks are kept underneath."""
    doc, toc = pymupdf.open(), []
    for path, src in entries:
        start = len(doc) + 1
        doc.insert_pdf(src)
        toc.append([1, os.path.splitext(os.path.basename(path))[0], start])
        toc += [[lvl + 1, title, page + start - 1] for lvl, title, page, *_ in src.get_toc(simple=False)
                if 1 <= page <= len(src)]
    try: doc.set_toc(toc)
    except Exception:
        try: doc.set_toc([t for t in toc if t[0] == 1])   # odd bookmark levels in a source: file names only
        except Exception: pass
    drop_key(doc, doc.pdf_catalog(), "Info")
    data = doc.tobytes(garbage=3, deflate=True); doc.close()
    return data

# --- registering the right-click entries (current user only, no admin rights) ---
CONVERT_VERB, COMBINE_VERB = "PdfEdit.ConvertToPdf", "PdfEdit.Combine"

def _verb_keys():
    keys = [(rf"Software\Classes\SystemFileAssociations\{ext}\shell\{CONVERT_VERB}", "Convert to PDF", "--convert")
            for ext in CONVERT_TYPES]
    keys.append((rf"Software\Classes\SystemFileAssociations\.pdf\shell\{COMBINE_VERB}", "Combine PDF files", "--combine"))
    return keys

def _delete_tree(winreg, root, key):
    try:
        with winreg.OpenKey(root, key, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try: sub = winreg.EnumKey(k, 0)
                except OSError: break
                _delete_tree(winreg, root, key + "\\" + sub)
        winreg.DeleteKey(root, key)
    except OSError:
        pass

def set_context_menu(on):
    """Add (or remove) "Convert to PDF" and "Combine PDF files" in Explorer's right-click menu."""
    import winreg
    exe, _ = launcher_command()
    for key, label, flag in _verb_keys():
        _delete_tree(winreg, winreg.HKEY_CURRENT_USER, key)
        if not on: continue
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, "MUIVerb", 0, winreg.REG_SZ, label)
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, icon_value(exe))
            winreg.SetValueEx(k, "MultiSelectModel", 0, winreg.REG_SZ, "Player")      # up to 100 files at once
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key + r"\command", 0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, launcher_command(flag)[1])
    try:
        import ctypes; ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except Exception: pass

def context_menu_on():
    if sys.platform != "win32": return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _verb_keys()[-1][0] + r"\command") as k:
            return bool(winreg.QueryValueEx(k, "")[0])
    except OSError:
        return False

# ---------- several processor cores at once (Flatten, Shrink) ----------
# Pages and pictures are independent, so big jobs are split over several cores. Each worker process opens its
# own copy of the document from a temporary file. If that isn't possible, the work is done one at a time here.
MIN_PARALLEL_JOBS = 8                                     # fewer pages / pictures: starting workers isn't worth it

def worker_count():
    """Cores to use: all but one or two (so the PC stays responsive), at most 8 (memory). The Mac app works on
    one (its bundled Python can't start worker copies of this file)."""
    n = 1 if getattr(sys, "frozen", False) else os.cpu_count() or 1
    return max(1, min(8, n - 2 if n >= 6 else n - 1))

_WDOC = None
def _worker_open(path, password):
    global _WDOC
    _WDOC = pymupdf.open(path)
    if _WDOC.needs_pass: _WDOC.authenticate(password or "")

def _w_flatten(args):                                     # (page number, mode)
    return flatten_page(_WDOC[args[0]], args[1])

def _w_flatten_size(args):                                # (page number, dpi, quality)
    return flatten_page_jpeg(_WDOC[args[0]], args[1], args[2])

def _w_change(args, doc=None):                            # (xref, dpi, change): here too, with doc
    try: return changed_pixels(doc or _WDOC, *args)
    except Exception: return None                         # (a picture that can't be changed is left as it is)

class Workers:
    """Run many small jobs on several cores (each worker with its own copy of the document), or here, one at
    a time, when there are few jobs, one core, or the workers can't be started."""
    def __init__(self, doc, password=None, jobs=0, least=MIN_PARALLEL_JOBS):
        self.pool, self.tmp = None, None
        n = worker_count()
        if n < 2 or jobs < least: return
        try:
            import tempfile, concurrent.futures as cf, multiprocessing as mp
            fd, self.tmp = tempfile.mkstemp(prefix="pdfedit_work_", suffix=".pdf"); os.close(fd)
            kw = {"encryption": pymupdf.PDF_ENCRYPT_KEEP} if doc.metadata.get("encryption") else {}
            doc.save(self.tmp, garbage=0, no_new_id=True, **kw)      # garbage=0: same object numbers as here
            self.pool = cf.ProcessPoolExecutor(min(n, jobs), mp_context=mp.get_context("spawn"),
                                               initializer=_worker_open, initargs=(self.tmp, password))
        except Exception:
            self.close()

    def map(self, fn, local, items):
        """fn(item) for every item, in order: in the workers, or local(item) here if they aren't available."""
        items, done = list(items), 0
        if self.pool:
            try:
                for r in self.pool.map(fn, items, chunksize=1):
                    done += 1; yield r
                return
            except Exception:
                self.close()                              # workers failed: carry on one at a time
        for it in items[done:]: yield local(it)

    def close(self):
        if self.pool:
            try: self.pool.shutdown(wait=True, cancel_futures=True)
            except Exception: pass
            self.pool = None
        if self.tmp:
            try: os.remove(self.tmp)
            except OSError: pass
            self.tmp = None

    def __enter__(self): return self
    def __exit__(self, *a): self.close()

# ---------- Delete Page, Deskew ----------
def parse_pages(text, n, allow_all=False, verb="delete"):
    """'3', '3-7', '1, 4, 7-9' -> sorted page numbers (1-based), or raises ValueError with a readable reason.
    allow_all: every page may be chosen (not for deleting: a PDF needs at least one page)."""
    pages = set()
    for part in [p for p in re.split(r"[,;]", text.replace("\u2013", "-")) if p.strip()]:
        m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", part)
        if not m: raise ValueError(f"\u201c{part.strip()}\u201d isn't a page number or range")
        a = int(m.group(1)); b = int(m.group(2) or a)
        if a > b: a, b = b, a
        if a < 1 or b > n: raise ValueError(f"this PDF has pages 1 to {n}")
        pages.update(range(a, b + 1))
    if not pages: raise ValueError(f"enter the pages to {verb}")
    if len(pages) == n and not allow_all: raise ValueError("a PDF needs at least one page: you can't delete them all")
    return sorted(pages)

def page_runs(pages, dash="\u2013"):
    """[1, 4, 7, 8, 9] -> '1, 4, 7\u20139' (pages in order, 1-based)"""
    runs, start = [], pages[0]
    for a, b in zip(pages, pages[1:] + [None]):
        if b != a + 1: runs.append(str(start) if start == a else f"{start}{dash}{a}"); start = b
    return ", ".join(runs)

def describe_pages(pages):
    """[1, 4, 7, 8, 9] -> 'pages 1, 4, 7\u20139'"""
    return ("page " if len(pages) == 1 else "pages ") + page_runs(pages)

SKEW_MAX, SKEW_MIN = 8.0, 0.1          # degrees: larger tilts are left alone (probably on purpose), smaller ones don't matter

def detect_skew(page):
    """Tilt of a scanned page in degrees (positive: turned anticlockwise; 0.0: straight), or None if it isn't a scan,
    is blank, or no clear text lines were found. Text lines are level when the rows of the page are most
    sharply 'lines vs gaps', so small rotations are tried and the sharpest one wins."""
    from PIL import Image
    if not image_dpi(page)[1]: return None                  # only scanned pages (one picture covering the page)
    r = page.rect
    pix = page.get_pixmap(dpi=max(50, min(150, round(1100 / (max(r.width, r.height) / 72)))), alpha=False,
                          colorspace=pymupdf.csGRAY)
    im = Image.frombytes("L", (pix.width, pix.height), pix.samples).point(lambda v: 255 if v > 150 else 0)
    if im.getextrema()[0] == 255: return None                # blank page
    inv = im.point(lambda v: 255 - v)                        # ink white: rotating adds black (no ink) corners
    half = inv.resize((inv.width // 2, inv.height // 2), Image.BOX)   # the rough search: a quarter of the work
    def sharpness(angle, of=inv):
        rows = list(of.rotate(angle, resample=Image.BILINEAR).resize((1, of.height), Image.BOX).getdata())
        return sum((b - a) ** 2 for a, b in zip(rows, rows[1:]))
    best = max((a / 2 for a in range(int(-SKEW_MAX * 2), int(SKEW_MAX * 2) + 1)), key=lambda a: sharpness(a, half))
    fine = max((best + a / 20 for a in range(-10, 11)), key=sharpness)
    if abs(fine) < SKEW_MIN: return 0.0                      # already straight
    if sharpness(fine) < sharpness(0) * 1.02: return None    # no clear improvement: no real text lines
    return -fine

def _w_skew(i):
    return detect_skew(_WDOC[i])

def straighten_page(doc, page, skew):
    """Show the page rotated back by skew degrees around its centre. The scan itself isn't touched (no quality
    lost): the page's drawing instructions are wrapped in one rotation."""
    import math
    a = math.radians(-skew)                                  # turn back by the tilt (PDF: positive = anticlockwise)
    c, s = math.cos(a), math.sin(a)
    mb = page.mediabox; cx, cy = (mb.x0 + mb.x1) / 2, (mb.y0 + mb.y1) / 2
    head = b"q %.6f %.6f %.6f %.6f %.4f %.4f cm\n" % (c, s, -s, c, cx - cx * c + cy * s, cy - cx * s - cy * c)
    body = page.read_contents()
    xref = page.get_contents()[0] if page.get_contents() else doc.get_new_xref()
    if not page.get_contents(): doc.update_object(xref, "<<>>")
    doc.update_stream(xref, head + body + b"\nQ\n")
    doc.xref_set_key(page.xref, "Contents", f"{xref} 0 R")

def deskew_pages(doc, pages, progress=lambda text: None, password=None):
    """Straighten the scanned pages among pages (0-based). Returns (number straightened, number of scans)."""
    with Workers(doc, password, jobs=len(pages)) as w:
        skews = []
        for k, sk in enumerate(w.map(_w_skew, lambda i: detect_skew(doc[i]), pages), 1):
            skews.append(sk)
            if k % 3 == 1 or k == len(pages): progress(f"Checking page {k} / {len(pages)}\u2026")
    done = 0
    for i, sk in zip(pages, skews):
        if sk:
            straighten_page(doc, doc[i], sk); done += 1
    return done, sum(1 for sk in skews if sk is not None)

# ---------- Rotate Left / Right, Auto Rotate ----------
def text_turn(page):
    """Quarter turns (clockwise, 0/90/180/270) that make the page's real text read left to right, from the
    direction of its text lines (OCR text of a scan counts too). None if the page has too little text."""
    import math
    votes = {}
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            n = sum(len(sp["text"].strip()) for sp in l["spans"])
            if not n: continue
            v = pymupdf.Point(l["dir"]) * pymupdf.Matrix(page.rotation)   # direction as shown on screen
            a = round(math.degrees(math.atan2(v.y, v.x)) / 90) % 4 * 90      # 0 = left to right
            votes[a] = votes.get(a, 0) + n
    if sum(votes.values()) < 20: return None
    shown = max(votes, key=votes.get)
    return (360 - shown) % 360

UPRIGHT_SURE = 1.85     # ink above / below the letters' middle band needed to call a scan upright (or upside down):
                        # English pages score 2-10, Russian-only ones stay within 0.55-1.8 (so they are left alone)

def _profile_sharpness(vals):
    return sum((b - a) ** 2 for a, b in zip(vals, vals[1:]))

UPRIGHT_SOLID = 7        # px (at the ~120 dpi Auto Rotate looks at): ink solid this wide is a filled area, not text
UPRIGHT_STRIPS = 4       # when the whole page is unclear: its lines are measured in this many columns side by side

def _upright_score(ink, columns=False):
    """> 1 if the text lines in ink ('L', 255 = ink, lines running across) are upright: in Latin text the
    parts sticking up (b d h k l t, capitals) carry much more ink than the parts hanging down (g j p q y).
    columns: if the whole width is unclear (columns whose lines don't line up), measure the lines column by column
    (only once the lines are known to run across: on sideways text, columns would find 'lines' that aren't)."""
    from PIL import Image
    def ends(part):                                        # ink above and below the lines' middle band
        rows = [v * part.width / 255 for v in part.resize((1, part.height), Image.BOX).getdata()]
        above = below = 0.0
        y, H = 0, len(rows)
        floor = max(rows) * 0.02 if rows else 0
        while y < H:
            if rows[y] <= floor: y += 1; continue
            s = y
            while y < H and rows[y] > floor: y += 1
            line = rows[s:y]
            if len(line) < 6: continue
            top = max(line)
            core = [i for i, v in enumerate(line) if v >= 0.5 * top]
            above += sum(line[:core[0]]); below += sum(line[core[-1] + 1:])
        return above, below
    above, below = ends(ink)
    score = (above + 1) / (below + 1)
    if columns and 1 / UPRIGHT_SURE < score < UPRIGHT_SURE:
        W = ink.width
        parts = [ends(ink.crop((k * W // UPRIGHT_STRIPS, 0, (k + 1) * W // UPRIGHT_STRIPS, ink.height)))
                 for k in range(UPRIGHT_STRIPS)]
        score = (sum(a for a, _ in parts) + 1) / (sum(b for _, b in parts) + 1)
    return score

def picture_turn(page):
    """Quarter turns (clockwise) that make a scanned page upright, from its picture. None if no clear
    text lines are found (blank page, photo, drawing)."""
    from PIL import Image, ImageChops, ImageFilter
    r = page.rect
    pix = page.get_pixmap(dpi=max(40, min(150, round(1400 / (max(r.width, r.height) / 72)))), alpha=False,
                          colorspace=pymupdf.csGRAY)
    g = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    hist = g.histogram(); total = sum(hist)
    if not total: return None
    thr = _otsu(hist)[0]                                   # the grey level that best splits ink from paper
    ink = g.point(lambda v: 255 if v <= thr else 0)
    share = sum(ink.histogram()[255:]) / total
    if share < 0.002 or share > 0.4: return None           # blank, or a photo / dark page
    # filled areas (coloured bars, charts, photos) are left out: only text lines count (found at half size: quick)
    solid = ink.reduce(2).point(lambda v: 255 if v >= 250 else 0)
    for _ in range(UPRIGHT_SOLID // 4): solid = solid.filter(ImageFilter.MinFilter(3))
    for _ in range(UPRIGHT_SOLID // 4 + 2): solid = solid.filter(ImageFilter.MaxFilter(3))
    ink = ImageChops.subtract(ink, solid.resize(ink.size, Image.NEAREST))
    # which way do the text lines run? Small tilts (a slightly crooked scan) are tried, as Deskew does
    small = ink.resize((max(1, ink.width // 2), max(1, ink.height // 2)), Image.BOX)
    def sharp(img, rows):
        prof = img.resize((1, img.height) if rows else (img.width, 1), Image.BOX).getdata()
        return _profile_sharpness(list(prof)) / max(1, len(prof))
    hs, ha = max((sharp(small.rotate(a / 2, resample=Image.BILINEAR), True), a / 2) for a in range(-12, 13))
    vs, va = max((sharp(small.rotate(a / 2, resample=Image.BILINEAR), False), a / 2) for a in range(-12, 13))
    if max(hs, vs) >= 2 * max(1e-9, min(hs, vs)):          # the text lines clearly run one way
        if hs > vs:
            s = _upright_score(ink.rotate(ha, resample=Image.BILINEAR), True); turns = (0, 180)
        else:
            s = _upright_score(ink.rotate(va, resample=Image.BILINEAR).rotate(-90, expand=True), True); turns = (90, 270)
        if s >= UPRIGHT_SURE: return turns[0]
        if s <= 1 / UPRIGHT_SURE: return turns[1]
        return None
    # still unclear (aligned columns, tables): try all four ways and accept only a clear winner
    scores = {t: _upright_score(ink.rotate(-t, expand=True) if t else ink) for t in (0, 90, 180, 270)}
    best = sorted(scores, key=scores.get, reverse=True)
    if 2 <= scores[best[0]] < 20 and scores[best[0]] >= 2 * scores[best[1]]:
        return best[0]
    return None

def needed_turn(page):
    """Clockwise quarter turns that make the page upright: from its text, or for scans from the picture.
    None if it can't tell."""
    t = text_turn(page)
    return t if t is not None else picture_turn(page)

def _w_turn(i):
    return needed_turn(_WDOC[i])

def auto_rotate_pages(doc, pages, progress=lambda text: None, password=None):
    """Turn the pages (0-based) that are sideways or upside down. Returns (turned, checked, unsure)."""
    with Workers(doc, password, jobs=len(pages)) as w:
        turns = []
        for k, t in enumerate(w.map(_w_turn, lambda i: needed_turn(doc[i]), pages), 1):
            turns.append(t)
            if k % 3 == 1 or k == len(pages): progress(f"Checking page {k} / {len(pages)}\u2026")
    turned = 0
    for i, t in zip(pages, turns):
        if t:
            doc[i].set_rotation((doc[i].rotation + t) % 360); turned += 1
    return turned, len(pages), sum(1 for t in turns if t is None)

# ---------- Convert to Greyscale / Convert to B/W ----------
BW_TEXT, BW_STROKE, BW_FILL = 0.85, 0.85, 0.5   # greys darker than these become black (text, lines, filled areas)

_TOKEN = re.compile(rb"""
    (?P<str>\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\))      # (string), one level of nesting
  | (?P<hex><[0-9A-Fa-f\s]*>)                                 # <hex string>
  | (?P<dict><<|>>)
  | (?P<arr>[\[\]])
  | (?P<name>/[^\s/\[\]()<>{}%]*)
  | (?P<num>[+-]?(?:\d+\.?\d*|\.\d+))(?![^\s/\[\]()<>{}%])
  | (?P<op>[A-Za-z'"*][A-Za-z0-9'"*]*)
  | (?P<com>%[^\r\n]*)
  | (?P<ws>\s+)
  | (?P<other>.)
""", re.S | re.X)

def _bw_stream(data, form=False):
    """Rewrite a greyscale content stream so text and lines are black or white, and filled areas black or
    white by darkness. The colour that text uses is set inside each text object, so text stays readable
    whatever colour was chosen before it. Inline images are copied untouched."""
    out, i, n = [], 0, len(data)
    nums = []                                              # (start, end, value) of the numbers before an op
    fill, stroke, known = 0.0, 0.0, not form               # PDF starts with black (a form inherits: unknown)
    stack = []
    def bw(v, limit): return b"0" if v < limit else b"1"
    while i < n:
        m = _TOKEN.match(data, i)
        if not m: out.append(data[i:i + 1]); i += 1; continue
        kind, tok = m.lastgroup, m.group()
        if kind == "num":
            nums.append((len(out), float(tok))); out.append(tok); i = m.end(); continue
        if kind == "op":
            if tok in (b"g", b"sc", b"scn") and len(nums) >= 1 and (tok == b"g" or len(nums) == 1):
                pos, v = nums[-1]; fill, known = v, True
                out[pos] = bw(v, BW_TEXT if stack and stack[-1] == "BT" else BW_FILL)
            elif tok in (b"G", b"SC", b"SCN") and len(nums) >= 1 and (tok == b"G" or len(nums) == 1):
                pos, v = nums[-1]; stroke = v; out[pos] = bw(v, BW_STROKE)
            elif tok == b"q":
                stack.append(("q", fill, stroke, known))
            elif tok == b"Q":
                while stack and stack[-1] == "BT": stack.pop()
                if stack: _, fill, stroke, known = stack.pop()
            elif tok == b"BT":
                stack.append("BT")
                out.append(tok)
                if known: out.append(b" " + bw(fill, BW_TEXT) + b" g")     # text: black unless very light
                nums = []; i = m.end(); continue
            elif tok == b"ET":
                if stack and stack[-1] == "BT": stack.pop()
                out.append(tok)
                if known: out.append(b" " + bw(fill, BW_FILL) + b" g")     # back to the colour for areas
                nums = []; i = m.end(); continue
            elif tok == b"ID":                              # inline image: binary data up to EI
                end = re.compile(rb"\sEI(?=\s|$)").search(data, m.end())
                stop = end.end() if end else n
                out.append(data[i:stop]); i = stop; nums = []; continue
            nums = []
        elif kind not in ("ws", "com"):
            nums = []
        out.append(tok); i = m.end()
    return b"".join(out)

def _otsu(hist):
    """Otsu: the grey level that best splits dark from light, and how clearly (0..1)."""
    total = sum(hist)
    if not total: return 128, 0.0
    sum_all = sum(i * h for i, h in enumerate(hist)); wb = sb = 0; best, thr = -1, 128
    mean = sum_all / total; var_all = sum(h * (i - mean) ** 2 for i, h in enumerate(hist)) / total
    for t in range(256):
        wb += hist[t]
        if not wb or wb == total: continue
        sb += t * hist[t]; mb = sb / wb; mf = (sum_all - sb) / (total - wb)
        var = wb * (total - wb) * (mb - mf) ** 2
        if var > best: best, thr = var, t
    return thr, (best / total / total) / var_all if var_all else 1.0

BW_DPI = 300           # pictures of text are made black and white at (at least) this resolution: smooth letters
BW_FAINT = 64          # light text (grey on white): this much darker than the paper next to it, it turns black too
BW_NEAR = 16           # ... "next to it": within this many dots (at BW_DPI about 1.4 mm, a little more than a stroke)
BW_TOWARDS = 0.7       # ... where between that ink and the paper the cut is (0: the ink, 1: the paper)
BW_PHOTO = 0.15        # a picture with more than this share of in-between greys (also with its light evened out) is
                       # a photo: fine dots; pictures of text on paper have few (photos at least about 0.27)
BW_BLOCK = 16          # in a photo, text is found in squares of this many dots: few in-between greys, dark and light

def _mid_tones(im):
    """The share of in-between greys (neither ink-dark nor paper-light) of a greyscale picture."""
    h = im.histogram()
    return sum(h[50:206]) / (sum(h) or 1)

def _photo_bw(im):
    """A photo in black and white: fine dots (Floyd-Steinberg) with its tones spread first, and the text in it (on
    plain dark or light, BW_BLOCK squares) cut cleanly so letters stay crisp."""
    from PIL import Image, ImageChops, ImageOps
    spread = ImageOps.autocontrast(im, cutoff=0.5).point(lambda v: 0 if v < 24 else 255 if v > 231 else v)
    dots = spread.convert("1").convert("L")            # (near white / black: plain white / black, no stray dots)
    cut = im.point(lambda v: 255 if v > 127 else 0)
    def squares(lo, hi, test):                         # per square: is the share of its dots in lo..hi right?
        share = im.point(lambda v: 255 if lo <= v <= hi else 0).reduce(BW_BLOCK)
        return share.point(lambda v: 255 if test(v) else 0)
    text = ImageChops.multiply(ImageChops.multiply(squares(50, 205, lambda v: v < 51),     # under a fifth in-between,
                                                   squares(0, 59, lambda v: v >= 8)),      # some dark
                               squares(196, 255, lambda v: v >= 8))                        # and some light
    return Image.composite(cut, dots, text.resize(im.size, Image.NEAREST))

def _strokes(mask):
    """The marks of mask (0 / 255) that are strokes, not grains of the paper or a photo's noise: at least 8 of the 25
    dots round each are marked (a stroke at 300 dpi is 2 dots wide or more)."""
    from PIL import ImageChops, ImageFilter
    return ImageChops.multiply(mask, mask.filter(ImageFilter.BoxBlur(2)).point(lambda v: 255 if v >= 77 else 0))

def _faint_ink(im):
    """Where light ink is (grey text, thin pale lines): dots darker than the cut between the darkest ink and the
    paper near them (BW_TOWARDS the paper, as for the whole picture: soft edges stay with the letters), where
    those two differ by at least BW_FAINT. 255 there, 0 elsewhere. Judged against the paper next to each letter,
    so pale text next to black text keeps its whole strokes."""
    from PIL import Image, ImageChops, ImageFilter
    def near(f):                                       # the darkest / lightest within BW_NEAR (worked at half size)
        out = im.filter(f(3)).reduce(2)
        for _ in range(BW_NEAR // 2 - 1): out = out.filter(f(3))
        return out.filter(ImageFilter.GaussianBlur(1)).resize(im.size, Image.BILINEAR)
    ink, paper = near(ImageFilter.MinFilter), near(ImageFilter.MaxFilter)
    darker = ImageChops.subtract(Image.blend(ink, paper, BW_TOWARDS), im).point(lambda v: 255 if v > 0 else 0)
    clear = ImageChops.subtract(paper, ink).point(lambda v: 255 if v >= BW_FAINT else 0)
    return _strokes(ImageChops.multiply(darker, clear))

def _bw_image(doc, xref, dpi=0):
    """Turn a greyscale picture black and white: scans and other pictures made of ink and paper (photographed
    ones too: their paper cleaned first, as Clean Background) get a crisp threshold (like a photocopy); photos get
    fine dots so they stay recognisable. dpi: the picture's
    resolution on the page. A low-resolution picture of text is first enlarged smoothly to BW_DPI, so the
    letters keep their smooth shapes and weight instead of turning into jagged steps. Light text keeps its
    whole strokes next to dark text (_faint_ink)."""
    from PIL import Image, ImageChops
    if doc.xref_get_key(xref, "ImageMask")[1] == "true": return
    pix = pymupdf.Pixmap(doc, xref)
    if pix.alpha: pix = pymupdf.Pixmap(pix, 0)
    if pix.n != 1: pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
    im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    thr, sep = _otsu(im.histogram())
    flat = even_light(im, paper_tone(im))
    photo = min(_mid_tones(im), _mid_tones(flat)) > BW_PHOTO   # (a photographed page: few once its light is even)
    if not photo:                                           # ink and paper: the paper cleaned first (white, no grain
        im = _clean_scan(im, dpi or 300)                    # or specks to turn black; light stamps kept whole)
        thr, sep = _otsu(im.histogram())
    if not photo and sep < 0.75:                            # a photo of a page or signature (uneven light)?
        thr2, sep2 = _otsu(flat.histogram())
        if sep2 >= 0.75: im, thr, sep = flat, thr2, sep2    # then ink and paper, with the light evened out
    f = min(4.0, BW_DPI / dpi) if dpi else 1.0              # (fine dots, smooth letters)
    if f > 1.15 and im.width * im.height * f * f <= 60e6:
        im = im.resize((round(im.width * f), round(im.height * f)), Image.LANCZOS)
    if photo or sep < 0.75:                                 # a photo: fine dots, its text cut cleanly
        bw = _photo_bw(im)
    else:                                                   # two clear groups: ink and paper
        # the cut a little towards the paper, so soft letter edges stay with the letters (same weight)
        cut = thr + (255 - thr) * 0.12
        bw = ImageChops.subtract(im.point(lambda v: 255 if v > cut else 0), _faint_ink(im))   # (light text too)
    _set_image_pixels(doc, xref, bw, False, True)

def convert_colours(doc, pages, mode, progress=lambda text: None):
    """mode 'gray': text, drawings and pictures to shades of grey. 'bw': then text and lines to black,
    filled areas to black or white, pictures to black and white. pages: 0-based."""
    for k, i in enumerate(pages, 1):
        page = doc[i]
        before = [(im[2], im[3], im[8]) for im in page.get_images(full=True)]
        page.recolor(1)                                     # (pictures shared with other pages get their own copy)
        # the converted pictures come out uncompressed: compress them again, JPEG ones as JPEG (smaller)
        from PIL import Image
        after = page.get_images(full=True)
        for k2, im in enumerate(after if mode == "gray" else []):   # (B/W replaces the pictures below anyway)
            if im[8]: continue                              # already compressed (not converted)
            old = before[k2] if k2 < len(before) and before[k2][:2] == (im[2], im[3]) else None
            jpeg = bool(old and old[2] in ("DCTDecode", "JPXDecode"))
            try:
                pix = pymupdf.Pixmap(doc, im[0])
                if pix.alpha: pix = pymupdf.Pixmap(pix, 0)
                if pix.n != 1: pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
                _set_image_pixels(doc, im[0], Image.frombytes("L", (pix.width, pix.height), pix.samples), jpeg, False,
                                  quality=82)                # about what scanners use: no visible loss
            except Exception:
                pass
        if mode == "bw":
            for xref in page.get_contents():
                doc.update_stream(xref, _bw_stream(page.parent.xref_stream(xref)))
            for xref, *_ in page.get_xobjects():
                if doc.xref_get_key(xref, "Subtype")[1] == "/Form":
                    doc.update_stream(xref, _bw_stream(doc.xref_stream(xref), form=True))
            for im in page.get_images(full=True):
                try:
                    plan = picture_plan(doc, page, im[0])
                    if plan: _bw_image(doc, *plan)
                except Exception:
                    pass
        if k % 3 == 1 or k == len(pages): progress(f"Page {k} / {len(pages)}\u2026")

# ---------- Clean Background: scanned paper to pure white, specks removed ----------
CLEAN_WHITE = 0.88      # after evening out the paper: lighter than this (of white) becomes pure white
CLEAN_SPECK = 0.04      # a mark with less than this share of marked pixels around it (2 mm) is a lone speck
CLEAN_ALONE = 0.006     # ... or with less than this around it in 6 mm: nothing else near (a bigger dot on empty paper)
CLEAN_SCAN = 0.5        # a picture covering at least this share of the page counts as the scan
CLEAN_FAINT = 0.15      # a faint grey mark (touching no dark ink) with less than this share of marks around is removed
CLEAN_MARGIN = 0.10     # the outer tenth of the page on each side: where scanner shadows lie
CLEAN_EDGE = 0.78       # there, grey lighter than this (of white) and away from ink becomes white
CLEAN_INK = 150         # darker than this is ink: kept, and faint marks touching it
CLEAN_LIGHT = 200       # ... and lighter marks up to this, when crisp (light grey print, not a soft shadow)
CLEAN_STREAK = 200      # a faint streak: marked along this much (of 255) of 1 cm in a row (nearly unbroken)
CLEAN_CRISP = 18        # a mark this much darker than the paper just round it (about 0.2 mm) is crisp: print
CLEAN_COLOUR = 28       # a pixel whose colours differ more than this (0-255) is coloured ink: kept as it is
CLEAN_NOISE = 0.05      # ... unless it is mixed colour noise filling this share of 1.5 cm of a row or column (a scanner line)

def _clean_scan(im, dpi=300):
    """Yellowish or grey scanned paper to pure white, uneven lighting evened out, small specks removed.
    Ink, lines, stamps, logos and colours stay (colours are only freed of the paper's tint). dpi: the scan's
    resolution (sets how big 'around a speck' is)."""
    from PIL import Image, ImageChops, ImageFilter
    w, h = im.size
    # the paper colour, worked out on a small copy (about 2 cm per step): ink and logos taken away (the
    # lightest colour around wins), smoothed; never darker than the page's usual paper, so a coloured logo
    # or stamp is not mistaken for paper and faded
    s = min(1.0, 120 / max(w, h))
    small = im.resize((max(1, round(w * s)), max(1, round(h * s))), Image.BOX)
    bg = small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MedianFilter(5))
    paper = [255 - hist_at(band.histogram()[::-1], 0.5) for band in bg.split()]   # (half the page at least this light)
    floor = Image.new(bg.mode, bg.size, tuple(round(v * 0.9) for v in paper) if len(paper) > 1 else round(paper[0] * 0.9))
    bg = ImageChops.lighter(bg, floor).filter(ImageFilter.GaussianBlur(2)).resize((w, h), Image.BILINEAR)
    bands = [even_light(a, b) for a, b in zip(im.split(), bg.split())]
    out = Image.merge(im.mode, bands) if len(bands) > 1 else bands[0]
    lum = out.convert("L")
    if len(bands) > 1:                                      # how coloured each pixel is (0 = grey)
        grey = _spread(out).point(lambda v: 255 if v < CLEAN_COLOUR else 0)
    else:
        grey = Image.new("L", out.size, 255)
    cut = round(255 * CLEAN_WHITE)
    white = Image.new(out.mode, out.size, (255,) * len(bands) if len(bands) > 1 else 255)
    # near-white and grey (paper and its faint noise): white. Coloured ink, however light, stays.
    near = ImageChops.darker(lum.point(lambda v: 255 if v >= cut else 0), grey)
    # lone specks: marks with almost no marks around them (about 2 mm): the dot of an i has its letter and
    # neighbours close by, a speck doesn't (and a stamp or logo is never alone like that)
    dark = lum.point(lambda v: 255 if v < cut else 0)
    r = max(2, round(12 * dpi / 300))
    # table and form lines don't count as 'marks around': a dot next to a line is still a lone speck
    L = max(8, round(59 * dpi / 300))                       # (a line: marked along 1 cm in a row - longer than
                                                             #  any letter, so letters always keep their strokes)
    t = max(2, round(6 * dpi / 300))                        # (a line is thin: about 1 mm across at most)
    def along(mask, box, fill):
        """Thin lines in mask running this way: marked along at least fill of 1 cm, and thin across (a solid
        area, like the grey inside a logo, is not a line), with their ends."""
        across = (0, t) if box[0] else (t, 0)
        core = ImageChops.darker(mask.filter(ImageFilter.BoxBlur(box)).point(lambda v: 255 if v > fill else 0),
                                 mask.filter(ImageFilter.BoxBlur(across)).point(lambda v: 255 if v < 160 else 0))
        return core.filter(ImageFilter.BoxBlur(box)).point(lambda v: 255 if v else 0)
    def grow(m, box):                                       # a line continued where its ink goes on in its own
        for _ in range(max(3, round(8 * dpi / 300))):       # direction (a rounded corner, a bend); a dot sticking
            m = ImageChops.darker(m.filter(ImageFilter.BoxBlur(box)).point(lambda v: 255 if v else 0), dark)
        return m                                            # out from its side is not part of it
    lines = ImageChops.lighter(grow(along(dark, (L, 0), 230), (1, 0)), grow(along(dark, (0, L), 230), (0, 1)))
    lines = _grow(lines, 2)
    others = ImageChops.subtract(dark, lines)
    lone = others.filter(ImageFilter.BoxBlur(r)).point(lambda v: 255 if v < 255 * CLEAN_SPECK else 0)
    ra = max(6, round(70 * dpi / 300))                      # (about 6 mm around: a colon or full stop always has
    alone = others.filter(ImageFilter.BoxBlur(ra)).point(lambda v: 255 if v < 255 * CLEAN_ALONE else 0)   # text there)
    lone = ImageChops.lighter(lone, alone)
    lone = ImageChops.subtract(lone, lines)                 # (the lines themselves stay)
    # a speck is round: a dash, hyphen or bar on its own (like '-' in an empty table cell) is long and stays
    k = max(2, round(6 * dpi / 300))                        # (marked along 1 mm in a row: long)
    long_ = ImageChops.lighter(dark.filter(ImageFilter.BoxBlur((k, 0))), dark.filter(ImageFilter.BoxBlur((0, k))))
    long_ = _grow(long_.point(lambda v: 255 if v > 205 else 0), k + 1)
    lone = ImageChops.subtract(lone, long_)
    # a speck lies on paper: around it mostly white (on a coloured or dark area, like white text on a green
    # band, the little gaps between letters are not specks)
    on_paper = lum.point(lambda v: 255 if v >= cut else 0).filter(ImageFilter.BoxBlur(r)).point(
        lambda v: 255 if v > 255 * 0.6 else 0)
    specks = ImageChops.darker(ImageChops.darker(dark, lone), on_paper)
    rest = ImageChops.subtract(ImageChops.subtract(dark, lines), long_)   # a speck goes as a whole: the rest of
    for _ in range(k):                                                    # its mark too (up to about 1 mm)
        specks = ImageChops.darker(_grow(specks, 1), rest)
    specks = _grow(specks, 1)
    # light printed text (a grey footer, small print) is crisp: its strokes stand out sharply from the paper right
    # next to them, where smudges, shadows and the paper's tone are soft. Ink: dark, or lighter (to CLEAN_LIGHT)
    # and crisp.
    soft = lum.filter(ImageFilter.GaussianBlur(max(1, 2 * dpi / 300)))
    crisp = ImageChops.subtract(soft, lum).point(lambda v: 255 if v > CLEAN_CRISP else 0)
    if dpi >= 250: crisp = _strokes(crisp)                  # (a grain of a photo's noise is crisp too)
    crisp = _grow(crisp, 2)
    core = ImageChops.lighter(lum.point(lambda v: 255 if v < CLEAN_INK else 0),
                              ImageChops.darker(lum.point(lambda v: 255 if v < CLEAN_LIGHT else 0), crisp))
    ink = _grow(core, 2)
    # faint grey streaks: long, light, nearly unbroken lines that touch no ink - the shadow of the paper's edge,
    # folds, scanner glass marks (a row of light letters has gaps, so it is no streak)
    faint = ImageChops.subtract(ImageChops.darker(lum.point(lambda v: 255 if CLEAN_INK <= v < cut else 0), grey), ink)
    streaks = ImageChops.darker(ImageChops.lighter(along(faint, (L, 0), CLEAN_STREAK), along(faint, (0, L), CLEAN_STREAK)), faint)
    # and short faint marks on their own (pieces of such streaks, smudges): faint, grey, soft, with little around
    rf = max(4, round(24 * dpi / 300))                      # (about 4 mm around: pieces of a fold line too)
    sparse = others.filter(ImageFilter.BoxBlur(rf)).point(lambda v: 255 if v < 255 * CLEAN_FAINT else 0)
    streaks = ImageChops.lighter(streaks, ImageChops.subtract(ImageChops.darker(faint, sparse), crisp))
    streaks = ImageChops.subtract(_grow(streaks, 1), ink)
    # grey with no ink core near it (rough or mottled paper, its grain, a photo's noise, the soft shadow of a curled
    # page): paper too. Print, however light, has one; lines stay.
    pale = ImageChops.subtract(ImageChops.subtract(ImageChops.darker(lum.point(lambda v: 255 if CLEAN_INK <= v < cut else 0), grey), ink), lines)
    # the outer margin (scanner shadows along the paper's edges): light grey away from ink becomes white too
    edge = Image.new("L", out.size, 255)
    mx, my = round(w * CLEAN_MARGIN), round(h * CLEAN_MARGIN)
    edge.paste(0, (mx, my, w - mx, h - my))
    far = ImageChops.subtract(lum.point(lambda v: 255 if v >= round(255 * CLEAN_EDGE) else 0),
                              _grow(core, r))
    shade = ImageChops.subtract(ImageChops.darker(ImageChops.darker(far, grey), edge), crisp)
    out.paste(white, mask=near); out.paste(white, mask=specks); out.paste(white, mask=streaks); out.paste(white, mask=shade)
    out.paste(white, mask=pale)
    if len(bands) > 1:
        # a scanner line of colour noise: a long band of light speckles of mixed colours, away from any ink (coloured
        # ink, however light, is one colour all over and stays coloured when blurred; a pale sky or highlighter
        # too): paper. Found where such speckles fill a long run of a row or column; there every light coloured
        # pixel away from ink goes.
        light = ImageChops.subtract(ImageChops.subtract(lum.point(lambda v: 255 if v >= CLEAN_LIGHT else 0), grey),
                                    _grow(core, max(2, round(24 * dpi / 300))))   # (2 mm round real ink)
        mixed = ImageChops.darker(light, _spread(out.filter(ImageFilter.BoxBlur(max(1, round(2 * dpi / 300))))).point(
            lambda v: 255 if v <= CLEAN_COLOUR // 2 else 0))
        run = max(8, round(177 * dpi / 300))                # (1.5 cm)
        band = ImageChops.lighter(*(mixed.filter(ImageFilter.BoxBlur(b)).point(lambda v: 255 if v > 255 * CLEAN_NOISE else 0)
                                    for b in ((run, 0), (0, run))))
        out.paste(white, mask=ImageChops.darker(_grow(band, 2), light))
    return out

def _spread(im):
    """How coloured each pixel of an RGB picture is: its lightest colour less its darkest (0 = grey), as L."""
    from PIL import ImageChops
    b = im.split()
    return ImageChops.subtract(ImageChops.lighter(ImageChops.lighter(b[0], b[1]), b[2]), ImageChops.darker(ImageChops.darker(b[0], b[1]), b[2]))

HEAVY_JOBS = 3                                            # pictures for heavy changes (Clean Background) on several cores
HEAVY_PIXELS = 30_000_000                                 # or 2 pictures this big together (two sharp photos of pages)

def change_page_pictures(doc, pages, min_share, change, quality, progress, store=None):
    """change(picture, dpi) -> new picture, for every picture covering at least min_share of its page, on these
    pages (a picture shared with other pages gets its own copy first), on several cores when change can be sent
    to them (a module function, not a closure). store(doc, xref, (what change gave, stored as JPEG)) -> True if
    stored, in place of keeping the new pixels. Returns the pages with no such picture (or none stored)."""
    import pickle
    todo, pixels = [], 0                                   # (page, xref, dpi); their pixels together
    for i in pages:
        page, area = doc[i], abs(doc[i].rect)
        for im in page.get_images(full=True):
            try:
                rects = page.get_image_rects(im[0])
                if not rects or max(abs(r & unturned(page)) for r in rects) < min_share * area: continue
                got = picture_plan(doc, page, im[0])
                if got: todo.append((i, *got)); pixels += im[2] * im[3]
            except Exception:
                continue
    try: pickle.dumps(change); jobs = len(todo)
    except Exception: jobs = 0
    done, at = set(), {i: k for k, i in enumerate(pages, 1)}
    with Workers(doc, jobs=jobs, least=2 if pixels >= HEAVY_PIXELS else HEAVY_JOBS) as w:
        for (i, x, _), got in zip(todo, w.map(_w_change, lambda a: _w_change(a, doc), [(x, dpi, change) for _, x, dpi in todo])):
            if got and (store(doc, x, got) if store else _set_image_pixels(doc, x, *got, False, quality=quality) or True):
                done.add(i)
            progress(f"Page {at[i]} / {len(pages)}\u2026")
    return [i for i in pages if i not in done]

def preview_copy(doc, i, xref, zoom):
    """A one-page copy of page i, to show a change on quickly: its pictures that are bigger than they show at zoom
    are made that size. Returns (the copy, as bytes; its xref of picture xref, or None; zoom)."""
    from PIL import Image
    tmp = pymupdf.open(); tmp.insert_pdf(doc, from_page=i, to_page=i)
    page = tmp[0]
    olds, news = doc[i].get_images(full=True), page.get_images(full=True)
    x = next((n[0] for o, n in zip(olds, news) if o[0] == xref and o[7] == n[7]), None)   # (copied in the same order)
    for im in news:
        try:
            rects = page.get_image_rects(im[0])
            need = max((max(r.width, r.height) for r in rects), default=0) * zoom
            if not need or max(im[2], im[3]) <= need * 1.25: continue
            got = picture_pixels(tmp, im[0])
            if not got: continue
            pic, _, jpeg = got; f = need / max(pic.size)
            _set_image_pixels(tmp, im[0], pic.resize((max(1, round(pic.width * f)), max(1, round(pic.height * f))),
                                                     Image.LANCZOS), jpeg, False, quality=90)
        except Exception:
            continue                                      # (shown as it is)
    return tmp.tobytes(), x, zoom

def change_picture(doc, page, xref, change, quality):
    """change(picture, dpi) -> new picture (RGB or L) for one picture of this page (a picture shared with other
    pages gets its own copy first: they keep theirs). Returns False for pictures that can't be changed."""
    plan = picture_plan(doc, page, xref)
    got = plan and changed_pixels(doc, *plan, change)
    if not got: return False
    _set_image_pixels(doc, plan[0], *got, False, quality=quality)
    return True

def picture_plan(doc, page, xref):
    """A picture of this page to change: (its xref, a copy of its own if other pages share it; its dpi there),
    or None for a mask."""
    if doc.xref_get_key(xref, "ImageMask")[1] == "true": return None
    rects = page.get_image_rects(xref)
    xref = _private_image(doc, page, xref)
    size = max(int(doc.xref_get_key(xref, k)[1] or 0) for k in ("Width", "Height"))
    inch = max((max(q.width, q.height) for q in rects), default=0) / 72 / paper_scale(page)
    return xref, size / inch if inch else 300

def changed_pixels(doc, xref, dpi, change):
    """(change(picture, dpi), stored as JPEG) for one picture, or None if its pixels can't be read."""
    got = picture_pixels(doc, xref)
    return got and (change(got[0], dpi), got[2])

def picture_pixels(doc, xref):
    """A picture's pixels: (Pillow image, RGB or L; its transparency, L, or None; stored as JPEG), or None."""
    from PIL import Image
    pix = pymupdf.Pixmap(doc, xref)
    alpha = Image.frombytes("L", (pix.width, pix.height), bytes(pix.samples[pix.n - 1::pix.n])) if pix.alpha else None
    if pix.alpha: pix = pymupdf.Pixmap(pix, 0)
    if pix.colorspace is None: return None                # (a mask: no colours of its own)
    if pix.n != 1 and pix.colorspace and pix.colorspace.n != 3: pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    if pix.n not in (1, 3): return None
    im = Image.frombytes("L" if pix.n == 1 else "RGB", (pix.width, pix.height), pix.samples)
    kind, sm = doc.xref_get_key(xref, "SMask")
    if not alpha and kind == "xref":                      # (Pixmap leaves out a separate mask)
        m = pymupdf.Pixmap(doc, int(sm.split()[0]))
        alpha = Image.frombytes("L", (m.width, m.height), m.samples) if m.n == 1 else None
        if alpha and alpha.size != im.size: alpha = alpha.resize(im.size, Image.LANCZOS)
    return im, alpha, doc.xref_get_key(xref, "Filter")[1] in ("/DCTDecode", "/JPXDecode")

def picture_corners(page, pic):
    """A drawing of a picture's corners on the page as shown (turned with it): top-left, top-right, bottom-right,
    bottom-left of the picture itself, so a turned picture has turned corners."""
    T = pic["transform"] * page.rotation_matrix
    return [tuple(pymupdf.Point(u, v) * T) for u, v in ((0, 0), (1, 0), (1, 1), (0, 1))]

def shown_picture(im, quad):
    """Picture im (Pillow) turned, mirrored and stretched as quad (its corners top-left, top-right, bottom-right,
    bottom-left where they show) shows it, at its own resolution: quarter turns and mirrors exactly (the pixels
    kept), other angles smoothly with see-through corners."""
    from PIL import Image
    (x0, y0), (x1, y1), _, (x3, y3) = quad
    ux, uy, vx, vy = x1 - x0, y1 - y0, x3 - x0, y3 - y0
    u, v = math.hypot(ux, uy), math.hypot(vx, vy)
    if min(abs(ux), abs(uy)) < 1e-3 * u and min(abs(vx), abs(vy)) < 1e-3 * v:    # (upright, or a quarter turn)
        if abs(uy) > abs(ux): im, (ux, uy, vx, vy) = im.transpose(Image.TRANSPOSE), (vx, vy, ux, uy)
        if ux < 0: im = im.transpose(Image.FLIP_LEFT_RIGHT)
        if vy < 0: im = im.transpose(Image.FLIP_TOP_BOTTOM)
        w, h = abs(ux), abs(vy)                            # (stretched: the smaller side is made to match)
        if abs(w / h - im.width / im.height) > 0.01 * im.width / im.height:
            im = im.resize((im.width, max(1, round(im.width * h / w))) if w / h > im.width / im.height
                           else (max(1, round(im.height * w / h)), im.height), Image.LANCZOS)
        return im
    k = im.width / u                                       # (pixels per unit along its width)
    xs, ys = [q[0] for q in quad], [q[1] for q in quad]
    det = ux * vy - uy * vx
    # output pixel (X, Y) is the point (X / k + left, Y / k + top); its pixel in im: a * width, b * height
    A, B, D, E = vy / det / k, -vx / det / k, -uy / det / k, ux / det / k
    cx, cy = min(xs) - x0, min(ys) - y0
    data = (A * im.width, B * im.width, (vy * cx - vx * cy) / det * im.width,
            D * im.height, E * im.height, (ux * cy - uy * cx) / det * im.height)
    size = (max(1, round((max(xs) - min(xs)) * k)), max(1, round((max(ys) - min(ys)) * k)))
    return im.convert("RGBA").transform(size, Image.AFFINE, data, Image.BICUBIC)

def set_soft_mask(doc, xref, alpha):
    """A new transparency mask (L picture: 0 = see-through) for picture xref."""
    m = doc.get_new_xref()
    doc.update_object(m, f"<</Type/XObject/Subtype/Image/Width {alpha.width}/Height {alpha.height}"
                         "/ColorSpace/DeviceGray/BitsPerComponent 8>>")
    doc.update_stream(m, alpha.tobytes(), compress=True)
    doc.xref_set_key(xref, "SMask", f"{m} 0 R")
    for key in ("SMaskInData", "Mask"): drop_key(doc, xref, key)

def crop_picture(doc, pno, pic, box):
    """Crop one drawing of a picture to box = (left, top, right, bottom), fractions of its own width and height:
    the cut-away parts are removed from the file (not just hidden); the rest stays exactly where it was. Other
    pages showing the picture keep it whole."""
    page = doc[pno]
    if doc.xref_get_key(pic["xref"], "ImageMask")[1] == "true": return False
    x = _private_image(doc, page, pic["xref"])
    got = picture_pixels(doc, x)
    if not got: return False
    im, alpha, jpeg = got
    u0, v0, u1, v1 = box
    px = lambda w, h: (round(u0 * w), round(v0 * h), max(round(u0 * w) + 1, round(u1 * w)), max(round(v0 * h) + 1, round(v1 * h)))
    c = px(im.width, im.height)
    one_bit = doc.xref_get_key(x, "BitsPerComponent")[1] == "1"
    _set_image_pixels(doc, x, im.crop(c), jpeg, one_bit, quality=95)
    if alpha: set_soft_mask(doc, x, alpha.crop(c))
    # the kept part is drawn where it was: in the picture's own space (y up) it filled this part of the square
    a0, b0, a1, b1 = c[0] / im.width, 1 - c[3] / im.height, c[2] / im.width, 1 - c[1] / im.height
    return wrap_drawing(doc, page, dict(pic, xref=x), pymupdf.Matrix(a1 - a0, 0, 0, b1 - b0, a0, b0))

def colorize(im, degrees):
    """Picture im in one colour: its dark parts (ink) in the colour at degrees on the colour wheel (0 red,
    120 green, -120 blue), its white parts staying white."""
    from PIL import Image, ImageOps
    c = Image.new("HSV", (1, 1), (round(degrees % 360 / 360 * 255), 255, 200)).convert("RGB").getpixel((0, 0))
    return ImageOps.colorize(im.convert("L"), black=c, white=(255, 255, 255))

def hue_shift(im, degrees):
    """Every colour of RGB picture im turned round the colour wheel by degrees; greys stay as they are."""
    from PIL import Image
    h, s, v = im.convert("HSV").split()
    turn = round(degrees / 360 * 256)
    return Image.merge("HSV", (h.point(lambda x: (x + turn) % 256), s, v)).convert("RGB")

def covers_page(page, pic):
    """A scan, for the picture tools: pic (where a picture is drawn) covers SCAN_COVER of the page."""
    return abs(pic["bbox"] & page.rect) >= SCAN_COVER * abs(page.rect)

def clean_background(doc, pages, progress=lambda text: None):
    """Clean Background: on each page, the scanned picture (one covering most of the page) gets pure white
    paper and no specks. Returns the pages that had no scan (left alone)."""
    return change_page_pictures(doc, pages, CLEAN_SCAN, _clean_scan, 85, progress)

# ---------- Find: every page's text as one line of letters, each with its box and what kind of text it is ----------
FIND_SEPARATORS = " ,.-/\u00a0\u2010\u2011\u2012\u2013\u2014\u2212"   # ignored when what is sought has a digit
FIND_TINY = 1.5          # text smaller than this (points) can't be read: hidden
FIND_KINDS = {"hidden": "hidden", "scan": "scan", "field": "form field", "comment": "comment"}   # (the list's tags)

def find_index(page):
    """The searchable text of page: [(letter, box or None, kind, where)] in the PDF's order, lines and gaps between
    words as spaces (box None). kind: "text" (visible), "hidden" (invisible, white on white, tiny or covered by a
    shape drawn later), "scan" (the invisible text over a scan, from OCR), "field" (a form field's value) or
    "comment". where: (run number, letter number) in the page's text runs (spans), or the field / comment's xref."""
    runs, scan, out = list(spans(page)), image_dpi(page)[1], []
    covers = [(pymupdf.Rect(d["rect"]), d.get("seqno", 0)) for d in page.get_drawings()
              if d.get("fill") is not None and (d.get("fill_opacity") or 1) >= 0.9]
    shot = None                                            # (the page, small: is white text on white?)
    def kind_of(s):
        nonlocal shot
        t = s.get("trace") or {}
        if t.get("type") == 3: return "scan" if scan else "hidden"
        r = pymupdf.Rect(s["bbox"]); mid = pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)
        if t.get("opacity", 1) < 0.05 or s["size"] < FIND_TINY or any(seq > t.get("seqno", 1e9) and c.contains(mid) for c, seq in covers):
            return "hidden"
        if min(pymupdf.sRGB_to_pdf(s["color"])) > 0.9:     # white text: hidden where the page behind it is white too
            if shot is None: shot = page.get_pixmap(dpi=30, alpha=False, colorspace=pymupdf.csGRAY)
            box = (r * page.rotation_matrix * (30 / 72)).irect & shot.irect
            px = [shot.pixel(x, y)[0] for x in range(box.x0, box.x1) for y in range(box.y0, box.y1)]
            if not px or sum(px) / len(px) > 235: return "hidden"
        return "text"
    last = None
    for n, s in enumerate(runs):
        kind, size = kind_of(s), s["size"]
        for k, c in enumerate(s["chars"]):
            b = pymupdf.Rect(c["bbox"])
            if last is not None:
                if abs(c["origin"][1] - last[1]) > size * 0.5 or c["origin"][0] < last[0].x0 - size:
                    out.append(("\n", None, None, None))   # a new line
                elif b.x0 - last[0].x1 > size * 0.25 and out[-1][0] != " " and c["c"] != " ":
                    out.append((" ", None, None, None))    # a gap between words (no space in the PDF)
            out.append((c["c"], b, kind, (n, k))); last = (b, c["origin"][1])
    for w in page.widgets() or []:
        if isinstance(w.field_value, str) and w.field_value.strip():
            out += [("\n", None, None, None)] + [(c, w.rect, "field", w.xref) for c in w.field_value]
    for a in page.annots() or []:
        if a.info.get("content", "").strip():
            out += [("\n", None, None, None)] + [(c, a.rect, "comment", a.xref) for c in a.info["content"]]
    return runs, out

def reading_order(page, letters, hits):
    """Find's matches (first, end letter) as the page is read: top to bottom, each line left to right, as it is
    shown (turned with the page), not in the order the PDF happens to draw its text."""
    m = page.rotation_matrix
    box = lambda h: (letters[h[0]][1] or pymupdf.Rect()) * m
    rows = []
    for h in sorted(hits, key=lambda h: box(h).y0 + box(h).y1):
        r = box(h)
        if rows and r.y0 + r.y1 < 2 * rows[-1][0]: rows[-1][1].append(h)   # (its middle above the line's foot: same line)
        else: rows.append([r.y1, [h]])
    return [h for _, row in rows for h in sorted(row, key=lambda h: box(h).x0)]

def _folded(text, case):
    """text as Find compares it: full-width letters, digits and signs as ordinary ones (１２３ = 123, ：= :), accents
    taken off (é = e), small letters for capitals unless case counts."""
    import unicodedata
    t = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return t if case else t.casefold()

def find_in(letters, query, case=False, words=False):
    """Where query is in letters (find_index): [(first, end)] letter numbers. Line ends and runs of spaces are one
    space, a word broken over two lines with a hyphen is whole; with a digit in query, spaces, commas, dots, dashes and
    slashes don't count (2450 finds 2,450.00; an IBAN typed without spaces finds it with them)."""
    digits = any(c.isdigit() for c in query)
    def flat(seq):                                         # [(letter, number)] -> compared text and where each came from
        text, at, join = [], [], False
        for j, (c, k) in enumerate(seq):
            if c in "-\u00ad" and j + 2 < len(seq) and seq[j + 1][0] == "\n" and seq[j + 2][0].isalpha():
                join = True; continue                      # (and the line end after it)
            if join: join = False; continue
            if c.isspace():
                if digits or not text or text[-1] == " ": continue
                c = " "
            elif digits and c in FIND_SEPARATORS: continue
            for f in _folded(c, case): text.append(f); at.append(k)
        return "".join(text).rstrip(), at
    q = flat([(c, 0) for c in query])[0].strip()
    text, at = flat([(c[0], k) for k, c in enumerate(letters)])
    found, start = [], 0
    while q and (p := text.find(q, start)) >= 0:
        a, b = at[p], at[p + len(q) - 1] + 1
        start = p + len(q)
        if words and ((a > 0 and letters[a - 1][0].isalnum()) or (b < len(letters) and letters[b][0].isalnum())): continue
        found.append((a, b))
    return found

def match_boxes(letters, a, b):
    """The boxes of letters a..b on the page as displayed (one per line; a field or comment: its own box)."""
    out = []
    for c, box, kind, _ in letters[a:b]:
        if box is None: continue
        if kind in ("field", "comment"):
            if box not in out: out.append(box)
        elif out and abs(out[-1].y0 - box.y0) < box.height * 0.5 and box.x0 >= out[-1].x0: out[-1] = out[-1] | box
        else: out.append(pymupdf.Rect(box))
    return out

def match_line(letters, a, b, room=46):
    """The line a match is on, for the list: its words round the match, shortened to about room letters."""
    s = a
    while s > 0 and letters[s - 1][0] != "\n": s -= 1
    e = b
    while e < len(letters) and letters[e][0] != "\n": e += 1
    line = "".join(c[0] for c in letters[s:e]).strip()
    if len(line) <= room: return line
    k = max(0, min(a - s - room // 3, len(line) - room))
    return ("\u2026" if k else "") + line[k:k + room].strip() + ("\u2026" if k + room < len(line) else "")

def replace_matches(doc, i, runs, letters, matches, new):
    """Replace these matches (find_in) on page i with new: in the text itself, in its own font, size and colour, the
    rest of each line moved along; in a form field or comment, its text. Matches on scans and hidden text are left.
    Returns (how many were replaced, whether a line now runs past the page's right margin)."""
    page, by_run, other, done = doc[i], {}, {}, 0
    for a, b in matches:
        kind = letters[a][2]
        if kind in ("field", "comment"):
            other.setdefault(letters[a][3], []).append((a, b))
        elif kind == "text":
            parts = [(c[3], k) for k, c in enumerate(letters[a:b], a) if c[3] is not None]
            first = parts[0][0][0] if parts else None
            for (n, k), _ in parts:                        # the first run gets the new text, the others lose theirs
                by_run.setdefault(n, {})[k] = new if n == first and k == parts[0][0][1] else ""
            done += bool(parts)
    def plan(s, change):                                   # a run with its matched letters replaced: every other
        chars, k, pos, dx = s["chars"], 0, [], 0.0         # letter where it was (justified spacing kept), those after a
        text = "".join(change.get(k, c["c"]) for k, c in enumerate(chars))   # change moved along by it
        font = pick_font(doc, page, s, text.strip() or "a")[0]
        co, si = s.get("dir", (1, 0))
        while k < len(chars):
            o = chars[k]["origin"]
            if k not in change:
                pos.append((o[0] + dx * co, o[1] + dx * si, chars[k]["c"])); k += 1; continue
            j = k
            while j < len(chars) and j in change: j += 1
            b = chars[j - 1]["bbox"]                       # (to the end of the last letter: the gap after it stays)
            old = (b[2] - o[0]) * co + ((b[3] if si > 0 else b[1]) - o[1]) * si
            size, hs = text_style(s, font)[:2]             # the new word spaced as the letters it replaces
            own = sum(font.text_length(c["c"], fontsize=size) for c in chars[k:j]) * hs
            gap = (old - own) / max(1, j - k - 1) if j - k > 1 else 0.0
            laid, length = laid_out(s, font, "".join(change[m] for m in range(k, j)), (o[0] + dx * co, o[1] + dx * si), gap)
            pos += laid; dx += length - (gap if length else 0) - old; k = j
        return pos, dx, font
    lines = {}                                             # the runs changed, and every run on their lines
    for n in by_run:
        s = runs[n]
        line = [m for m, o in enumerate(runs) if abs(o["origin"][1] - s["origin"][1]) < s["size"] * 0.5
                and o.get("dir", (1, 0)) == s.get("dir", (1, 0))]
        lines[min(line)] = sorted(line, key=lambda m: runs[m]["origin"][0])
    past = False
    for line in lines.values():
        plans, shift, moves, prev = {m: plan(runs[m], by_run[m]) for m in line if m in by_run}, 0.0, {}, None
        for m in line:                                     # each run moves by the changes left of it in the same words:
            if prev is not None and runs[m]["bbox"][0] - runs[prev]["bbox"][2] > runs[prev]["size"] * 1.5:
                shift = 0.0                                # (a column further along, such as an amount, stays put)
            moves[m] = shift; shift += plans[m][1] if m in plans else 0; prev = m
            past = past or runs[m]["bbox"][2] + shift > page.rect.width - 18
        for m in reversed(line):                           # right to left: nothing written over what is still to move
            s, d = runs[m], moves[m]; co, si = s.get("dir", (1, 0))
            if m in plans:
                pos, _, font = plans[m]
                edit_span(doc, i, s, "")                   # (the run taken out, neighbours it touches put back)
                size, hs, _, rgb = text_style(s, font)
                put_chars(doc, page, font, [(x + d * co, y + d * si, c) for x, y, c in pos], size, hs, rgb, (co, si))
            elif abs(d) > 0.01: edit_span(doc, i, s, s["text"], shift=(d * co, d * si))
    for xref, found in other.items():
        text = "".join(c[0] for c in letters if c[3] == xref)
        for a, b in sorted(found, reverse=True):
            k = next(k for k, c in enumerate(letters) if c[3] == xref)
            text = text[:a - k] + new + text[b - k:]
        w = next((w for w in page.widgets() or [] if w.xref == xref), None)
        if w: w.field_value = text; w.update()
        else:
            note = next(a for a in page.annots() if a.xref == xref); note.set_info(content=text); note.update()
        done += len(found)
    return done, past

def erase_matches(doc, i, letters, matches):
    """Remove these matches for good: the letters of text (hidden text too), the words in a scan's picture (Smart
    Erase), the words in a form field or comment. Returns how many were removed."""
    page, words, scans, other = doc[i], [], [], {}
    for a, b in matches:
        kind = letters[a][2]
        if kind in ("field", "comment"): other.setdefault(letters[a][3], []).append((a, b))
        elif kind == "scan": scans += match_boxes(letters, a, b)
        else:
            for c in letters[a:b]:                        # each letter, a little inside its box (its neighbours stay)
                if c[1] is not None and c[0].strip():
                    r = c[1]; words.append(pymupdf.Rect(r.x0 + r.width * 0.3, r.y0 + r.height * 0.2,
                                                        r.x1 - r.width * 0.3, r.y1 - r.height * 0.2))
    for r in words: page.add_redact_annot(r)
    if words: apply_redactions(page, images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    for r in scans: erase_content(doc, i, (r + (-2, -2, 2, 2)) * page.rotation_matrix)
    if other: replace_matches(doc, i, [], letters, [m for found in other.values() for m in found], "")
    return len(matches)

# ---------- Read Text (OCR): Windows' own text reader turns the words of a scan into invisible text over them ----------
OCR_DPI = 300           # scans are read at this resolution (on the paper they stand for), at most what Windows takes
OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
  $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Foundation.IAsyncOperation`1, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Storage.Streams.RandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
  $null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
  $awaiter = [WindowsRuntimeSystemExtensions].GetMember('GetAwaiter').Where({ $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }, 'First')[0]
  function Await($op, $type) { $awaiter.MakeGenericMethod($type).Invoke($null, @($op)).GetResult() }
  $inv = [Globalization.CultureInfo]::InvariantCulture
  if ($env:PDFEDIT_OCR -eq 'list') {
    "MAX`t" + [Windows.Media.Ocr.OcrEngine]::MaxImageDimension
    foreach ($l in [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages) { "LANG`t" + $l.LanguageTag + "`t" + $l.DisplayName }
    exit
  }
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($env:PDFEDIT_LANG))
  if ($null -eq $engine) { "ERROR`tWindows can't read this language ($env:PDFEDIT_LANG)."; exit }
  $k = 0
  foreach ($path in ($env:PDFEDIT_FILES -split "`n")) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    foreach ($line in $result.Lines) {
      foreach ($w in $line.Words) {
        $b = $w.BoundingRect
        "WORD`t$k`t" + $b.X.ToString($inv) + "`t" + $b.Y.ToString($inv) + "`t" + $b.Width.ToString($inv) + "`t" + $b.Height.ToString($inv) + "`t" + $w.Text
      }
    }
    $stream.Dispose()
    "DONE`t$k"; $k++
  }
} catch { "ERROR`t" + $_.Exception.Message }
"""

def run_ocr(on_line=None, **settings):
    """Run OCR_SCRIPT (ocr="list" for the languages, or lang and the pictures, files) on Windows: the lines it
    printed, split at tabs; on_line hears each one as it comes. Elsewhere: none."""
    if sys.platform != "win32": return []
    import tempfile, shutil
    work = tempfile.mkdtemp(prefix="pdfedit_ocr_")
    try: return run_powershell(OCR_SCRIPT, work, "Windows' text reader", on_line, **settings)
    finally: shutil.rmtree(work, ignore_errors=True)

_OCR_LANGS = []
def ocr_languages():
    """The languages Windows can read: (the largest picture it takes, in pixels; [(tag, name)]), asked once."""
    if not _OCR_LANGS:
        lines = run_ocr(ocr="list")
        most = next((int(l[1]) for l in lines if l[0] == "MAX" and l[1].isdigit()), 0)
        _OCR_LANGS.append((most, [(l[1], l[2]) for l in lines if l[0] == "LANG" and len(l) > 2]))
    return _OCR_LANGS[0]

def needs_text(page):
    """A scanned page with (almost) no text of its own yet: Read Text can read it."""
    return image_dpi(page)[1] and len(page.get_text().strip()) < 10

def ocr_pages(doc, pages, lang, progress=lambda text: None, run=None):
    """Read Text: the scanned pages among pages (0-based) without text get each word Windows reads as invisible text
    exactly over it (the page looks the same; its text can be found, selected and copied). Returns the pages left
    alone (not scans, already with text, or nothing read). run: run_ocr (tests give their own)."""
    import tempfile, shutil
    todo = [i for i in pages if needs_text(doc[i])]
    if not todo: return list(pages)
    most = ocr_languages()[0] or 10000
    work, zooms, files = tempfile.mkdtemp(prefix="pdfedit_ocr_"), [], []
    try:
        for i in todo:                                     # each page as Windows will see it (turned as displayed)
            page = doc[i]
            z = min(OCR_DPI / 72 / paper_scale(page), (most - 1) / max(page.rect.width, page.rect.height))
            files.append(os.path.join(work, f"p{i}.png")); zooms.append(z)
            page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False).save(files[-1])
        got = {}
        def heard(line):
            if line[0] == "DONE": progress(f"page {int(line[1]) + 1} / {len(todo)}\u2026")
        for line in (run or run_ocr)(lang=lang, files="\n".join(files), on_line=heard):
            if line[0] == "ERROR": raise RuntimeError(line[1])
            if line[0] == "WORD" and len(line) > 6 and line[6].strip():
                got.setdefault(int(line[1]), []).append((line[6], *map(float, line[2:6])))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for k, i in enumerate(todo):
        if k in got: add_text_layer(doc[i], [(t, x / zooms[k], y / zooms[k], w / zooms[k], h / zooms[k]) for t, x, y, w, h in got[k]])
    return [i for i in pages if i not in [todo[k] for k in got]]

def add_text_layer(page, words):
    """Invisible text for each word (text, x, y, w, h: its box on the page as displayed), exactly over it: in the
    standard Chinese font (any letter, nothing stored in the file), sized to the box, turned with the page; a space
    after each word except Chinese, Japanese and Korean ones (written without spaces)."""
    rot = page.rotation
    sh = page.new_shape()
    for text, x, y, w, h in words:
        size = h * 0.95
        base = pymupdf.Point(x, y + h * 0.8) * page.derotation_matrix
        k = w / max(0.1, pymupdf.get_text_length(text, fontname="china-s", fontsize=size))
        if not any(ord(c) >= 0x2E80 for c in text): text += " "   # (words of spaced languages keep a space after them)
        sh.insert_text(base, text, fontname="china-s", fontsize=size, render_mode=3, rotate=rot,
                       morph=(base, pymupdf.Matrix(1, k) if rot % 180 else pymupdf.Matrix(k, 1)))
    sh.commit()

# ---------- Contrast and Brightness: a slider, and Auto from the picture's own darkest and lightest tones ----------
CONTRAST_MIN = 0.02     # pictures smaller than this share of the page (icons) are left alone

def hist_at(hist, p):
    """The tone that share p of a picture (its histogram) is darker than or as dark as."""
    total, acc = sum(hist), 0
    for v, n in enumerate(hist):
        acc += n
        if acc >= total * p: return v
    return 255

def tone_levels(im):
    """For Auto: the picture's darkest ink and its paper (the tones 0.5% of it is darker / lighter than; kept
    from a wild stretch on a nearly flat picture), its middle tone and the tone 90% of it is darker than."""
    hist = im.convert("L").histogram()
    return min(hist_at(hist, 0.005), 60), max(hist_at(hist, 0.995), 200), hist_at(hist, 0.5), hist_at(hist, 0.9)

def adjust_tones(im, kind, amount, levels=None):
    """Contrast or Brightness on a picture (RGB or L): by hand (amount -100 to +100), or Auto (levels from
    tone_levels: the app decides). More contrast darkens dark and middle tones (text towards black; near-white
    paper stays white) and makes colours stronger; less brings the tones together; Auto stretches the picture
    from its darkest ink to black and its paper to white. Brightness lightens or darkens the middle tones; Auto
    makes the paper white and lifts a picture that is dark all over until its middle tone is mid-grey (never
    darker)."""
    from PIL import Image, ImageEnhance
    lo, hi, mid, top = levels or (0, 255, 0, 0)
    a = 0 if levels else amount / 100                     # (Auto: the app decides)
    if kind == "Brightness":
        lo = 0
        if levels and 0 < mid < hi / 2 and top < hi * 0.65:   # (a dark background behind a lit face is no dark picture)
            a = max(0, min(1, -math.log2(math.log(0.5) / math.log(mid / hi))))
    if kind == "Contrast" and a > 0:
        g = 1 + 0.7 * a; k = 0.85; kg = k ** g              # near-white (above k) eases into white: paper stays white
        f = lambda t: t ** g if t < k else kg + (t - k) * (1 - kg) / (1 - k)
    elif kind == "Contrast":
        f = lambda t: 0.5 + (t - 0.5) * (1 + a / 2)
    else:
        f = lambda t: t ** (2 ** -a)
    span = max(1, hi - lo)
    curve = [round(255 * f(min(1, max(0, (v - lo) / span)))) for v in range(256)]
    if levels and im.mode == "RGB":                       # Auto: the brightness changes, each colour keeps its
        from PIL import ImageMath                          # balance (a dark background doesn't turn blue)
        lum = im.convert("L"); new = lum.point(curve)
        out = Image.merge("RGB", [ImageMath.lambda_eval(lambda x: x["convert"](x["b"] * (x["n"] + 0.5) / (x["l"] + 0.5),
                                                                                "L"), b=b, n=new, l=lum) for b in im.split()])
    else: out = im.point(curve * len(im.getbands()))
    if kind == "Contrast" and a > 0 and im.mode == "RGB":   # stronger colours, but not on near-white paper
        keep = out.convert("L").point(lambda v: 0 if v < 200 else 255 if v > 235 else (v - 200) * 255 // 35)
        out = Image.composite(out, ImageEnhance.Color(out).enhance(1 + 0.3 * a), keep)
    return out

def auto_enhance(im):
    """Auto Enhance: uneven light evened out on a photographed page or signature (bright in the middle, darker at
    the edges: only where most of the picture is paper, so a real photo keeps its light and shadows), a colour
    cast taken out (the light parts, like paper, made neutral: a yellow indoor or blue shade tint), then Auto
    Contrast and Auto Brightness."""
    from PIL import Image, ImageChops, ImageStat
    lum = im.convert("L"); paper = paper_tone(lum); ph = paper.histogram()
    p5, p95 = hist_at(ph, 0.05), hist_at(ph, 0.95)
    darker = ImageChops.subtract(paper.point(lambda v: v * 0.85), lum).histogram()   # 0 where it is near the paper
    if p5 > 60 and p95 > p5 * 1.15 and darker[0] > 0.7 * sum(darker):   # light paper, unevenly lit, mostly paper
        im = Image.merge(im.mode, [even_light(b, paper) for b in im.split()])
    if im.mode == "RGB":
        lum = im.convert("L"); cut = hist_at(lum.histogram(), 0.9)   # the lightest tenth of the picture
        light = ImageStat.Stat(im, lum.point(lambda v: 255 if v >= cut else 0)).mean
        if sum(light) > 360 and max(light) / min(light) < 1.35:   # (light and near-grey, like paper: skin or a
                                                               # coloured picture has no cast to take out)
            gain = [min(1.4, max(light) / c) for c in light]
            im = im.point([min(255, round(v * g)) for g in gain for v in range(256)])
    im = adjust_tones(im, "Contrast", 0, tone_levels(im))
    return adjust_tones(im, "Brightness", 0, tone_levels(im))

# ---------- Remove Watermark ----------
WM_BIG_TEXT = 36        # pt: slanted text at least this big, and pale, counts as a watermark (e.g. a grey "DRAFT")
WM_SHAPES = 5           # see-through shapes in at most 2 colours, at least this many: lettering turned into outlines

def _content_ops(data):
    """Content stream -> [(op, operand tokens, start, end)], where start..end covers the operands and the
    operator. Inline images are one op ('ID') that is passed through untouched."""
    ops, operands, i, n = [], [], 0, len(data)
    while i < n:
        m = _TOKEN.match(data, i)
        if not m: i += 1; continue
        kind, tok = m.lastgroup, m.group()
        if kind == "op":
            start = operands[0][2] if operands else i
            if tok == b"ID":
                end = re.compile(rb"\sEI(?=\s|$)").search(data, m.end())
                stop = end.end() if end else n
                ops.append((b"ID", operands, start, stop)); operands = []; i = stop; continue
            ops.append((tok, operands, start, m.end())); operands = []
        elif kind not in ("ws", "com"):
            operands.append((kind, tok, i, m.end()))
        i = m.end()
    return ops

def _resource(doc, holder, cat, name):
    """('xref', n) or ('dict', text) of resource name in category cat (ExtGState, XObject, Properties), or None."""
    try:
        kind, val = doc.xref_get_key(holder, f"Resources/{cat}/{name}")
    except Exception:
        return None
    if kind == "xref": return ("xref", int(val.split()[0]))
    if kind == "dict": return ("dict", val)
    return None

def _resource_text(doc, res):
    if not res: return ""
    return doc.xref_object(res[1], compressed=True) if res[0] == "xref" else res[1]

def _num(tok):
    try: return float(tok[1])
    except Exception: return None

def strip_watermarks(doc, page, shared=()):
    """Remove watermarks from one page: watermark annotations, content marked as a watermark (Acrobat and
    most PDF tools), watermark layers, see-through text and pictures, and big pale slanted text. Only this
    page's own drawing instructions change (a watermark shared with other pages stays there).
    Returns the number of watermark items removed."""
    removed = 0
    for a in list(page.annots() or []):
        if a.type[0] == getattr(pymupdf, "PDF_ANNOT_WATERMARK", 25) or "watermark" in (a.info.get("subject", "") + a.info.get("title", "")).lower():
            page.delete_annot(a); removed += 1
    holder = page.xref
    alpha_cache = {}
    def gs_alpha(name):
        if name not in alpha_cache:
            t = _resource_text(doc, _resource(doc, holder, "ExtGState", name))
            fill = re.search(r"/ca\s+([\d.]+)", t); line = re.search(r"/CA\s+([\d.]+)", t)
            alpha_cache[name] = (float(fill.group(1)) if fill else None, float(line.group(1)) if line else None)
        return alpha_cache[name]
    def is_wm_props(text):
        return bool(re.search(r"/Watermark\b|/WM\b|\(Watermark\)", text))
    for ci, cx in enumerate(page.get_contents()):
        data = doc.xref_stream(cx)
        if not data: continue
        ops = _content_ops(data)
        cut = []                                           # (start, end) ranges to remove
        shapes = []                                        # see-through shapes: (start, end, colour)
        path_start, clip = None, False
        state = dict(alpha=1.0, salpha=1.0, rot=False, light=0.0, colour=(0,))
        stack = []
        k = 0
        bt = None                                          # current text object: start, info
        while k < len(ops):
            op, args, start, end = ops[k]
            if op == b"BDC" and len(args) >= 2:
                props = b" ".join(t[1] for t in args[1:]).decode("latin-1")
                wm = is_wm_props(props)
                if not wm and args[1][0] == "name":
                    wm = is_wm_props(_resource_text(doc, _resource(doc, holder, "Properties", args[1][1][1:].decode("latin-1"))))
                if wm:                                     # skip to the matching EMC
                    depth, j = 1, k + 1
                    while j < len(ops) and depth:
                        if ops[j][0] in (b"BDC", b"BMC"): depth += 1
                        elif ops[j][0] == b"EMC": depth -= 1
                        j += 1
                    cut.append((start, ops[j - 1][3])); removed += 1; k = j; continue
            elif op == b"q":
                stack.append(dict(state))
            elif op == b"Q":
                if stack: state = stack.pop()
            elif op == b"cm" and len(args) == 6:
                a, b, c, d = (_num(t) or 0 for t in args[:4])
                if abs(b) > 1e-3 or abs(c) > 1e-3: state["rot"] = True
            elif op == b"gs" and args:
                ca, CA = gs_alpha(args[0][1][1:].decode("latin-1"))
                if ca is not None: state["alpha"] = ca
                if CA is not None: state["salpha"] = CA
            elif op in (b"g", b"rg", b"k", b"sc", b"scn") and args:
                vals = [v for v in (_num(t) for t in args) if v is not None]
                if vals: state["colour"] = tuple(round(v, 2) for v in vals)
                if vals:
                    if op == b"k" and len(vals) == 4:
                        state["light"] = (1 - vals[3]) * (1 - sum(vals[:3]) / 3)
                    else:
                        state["light"] = sum(vals) / len(vals)
            elif op in (b"m", b"re") and path_start is None:
                path_start, clip = start, False                # a shape begins
            elif op in (b"W", b"W*"):
                clip = True                                    # a clipping outline: never removed
            elif op in (b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"S", b"s", b"n"):
                if path_start is not None and op != b"n" and not clip:
                    a = state["salpha"] if op in (b"S", b"s") else state["alpha"]
                    if a < 0.95: shapes.append((path_start, end, state["colour"]))
                path_start = None
            elif op == b"BT":
                bt = dict(start=start, rot=state["rot"], size=0.0, shows=0)
            elif op == b"Tm" and bt is not None and len(args) == 6:
                a, b, c, d = (_num(t) or 0 for t in args[:4])
                if abs(b) > 1e-3 or abs(c) > 1e-3: bt["rot"] = True
                bt["scale"] = max(abs(a), abs(b), abs(c), abs(d))
            elif op == b"Tf" and bt is not None and len(args) == 2:
                bt["tf"] = abs(_num(args[1]) or 0)
            elif op in (b"Tj", b"TJ", b"'", b'"') and bt is not None:
                bt["shows"] += 1
                bt["size"] = max(bt["size"], bt.get("tf", 0) * bt.get("scale", 1))
                bt["alpha"] = min(bt.get("alpha", 1.0), state["alpha"]); bt["light"] = state["light"]
                bt["rot"] = bt["rot"] or state["rot"]              # (a turn may also be set inside the text block)
            elif op == b"ET" and bt is not None:
                see_through = bt.get("alpha", 1.0) < 0.95
                pale_slanted = bt["rot"] and bt["size"] >= WM_BIG_TEXT and bt.get("light", 0) >= 0.6
                if bt["shows"] and (see_through or pale_slanted):
                    cut.append((bt["start"], end)); removed += 1
                bt = None
            elif op == b"Do" and args:
                name = args[0][1][1:].decode("latin-1")
                res = _resource(doc, holder, "XObject", name)
                text = _resource_text(doc, res)
                is_img = "/Image" in text
                if (state["alpha"] < 0.95) or (not is_img and re.search(r"/Watermark\b", text)):
                    cut.append((start, end)); removed += 1
            k += 1
        if len(shapes) >= WM_SHAPES and len({c for _, _, c in shapes}) <= 2:   # outlined see-through lettering
            cut += [(s_, e_) for s_, e_, _ in shapes]; removed += 1
        if cut:
            out, pos = [], 0
            for s_, e_ in sorted(cut):
                if s_ < pos: continue
                out.append(data[pos:s_]); out.append(b" "); pos = e_
            out.append(data[pos:])
            set_page_stream(doc, page, ci, b"".join(out), cx in shared)
    return removed

def stream_use(doc):
    """{drawing stream: how many pages draw with it}."""
    use = {}
    for p in doc:
        for x in p.get_contents(): use[x] = use.get(x, 0) + 1
    return use

def set_page_stream(doc, page, i, data, shared):
    """New data for the page's i-th drawing stream. shared: other pages draw with it too, so this page gets
    its own copy and theirs stays."""
    contents = page.get_contents()
    if not shared: return doc.update_stream(contents[i], data)
    nx = doc.get_new_xref(); doc.update_object(nx, "<<>>"); doc.update_stream(nx, data)
    contents[i] = nx
    doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{x} 0 R" for x in contents) + "]")

def remove_watermarks(doc, pages, progress=lambda text: None):
    """Remove watermarks from pages (0-based). Returns (pages with watermarks removed, items removed)."""
    hit = total = 0
    shared = {x for x, c in stream_use(doc).items() if c > 1}    # drawing instructions of more than one page
    for k, i in enumerate(pages, 1):
        n = strip_watermarks(doc, doc[i], shared)
        if n: hit += 1; total += n
        if k % 5 == 1 or k == len(pages): progress(f"Page {k} / {len(pages)}\u2026")
    return hit, total

TABLE_EDGE = 6          # pt: rows of one table start and end within this of each other
TABLE_GAP = 90          # pt: at most this between two row lines of one table

def page_tables(page):
    """Tables on the page: [{"bbox": Rect, "table": True, rows, cols}] (page coordinates as stored).
    A table is found from its row lines and shaded rows: at least 3 horizontal edges with the same left
    and right ends, stacked with small gaps, with text between them. (A page frame, with 2 edges far
    apart, isn't one.) PyMuPDF's own table finder is used when that finds nothing."""
    H, V = [], []                                       # horizontal (y, x0, x1) / vertical (x, y0, y1) edges
    for dr in page.get_drawings():
        for it in dr.get("items", []):
            if it[0] == "l":
                a, b = it[1], it[2]
                if abs(a.y - b.y) < 1.5 and abs(a.x - b.x) >= 40: H.append(((a.y + b.y) / 2, min(a.x, b.x), max(a.x, b.x)))
                elif abs(a.x - b.x) < 1.5 and abs(a.y - b.y) >= 8: V.append(((a.x + b.x) / 2, min(a.y, b.y), max(a.y, b.y)))
            elif it[0] == "re":
                r = pymupdf.Rect(it[1]).normalize()
                if r.width >= 40:
                    if r.height <= 3: H.append(((r.y0 + r.y1) / 2, r.x0, r.x1))       # a thin bar: one line
                    else: H += [(r.y0, r.x0, r.x1), (r.y1, r.x0, r.x1)]                 # a row or box: two edges
                if r.height >= 8 and r.width <= 3: V.append(((r.x0 + r.x1) / 2, r.y0, r.y1))
    groups = {}
    for y, x0, x1 in H:                                 # same left and right ends (allowing small differences)
        key = next((k for k in groups if abs(k[0] - x0) <= TABLE_EDGE and abs(k[1] - x1) <= TABLE_EDGE), (x0, x1))
        groups.setdefault(key, []).append((y, x0, x1))
    words = page.get_text("words")
    found = []
    for key, edges in groups.items():
        ys = sorted(set(round(y, 1) for y, _, _ in edges))
        run = [ys[0]] if ys else []
        runs = []
        for y in ys[1:]:
            if y - run[-1] <= TABLE_GAP: run.append(y)
            else: runs.append(run); run = [y]
        if run: runs.append(run)
        for run in runs:
            run = [y for k, y in enumerate(run) if k == 0 or y - run[k - 1] > 1.5]
            if len(run) < 3: continue
            r = pymupdf.Rect(min(e[1] for e in edges), run[0], max(e[2] for e in edges), run[-1])
            mids = [(w[1] + w[3]) / 2 for w in words if r.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))]
            rows = sum(1 for a, b in zip(run, run[1:]) if any(a < m < b for m in mids))   # rows that hold text
            if rows < 2: continue
            cols = 1 + len({round(x) for x, y0, y1 in V if r.x0 + 3 < x < r.x1 - 3 and y0 < r.y1 and y1 > r.y0})
            found.append(dict(bbox=r, table=True, rows=rows, cols=cols))
    found.sort(key=lambda t: -abs(t["bbox"]))           # a table inside another found one is the same table
    tables = []
    for t in found:
        if not any(abs(t["bbox"] & u["bbox"]) > 0.8 * abs(t["bbox"]) for u in tables): tables.append(t)
    if not tables:
        try:
            for t in page.find_tables().tables:
                r = pymupdf.Rect(t.bbox)
                if page.rotation: r = (r * page.derotation_matrix).normalize()
                if r.width > 20 and r.height > 10: tables.append(dict(bbox=r, table=True, rows=t.row_count, cols=t.col_count))
        except Exception:
            pass
    return tables

def delete_table(doc, pno, table):
    """Remove a table's frame: its lines, borders and cell shading. All its text (and any pictures in it)
    stays exactly where it is. Anything that only partly overlaps (a page background) stays too."""
    page = doc[pno]
    r = pymupdf.Rect(table["bbox"]) + (-2, -2, 2, 2)        # take in the outer border lines
    page.add_redact_annot(r, fill=False, cross_out=False)  # (redaction takes page coordinates as stored)
    redact(page)

def redact(page, text=False):
    """Apply the page's redaction marks to lines and shapes (and to text when text=True): pictures stay."""
    apply_redactions(page, images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                     text=pymupdf.PDF_REDACT_TEXT_REMOVE if text else pymupdf.PDF_REDACT_TEXT_NONE)

_PDF_TOKEN = re.compile(rb"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<<|>>|<[0-9A-Fa-f\s]*>|[\[\]]|/[^\s/\[\]()<>{}%]*"
                        rb"|%[^\n\r]*|[^\s/\[\]()<>{}%]+")

def apply_redactions(page, **kw):
    """page.apply_redactions, keeping the line width of text drawn bold by outlining its letters (as some forms
    do): MuPDF's rewrite of the page leaves its "w" out, so all such text turned much bolder. Line widths set on
    such a page go in graphics states first ("gs"), which the rewrite keeps; they draw the same."""
    doc = page.parent
    own = doc.xref_get_key(page.xref, "Resources")[0] in ("dict", "xref")   # (not resources shared from above)
    for x in page.get_contents() if own else []:
        data = doc.xref_stream(x)
        if not re.search(rb"[1256]\s+Tr\b", data) or re.search(rb"\bBI\b", data): continue   # (no inline pictures)
        out, last, prev, names = [], 0, None, {}
        for m in _PDF_TOKEN.finditer(data):
            t = m.group()
            if t == b"w" and prev is not None and re.fullmatch(rb"[-+]?(\d+\.?\d*|\.\d+)", prev.group()):
                w = float(prev.group()); name = names.get(w) or names.setdefault(w, _line_width_state(doc, page, w))
                out += [data[last:prev.start()], f"/{name} gs".encode()]; last = m.end()
            prev = m
        if names: doc.update_stream(x, b"".join(out) + data[last:])
    page.apply_redactions(**kw)

def _line_width_state(doc, page, w):
    """The name of a graphics state on this page that sets the line width w (added to its resources)."""
    name = f"PdfEditLW{round(w * 1000)}"
    t, v = doc.xref_get_key(page.xref, "Resources")
    holder, path = (int(v.split()[0]), "") if t == "xref" else (page.xref, "Resources/")
    t, v = doc.xref_get_key(holder, path + "ExtGState")
    if t == "xref": holder, path = int(v.split()[0]), ""
    else: path += "ExtGState/"
    if doc.xref_get_key(holder, path + name)[0] == "null":
        g = doc.get_new_xref(); doc.update_object(g, f"<</Type/ExtGState/LW {w:g}>>")
        doc.xref_set_key(holder, path + name, f"{g} 0 R")
    return name

def page_pictures(page):
    """Pictures drawn directly by the page, in drawing order: [{bbox, xref, nth}] (nth = which drawing of
    that picture on this page). Pictures inside drawings (forms) and inline pictures can't be moved."""
    out, count = [], {}
    for im in page.get_image_info(xrefs=True):
        x = im.get("xref", 0)
        if not x: continue
        k = count.get(x, 0); count[x] = k + 1
        out.append(dict(bbox=pymupdf.Rect(im["bbox"]), xref=x, nth=k, transform=pymupdf.Matrix(im["transform"])))
    return out

def move_picture(doc, pno, pic, dx, dy):
    """Move one drawing of a picture by (dx, dy) on the page as shown."""
    return transform_picture(doc, pno, pic, pymupdf.Matrix(1, 0, 0, 1, dx, dy))

def resize_picture(doc, pno, pic, scale, anchor):
    """Make one drawing of a picture scale times as big, the point anchor (page as shown) staying put."""
    ax, ay = anchor
    return transform_picture(doc, pno, pic, pymupdf.Matrix(scale, 0, 0, scale, ax - ax * scale, ay - ay * scale))

def rotate_picture(doc, pno, pic, degrees, centre):
    """Turn one drawing of a picture by degrees (clockwise as shown) round centre (page as shown)."""
    cx, cy = centre
    return transform_picture(doc, pno, pic, pymupdf.Matrix(1, 0, 0, 1, -cx, -cy) * pymupdf.Matrix(degrees) *
                             pymupdf.Matrix(1, 0, 0, 1, cx, cy))

def transform_picture(doc, pno, pic, A):
    """Apply A (a matrix on the page as shown) to one drawing of a picture. The picture itself isn't touched:
    a matrix is added right where the page draws it. Returns False if it couldn't be found."""
    page = doc[pno]
    T = pic["transform"]                                              # unit square -> page (stored, y down)
    if abs(T.a * T.d - T.b * T.c) < 1e-9: return False
    F = pymupdf.Matrix(1, 0, 0, -1, 0, 1)                            # (the picture's own space runs upwards)
    return wrap_drawing(doc, page, pic, F * T * page.rotation_matrix * A * page.derotation_matrix * ~T * F)

def wrap_drawing(doc, page, pic, own):
    """Add matrix own (in the picture's own space) right where the page draws this picture."""
    cm = b"q %.6f %.6f %.6f %.6f %.4f %.4f cm " % tuple(own)
    return _edit_picture_drawing(doc, page, pic, lambda data, start, end: data[:start] + cm + data[start:end] + b" Q" + data[end:])

def delete_picture(doc, pno, pic):
    """Delete one drawing of a picture from the page (the same picture elsewhere stays). False if not found."""
    return _edit_picture_drawing(doc, doc[pno], pic, lambda data, start, end: data[:start] + b" " + data[end:])

def _edit_picture_drawing(doc, page, pic, change):
    """Find where the page draws picture pic (its nth drawing) and replace that piece of the drawing
    instructions with change(data, start, end). Pages that share the instructions keep the old ones."""
    names = {im[7] for im in page.get_images(full=True) if im[0] == pic["xref"] and im[9] == 0}
    if not names: return False
    seen, use = 0, stream_use(doc)
    for ci, cx in enumerate(page.get_contents()):
        data = doc.xref_stream(cx)
        for op, args, start, end in _content_ops(data):
            if op == b"Do" and args and args[0][1][1:].decode("latin-1") in names:
                if seen == pic["nth"]:
                    set_page_stream(doc, page, ci, change(data, start, end), use.get(cx, 0) > 1)
                    return True
                seen += 1
    return False

# ---------- Shrink (reduce file size) ----------
# Lossless first (fonts reduced to the letters used, duplicates removed, compact file structure); then, only if
# needed, pictures: the best resolution and JPEG quality that still fits the size asked for.
SHRINK_LEVELS = [(300, 85), (250, 82), (200, 80), (170, 76), (150, 72), (150, 62), (130, 56), (110, 50),
                 (96, 45), (80, 40), (72, 35), (60, 30), (50, 25)]          # (dpi, JPEG quality), best first
COMPACT = dict(garbage=4, deflate=True, use_objstms=1, no_new_id=True)

def pdf_size(doc, password=None):
    """Size of the PDF if it were saved compactly now (protection kept). Measured on a copy: a compact save
    renumbers the objects of the document it saves, and the open document must keep its numbers (pictures
    found on the pages refer to them)."""
    if not doc.metadata.get("encryption"): return len(pymupdf.open("pdf", doc.tobytes(no_new_id=True)).tobytes(**COMPACT))
    copy = pymupdf.open("pdf", doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_KEEP, no_new_id=True))
    if copy.needs_pass and not copy.authenticate(password or ""):       # (no password: measured unprotected)
        return len(pymupdf.open("pdf", doc.tobytes(no_new_id=True)).tobytes(**COMPACT))
    return len(copy.tobytes(**COMPACT, encryption=pymupdf.PDF_ENCRYPT_KEEP))

def stored_length(doc, xref):
    """How many bytes a stream takes in a compactly saved file: its /Length, or for a stream stored
    uncompressed, its size once the save compresses it."""
    if doc.xref_get_key(xref, "Filter")[0] == "null":
        import zlib
        return len(zlib.compress(doc.xref_stream_raw(xref) or b"", 6))
    t, v = doc.xref_get_key(xref, "Length")
    if t == "xref": t, v = "int", doc.xref_object(int(v.split()[0])).strip()
    try: return int(float(v))
    except ValueError: return len(doc.xref_stream_raw(xref) or b"")

# ---------- Blend: stamps and signatures as if part of the page ----------
# Stamps and signatures are drawn as real ink is, multiplied with the page under them: where they cross text both
# stay visible, darker, and neither covers the other (on paper nothing is "on top"). Then each page becomes one
# picture at their sharpness (or coarser), softened and with a little grain, so text, stamps and signatures look
# as one. Backgrounds are left as they are (Remove Background takes them away, with the strength chosen).
BLEND_LEVELS = {"High": (1.0, 150, 88, 0.2, 0.01),  # level: (share of the pictures' dpi, least dpi, JPEG quality, blur, grain)
                "Medium": (1.0, 150, 75, 0.4, 0.02),
                "Low": (0.75, 110, 40, 0.5, 0.04),
                "Very low": (0.55, 85, 25, 0.8, 0.07)}

BLEND_PAPER = 0.5       # a picture is ink on paper when this share of it is within BLEND_NEAR of its paper tone
BLEND_NEAR = 30
STAMP_PAPER = 0.75      # ... and a picture file is taken for a stamp or signature (sized as one) at this share (a
                        # stamp or signature crop is mostly paper, about 0.9; a light photo about 0.6)

def _paper_level(hist):
    """A picture's paper tone from its histogram: the tone its lightest 40% reach."""
    total, acc = sum(hist), 0
    for v in range(255, -1, -1):
        acc += hist[v]
        if acc >= total * 0.4: return v
    return 255

def on_white(im):
    """A picture as seen on white paper (see-through parts white), RGB."""
    from PIL import Image
    if im.mode != "RGBA": return im.convert("RGB")
    return Image.composite(im.convert("RGB"), Image.new("RGB", im.size, "white"), im.getchannel("A"))

def _ink_on_paper(im, share=BLEND_PAPER):
    """True for a stamp or signature: ink on light paper, at least `share` of it near the paper's tone (not a
    photo or a logo on a coloured ground, which multiplying would tint)."""
    hist = im.convert("L").histogram(); paper = _paper_level(hist)
    return paper >= 170 and sum(hist[paper - BLEND_NEAR:]) >= share * sum(hist)

def ink_box(im):
    """Where a picture's ink is, in pixels (left, top, right, bottom): marks clearly darker or more coloured than
    its paper (single specks of dust left out), so its margin of white paper doesn't count; all of it if none."""
    from PIL import ImageChops, ImageFilter
    g = on_white(im); lum = g.convert("L"); paper = _paper_level(lum.histogram())
    chroma = _spread(g)
    ink = ImageChops.lighter(lum.point(lambda v: 255 if v < paper - 40 else 0), chroma.point(lambda v: 255 if v > 40 else 0))
    return ink.filter(ImageFilter.MedianFilter(3)).getbbox() or (0, 0, im.width, im.height)

def picture_key(im):
    """The same picture's key, however it was saved again (its look, small and coarse): for remembered sizes."""
    import hashlib
    from PIL import Image
    return hashlib.md5(on_white(im).convert("L").resize((24, 24), Image.BOX).point(lambda v: v // 16).tobytes()).hexdigest()[:16]

def draw_as_ink(doc, pages):
    """Each stamp and signature on these pages (0-based; not whole-page scans) drawn as ink is: multiplied with
    the page under it. Its picture, background and see-through parts included, stays as it is: it moves to a new
    object, and its own becomes a drawing of it in its square (so the page draws it where and when it did)."""
    done = set()
    for i in pages:
        page = doc[i]
        for x, *_ in page.get_images(full=True):
            if x in done or doc.xref_get_key(x, "Subtype")[1] != "/Image" or doc.xref_get_key(x, "ImageMask")[1] == "true": continue
            rects = page.get_image_rects(x)                 # (a whole-page scan stays a scan)
            if not rects or max(abs(r) for r in rects) > SCAN_COVER * abs(page.rect): continue
            got = picture_pixels(doc, x)
            if not got: continue
            im = got[0].convert("RGB")
            kind, val = doc.xref_get_key(x, "SMask")       # (judged as seen: see-through parts on white)
            if kind == "xref" and (alpha := picture_pixels(doc, int(val.split()[0]))):
                im.putalpha(alpha[0].convert("L").resize(im.size)); im = on_white(im)
            if not _ink_on_paper(im): continue
            done.add(x)
            pic = doc.get_new_xref(); doc.update_object(pic, "<<>>"); doc.xref_copy(x, pic)   # (packing kept)
            doc.update_object(x, f"<</Type/XObject/Subtype/Form/BBox[0 0 1 1]/Resources<</ExtGState<</M<</BM/Multiply>>>>"
                                 f"/XObject<</I {pic} 0 R>>>>>>")
            doc.update_stream(x, b"/M gs /I Do")

def picture_dpi(doc, pages):
    """The lowest resolution of the pictures placed on these pages (not whole-page scans), or None."""
    dpis = [m["width"] / (pymupdf.Rect(m["bbox"]).width / 72) for i in pages for m in doc[i].get_image_info()
            if 0 < abs(pymupdf.Rect(m["bbox"])) < SCAN_COVER * abs(doc[i].rect)]
    return min(dpis) if dpis else None

def blend_pages(doc, pages, level, dpi=None, progress=lambda text: None):
    """Blend at level (BLEND_LEVELS) on these pages (0-based): stamps and signatures drawn as ink, then each page
    one picture (as Flatten), matched to them. dpi: the pictures' resolution (from the document itself when a
    preview copy has them smaller)."""
    from PIL import Image, ImageFilter
    share, least, quality, blur, grain = BLEND_LEVELS[level]
    res = max(least, min(250, round((dpi or picture_dpi(doc, pages) or 200) * share)))
    draw_as_ink(doc, pages)
    for n, i in enumerate(pages, 1):
        progress(f"Page {n} / {len(pages)}\u2026")
        page = doc[i]; r = page.rect
        pix = page.get_pixmap(dpi=res); im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        im = im.filter(ImageFilter.GaussianBlur(blur))
        noise = Image.effect_noise(im.size, 30).convert("L")
        im = Image.blend(im, Image.merge("RGB", [noise] * 3), grain)
        one = pymupdf.open(); p = one.new_page(width=r.width, height=r.height)
        p.insert_image(p.rect, stream=jpeg_bytes(im, quality))
        doc.insert_pdf(one, start_at=i); doc.delete_page(i + 1)          # (the page, now one picture)
    return []

# ---------- "looks the same": a changed picture against the original, at the size it is seen ----------
SAME_SSIM = 0.90        # structural similarity (1: the same) of the 1% least alike 8 x 8 squares, at least
SAME_COLOUR = 4         # the average colour of a calm square (flat, as a bar) changes by at most this (0-255)
SAME_CALM = 6           # a square is calm when its tones vary less than this
SAME_STEP = 2           # smooth artwork (a gradient or flat bar, steps of at most 1) keeps its steps this small
SAME_DPI = 200          # pictures are compared at the size they are shown at this resolution
MRC_SAME = 0.7          # compact scans: crisper text counts as a change, so less; a broken page is far lower

def looks_same(orig, new, size, least=SAME_SSIM, colour=SAME_COLOUR):
    """True when new looks like orig at size (pixels): every 8 x 8 square alike in its tones (SSIM; the 1% least
    alike at least `least`) and, unless colour is None, no calm square's colour changed by more than `colour`
    (JPEG turns smooth bars and gradients into patches: cloudy), and smooth artwork keeps no visible steps
    (banding: judged at new's own size, where a resize can't hide them)."""
    from PIL import Image, ImageChops, ImageFilter, ImageMath
    a, b = orig.convert("RGB").resize(size, Image.LANCZOS), new.convert("RGB").resize(size, Image.LANCZOS)
    s = (max(1, size[0] // 8), max(1, size[1] // 8))
    A, B = a.convert("L").convert("F"), b.convert("L").convert("F")
    m = lambda im: im.resize(s, Image.BOX)
    sq = lambda x, y: m(ImageMath.lambda_eval(lambda v: v["x"] * v["y"], x=x, y=y))
    ma, mb, aa, bb, ab = m(A), m(B), sq(A, A), sq(B, B), sq(A, B)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    ssim = ImageMath.lambda_eval(lambda v: ((2 * v["ma"] * v["mb"] + c1) * (2 * (v["ab"] - v["ma"] * v["mb"]) + c2)) /
                                 ((v["ma"] * v["ma"] + v["mb"] * v["mb"] + c1) * (v["aa"] - v["ma"] * v["ma"] + v["bb"] - v["mb"] * v["mb"] + c2)),
                                 ma=ma, mb=mb, aa=aa, bb=bb, ab=ab)
    worst = sorted(ssim.get_flattened_data())
    if worst[len(worst) // 100] < least: return False
    if colour is None: return True
    var = ImageMath.lambda_eval(lambda v: v["aa"] - v["ma"] * v["ma"], aa=aa, ma=ma).get_flattened_data()
    pa, pb = m(a).get_flattened_data(), m(b).get_flattened_data()
    if any(max(abs(x - y) for x, y in zip(p, q)) > colour for p, q, v in zip(pa, pb, var) if v < SAME_CALM ** 2):
        return False
    a, b = orig.convert("RGB").resize(new.size, Image.LANCZOS), new.convert("RGB")
    g = a.convert("L")                                    # (smooth: no change within 7 pixels; three 3 x 3 = 7 x 7, faster)
    near = lambda f: g.filter(f(3)).filter(f(3)).filter(f(3))
    calm = ImageChops.subtract(near(ImageFilter.MaxFilter), near(ImageFilter.MinFilter)).point(lambda v: 255 if v < 5 else 0)
    def steps(im):                                        # the 1% largest steps to the next pixel, across and down
        out = 0
        for d in (ImageChops.difference(im, ImageChops.offset(im, 1, 0)), ImageChops.difference(im, ImageChops.offset(im, 0, 1))):
            h, acc = ImageChops.lighter(ImageChops.lighter(*d.split()[:2]), d.getchannel(2)).histogram(calm), 0
            for v in range(255, -1, -1):
                acc += h[v]
                if acc > sum(h) / 100: out = max(out, v); break
        return out
    return steps(a) > 1 or steps(b) <= SAME_STEP

def jpeg_bytes(im, quality):
    """A picture packed as JPEG at this quality (bytes)."""
    import io
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()

def g4_pack(bw):
    """A black-and-white picture (PIL mode "1") packed as scanners and fax machines do (CCITT Group 4), about a
    third smaller than Flate for pages of text: (bytes, DecodeParms) for a PDF picture with /Filter
    /CCITTFaxDecode, or None if this Pillow can't (no libtiff)."""
    import io
    from PIL import Image
    try:
        buf = io.BytesIO(); bw.save(buf, "TIFF", compression="group4", strip_size=bw.width * bw.height)   # (one strip)
        t = Image.open(buf); (at,), (n,) = t.tag_v2[273], t.tag_v2[279]
        black1 = "true" if t.tag_v2.get(262, 0) == 1 else "false"                    # (how the TIFF has black)
    except Exception:
        return None
    return buf.getvalue()[at:at + n], f"<</K -1/Columns {bw.width}/Rows {bw.height}/BlackIs1 {black1}>>"

# ---------- Compact scans (mixed raster content, as Acrobat's scan optimiser): a scan becomes three layers ----------
# the ink, sharp, black and white at the scan's resolution (Group 4); the paper, shading and photos, small and soft
# (JPEG at MRC_BG_DPI); and the ink's colours, tiny, cut to the letters' shapes by the ink layer.
MRC_INK = 40            # ink stands out from what's round it by at least this much
MRC_DARK = 110          # a ground darker than this (judged over about 1 cm): light ink on it (white text on a dark banner)
MRC_PHOTO = 0.22        # a block with this share of in-between tones is part of a photo (kept out of the ink layer)
MRC_SOLID = 40          # a block this much darker than the paper round it: solid; it joins a photo it touches (a suit)
MRC_PHOTO_MIN = 9       # blocks: smaller photos stay with the ink
MRC_BLOCK = 32          # px at 300 dpi
MRC_BG_DPI, MRC_BG_Q = 150, 45
MRC_MAX_DPI = 400       # a sharper scan (a phone photo of a page at 650 dpi) is compacted at this: its text as sharp
MRC_CELL, MRC_FG_Q = 8, 60   # px of the scan per cell of the ink colours (37 dpi at 300)

def _above(a, b):
    """255 where picture a is above picture (or number) b, else 0."""
    from PIL import ImageMath
    return ImageMath.lambda_eval(lambda x: (x["a"] > x["b"]) * 255, a=a, b=b).convert("L")

def _mean_of(im, keep, cell, full=True):
    """The average colour of the kept pixels (keep: 255) in each cell x cell square, worked out in fractions;
    squares with almost none (under a tenth) take the average round them. full: back at the picture's size."""
    from PIL import Image, ImageChops, ImageMath
    w, h = im.size; cw, ch = max(1, w // cell), max(1, h // cell)
    small = lambda x: x.convert("F").resize((cw, ch), Image.BOX)
    blur = lambda x, k: x.resize((max(1, cw // k), max(1, ch // k)), Image.BOX).resize((cw, ch), Image.BILINEAR)
    den = small(keep); ok = _above(den, 25.5); zero = Image.new("F", (cw, ch))
    den = Image.composite(den, zero, ok)
    nums = [Image.composite(small(Image.composite(b, Image.new("L", im.size), keep)), zero, ok) for b in im.split()]
    for k in (3, 9, 27):                                   # wider each time, for squares still empty
        empty = ok.point(lambda v: 0 if v else 255)
        if not empty.getbbox(): break
        d2 = blur(den, k)
        nums = [Image.composite(blur(n, k), n, empty) for n in nums]
        den = Image.composite(d2, den, empty); ok = ImageChops.lighter(_above(d2, 0.5), ok)
    out = Image.merge(im.mode, [ImageMath.lambda_eval(lambda a: a["n"] * 255 / (a["d"] + (a["d"] == 0)), n=n, d=den)
                                .convert("L") for n in nums])
    return out.resize((w, h), Image.BILINEAR) if full else out

def _ink_cut(diff, small_size):
    """Where diff (how far a pixel stands out from what's round it) is over half the strongest nearby and at least
    MRC_INK: the ink at its true thickness, strong or faint."""
    from PIL import Image, ImageFilter
    peak = diff.filter(ImageFilter.MaxFilter(3)).resize(small_size, Image.BOX).filter(ImageFilter.MaxFilter(5))
    return _above(diff, peak.point(lambda v: max(MRC_INK, v // 2)).resize(diff.size, Image.BILINEAR))

def _photo_boxes(diff, dpi):
    """Rectangles (pixels) round the photos: blocks with many in-between tones, joined, gaps closed, with the solid
    blocks touching them (a dark suit)."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    w, h = diff.size; b = max(8, round(MRC_BLOCK * dpi / 300)); bw, bh = max(1, w // b), max(1, h // b)
    mid = diff.point(lambda v: 255 if 18 < v <= 70 else 0).resize((bw, bh), Image.BOX)
    seed = mid.point(lambda v: 255 if v > MRC_PHOTO * 255 else 0).filter(ImageFilter.MedianFilter(3))
    seed = seed.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(3))
    area = ImageChops.lighter(seed, _above(diff.resize((bw, bh), Image.BOX), MRC_SOLID))   # what a photo may take in
    boxes = []
    while (bb := seed.getbbox()):
        x, y = next((x, y) for y in range(bb[1], bb[3]) for x in range(bb[0], bb[2]) if seed.getpixel((x, y)))
        part = area.copy(); ImageDraw.floodfill(part, (x, y), 128)
        part = part.point(lambda v: 255 if v == 128 else 0); pb = part.getbbox()
        seed = ImageChops.subtract(seed, part); area = ImageChops.subtract(area, part)
        seed.paste(0, pb)                                  # (other seeds inside: the same photo)
        if (pb[2] - pb[0]) * (pb[3] - pb[1]) >= MRC_PHOTO_MIN:
            boxes.append(tuple(min(lim, max(0, v * b + d)) for v, lim, d in zip(pb, (w, h, w, h), (-b // 2, -b // 2, b // 2, b // 2))))
    return boxes

def mrc_layers(im, dpi):
    """A scan (RGB or L) as (ink: 255 where ink; background at MRC_BG_DPI; ink colours, small). Photos stay in the
    background; light ink on dark grounds (a white figure on a dark banner) is ink too."""
    from PIL import Image, ImageChops, ImageFilter
    w, h = im.size; g = im.convert("L")
    s = max(1, round(dpi / 37)); ss = (max(1, w // s), max(1, h // s))
    small = g.resize(ss, Image.BOX)
    round_of = lambda f: small.filter(f(5)).filter(ImageFilter.MedianFilter(5)).resize((w, h), Image.BILINEAR)
    dark = _above(Image.new("L", ss, MRC_DARK), small.filter(ImageFilter.MedianFilter(15))).resize((w, h), Image.BILINEAR)
    dark = dark.point(lambda v: 255 if v > 127 else 0)
    darker = ImageChops.subtract(round_of(ImageFilter.MaxFilter), g)     # dark ink on light paper
    lighter = ImageChops.subtract(g, round_of(ImageFilter.MinFilter))    # light ink on a dark ground
    ink = ImageChops.lighter(ImageChops.subtract(_ink_cut(darker, ss), dark), ImageChops.multiply(_ink_cut(lighter, ss), dark))
    for box in _photo_boxes(darker, dpi): ink.paste(0, box)
    ink = ImageChops.multiply(ink, ink.filter(ImageFilter.BoxBlur(1)).point(lambda v: 255 if v >= 85 else 0))   # specks
    keep = ink.filter(ImageFilter.MaxFilter(5)).point(lambda v: 0 if v else 255)   # under the ink: the colour round it
    bg = Image.composite(im, _mean_of(im, keep, s), keep)
    if dpi > MRC_BG_DPI * 1.05:
        bg = bg.resize((max(1, round(w * MRC_BG_DPI / dpi)), max(1, round(h * MRC_BG_DPI / dpi))), Image.LANCZOS)
    core = ImageChops.multiply(ink, ink.filter(ImageFilter.MinFilter(3)))          # ink colour from the strokes' middle
    has = core.resize((max(1, w // MRC_CELL), max(1, h // MRC_CELL)), Image.BOX).point(lambda v: 255 if v else 0)
    core = Image.composite(core, ink, has.resize((w, h), Image.NEAREST))           # (thin strokes: all their ink)
    return ink, bg, _mean_of(im, core, MRC_CELL, full=False)

def mrc_parts(pic, dpi):
    """For change_page_pictures: a scan packed as its three layers ((background JPEG, w, h), (ink Group 4, w, h,
    DecodeParms), (colours JPEG, w, h), grey), or None for a picture too coarse to gain (MRC_BG_DPI or less) or
    one that wouldn't look the same (MRC_SAME)."""
    if dpi <= MRC_BG_DPI * 1.1: return None
    from PIL import Image
    if dpi > MRC_MAX_DPI * 1.05:                          # sharper than any printer shows: worked on at MRC_MAX_DPI
        f = MRC_MAX_DPI / dpi; dpi = MRC_MAX_DPI
        pic = pic.resize((max(1, round(pic.width * f)), max(1, round(pic.height * f))), Image.LANCZOS)
    ink, bg, fg = mrc_layers(pic, dpi)
    shown = Image.composite(fg.resize(ink.size, Image.BILINEAR), bg.resize(ink.size, Image.BILINEAR), ink)   # (as read)
    k = MRC_BG_DPI / dpi                                  # (compared as sharp as the background: a page that came out
    if not looks_same(pic, shown, (max(1, round(pic.width * k)), max(1, round(pic.height * k))), MRC_SAME, None):
        return None                                       # wrong, such as speckled badges or bars, stays a scan)
    g4 = g4_pack(ink.point(lambda v: 0 if v else 255).convert("1"))   # (ink black: decodes to 0, painted)
    if not g4: return None
    return (jpeg_bytes(bg, MRC_BG_Q), bg.width, bg.height), (g4[0], ink.width, ink.height, g4[1]), \
           (jpeg_bytes(fg, MRC_FG_Q), fg.width, fg.height), pic.mode == "L"

def _store_mrc(doc, xref, got):
    """Put the three layers in place of scan picture xref, which becomes a drawing of them in its square (so the
    page draws them exactly where, and in the order, it drew the scan). False if it wouldn't be smaller."""
    parts = got[0]
    if not parts or doc.xref_get_key(xref, "SMask")[0] != "null" or doc.xref_get_key(xref, "Mask")[0] != "null":
        return False
    (bg, bw, bh), (ink, iw, ih, parms), (fg, fw, fh), grey = parts
    if len(bg) + len(ink) + len(fg) >= len(doc.xref_stream_raw(xref)): return False
    cs = "/ColorSpace/DeviceGray" if grey else "/ColorSpace/DeviceRGB"
    b = image_object(doc, bw, bh, 8, cs, "/DCTDecode", bg)
    m = image_object(doc, iw, ih, 1, "/ImageMask true", "/CCITTFaxDecode", ink, parms)
    f = image_object(doc, fw, fh, 8, f"{cs}/Mask {m} 0 R", "/DCTDecode", fg)
    doc.update_object(xref, f"<</Type/XObject/Subtype/Form/BBox[0 0 1 1]/Resources<</XObject<</B {b} 0 R/F {f} 0 R>>>>>>")
    doc.update_stream(xref, b"q /B Do Q /F Do")
    return True

def compact_scans(doc, pages, progress=lambda text: None):
    """Compact scans: the scanned pages among pages (0-based) as three layers, much smaller, text sharp. Pages
    that aren't scans, are too coarse, or wouldn't get smaller stay as they are. Returns the pages changed."""
    left = set(change_page_pictures(doc, pages, SCAN_COVER, mrc_parts, None, progress, store=_store_mrc))
    return [i for i in pages if i not in left]

def encode_image(img, src_dpi, dpi, quality, colour):
    """(stream bytes, width, height, colour space, bits, filter, DecodeParms or None) for one picture at one level."""
    import zlib
    from PIL import Image
    if src_dpi > dpi * 1.05:                              # only ever make pictures smaller, never larger
        f = dpi / src_dpi
        img = img.resize((max(1, round(img.width * f)), max(1, round(img.height * f))), Image.LANCZOS)
    if colour == "bw":
        g = img.convert("L")
        bw = g.point(lambda v: 255 if v > 150 else 0).convert("1", dither=Image.NONE)
        flate, g4 = zlib.compress(bw.tobytes(), 9), g4_pack(bw)
        if g4 and len(g4[0]) < len(flate): return g4[0], bw.width, bw.height, "/DeviceGray", 1, "/CCITTFaxDecode", g4[1]
        return flate, bw.width, bw.height, "/DeviceGray", 1, "/FlateDecode", None
    if colour == "gray" and img.mode != "L": img = img.convert("L")
    return jpeg_bytes(img, quality), img.width, img.height, "/DeviceGray" if img.mode == "L" else "/DeviceRGB", 8, "/DCTDecode", None

def apply_plan(doc, plan):
    for x, (data, w, h, cs, bpc, flt, parms) in plan.items():
        doc.update_stream(x, data, compress=False)
        for k, v in (("Filter", flt), ("Width", str(w)), ("Height", str(h)), ("ColorSpace", cs),
                     ("BitsPerComponent", str(bpc))):
            doc.xref_set_key(x, k, v)
        for k in ("DecodeParms", "Decode", "SMaskInData", "Intent"):
            if doc.xref_get_key(x, k)[0] != "null": drop_key(doc, x, k)
        if parms: doc.xref_set_key(x, "DecodeParms", parms)

def restore_picture(doc, src, x):
    """Picture x back as it is in src (a copy of doc from before apply_plan): its stream and how it is packed."""
    doc.update_stream(x, src.xref_stream_raw(x), compress=False)
    for k in ("Filter", "Width", "Height", "ColorSpace", "BitsPerComponent", "DecodeParms", "Decode", "SMaskInData", "Intent"):
        t, v = src.xref_get_key(x, k)
        if t != "null": doc.xref_set_key(x, k, v)
        elif doc.xref_get_key(x, k)[0] != "null": drop_key(doc, x, k)

# --- large documents: estimate from a sample, then process one picture / page at a time ---
SAMPLE_SIZE = 12               # otherwise: pictures (or pages) tried per quality level
SAFETY = 0.95                  # aim this much under the target when estimating from a sample
MAX_RETRIES = 3

def image_items(doc):
    """Pictures that can be shrunk, without decoding them: (xref, shown dpi, stored size, where it is shown:
    [(page number, area on the page)])."""
    places = {}
    for i, page in enumerate(doc):
        for im in page.get_image_info(xrefs=True):
            if im.get("xref", 0): places.setdefault(im["xref"], []).append((i, pymupdf.Rect(im["bbox"]) & unturned(page), paper_scale(page)))
    out = []
    for x, at in places.items():
        try:
            w_in, h_in = max(abs(r.width) / f for _, r, f in at) / 72, max(abs(r.height) / f for _, r, f in at) / 72
            if doc.xref_get_key(x, "ImageMask")[1] == "true" or w_in <= 0 or h_in <= 0: continue
            w, h = int(doc.xref_get_key(x, "Width")[1]), int(doc.xref_get_key(x, "Height")[1])
            if w < 64 or h < 64: continue
            out.append((x, max(w / w_in, h / h_in), stored_length(doc, x), at))
        except Exception:
            continue
    return out

def decode_image(doc, x):
    """One picture as a Pillow image (RGB or greyscale), or None."""
    from PIL import Image
    try:
        pix = pymupdf.Pixmap(doc, x)
        if pix.alpha: pix = pymupdf.Pixmap(pix, 0)
        if pix.colorspace is None: return None
        if pix.colorspace.n not in (1, 3): pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        return Image.frombytes("L" if pix.colorspace.n == 1 else "RGB", (pix.width, pix.height), pix.samples)
    except Exception:
        return None

def search_levels(levels, fits, progress, label):
    """Best (highest quality) level that fits, fine-tuned between neighbours. fits(level) -> bool.
    Returns (level, True if it fits)."""
    lo, hi, best = 0, len(levels) - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        progress(f"{label} {levels[mid][0]} dpi" + (f", quality {levels[mid][1]}\u2026" if levels[mid][1] else "\u2026"))
        if fits(levels[mid]): best, hi = mid, mid - 1
        else: lo = mid + 1
    if best is None: return levels[-1], False
    chosen = levels[best]
    if best > 0:
        big, small = levels[best - 1], levels[best]
        for _ in range(3):
            mid = (round((big[0] + small[0]) / 2), round((big[1] + small[1]) / 2))
            if mid in (big, small): break
            progress(f"{label} {mid[0]} dpi" + (f", quality {mid[1]}\u2026" if mid[1] else "\u2026"))
            if fits(mid): small = chosen = mid
            else: big = mid
    return chosen, True

def next_lower(levels, level):
    """The next coarser level after level, or None."""
    lower = [lv for lv in levels if (lv[0], lv[1]) < (level[0], level[1])]
    return max(lower) if lower else None

# ---------- Remove Background (one picture: the paper behind a signature, a plain colour behind a logo) ----------
BG_PAPER_SIZE = 160          # px: the paper colour is estimated on a copy this wide (any picture size: same result)
BG_RAMP = 26                 # tones between fully removed and fully kept, with soft edges
BG_STRONG = 60               # strong ink: this much darker than the paper (or 1.5 x as colourful); faint colour near it stays
BG_FAINT = 12                # the faintest tint counted as part of a smudge
BG_SMUDGE = 50               # a smudge is broader than 1/BG_SMUDGE of the picture (strokes are thinner)

def background_alpha(im, strength, soft=True, inside=True, pick=None):
    """How visible each pixel of RGB picture im stays (L picture: 0 = removed, 255 = kept). Without pick, the
    background is the paper: its colour is followed across the picture (shadows, uneven scans) and pixels
    close to it go; with pick (r, g, b, clicked in the picture), pixels close to that colour go. strength
    0..100: how far from the background a pixel may be and still go. inside=False: only background that
    reaches the picture's edge goes (not the middle of an o)."""
    from PIL import Image, ImageFilter, ImageChops, ImageDraw
    if pick:
        diff = ImageChops.lighter(ImageChops.lighter(*[ch.point(lambda v, c=c: abs(v - c)) for ch, c in zip(im.split()[:2], pick[:2])]),
                                  im.split()[2].point(lambda v: abs(v - pick[2])))
    else:
        paper = paper_tone(im.convert("L"))
        chroma = _spread(im)
        ink = ImageChops.subtract(paper, im.convert("L"))
        diff = ImageChops.lighter(ink, chroma.point(lambda v: max(0, v - 18) * 2))
    t, ramp = 4 + strength * 0.9, BG_RAMP if soft else 1
    alpha = diff.point(lambda v: 0 if v <= t else 255 if v >= t + ramp else round((v - t) * 255 / ramp))
    if not pick:                                           # a pale smudge (scan haze round a stamp) goes too:
        w = max(3, round(max(im.size) / BG_SMUDGE))          # faint colour in broad patches away from strong ink
        strong = ImageChops.lighter(ink.point(lambda v: 255 if v > BG_STRONG else 0),
                                    chroma.point(lambda v: 255 if v > 1.5 * BG_STRONG else 0)).filter(ImageFilter.MaxFilter(w // 3 * 2 + 1))
        pale = ImageChops.subtract(diff.point(lambda v: 255 if v > BG_FAINT else 0), strong)
        broad = pale.filter(ImageFilter.BoxBlur(w)).point(lambda v: 255 if v > 150 else 0).filter(ImageFilter.MaxFilter(w // 2 * 2 + 1))
        alpha = ImageChops.subtract(alpha, ImageChops.subtract(broad, strong))
    if not inside:                                         # keep removed parts that don't reach the edge
        f = min(1, 400 / max(im.size))
        gone = alpha.resize((max(1, round(im.width * f)), max(1, round(im.height * f))), Image.BOX).point(lambda v: 255 if v < 128 else 0)
        edge = Image.new("L", (gone.width + 2, gone.height + 2), 255); edge.paste(gone, (1, 1))
        ImageDraw.floodfill(edge, (0, 0), 128)
        outside = edge.crop((1, 1, gone.width + 1, gone.height + 1)).point(lambda v: 255 if v == 128 else 0)
        outside = outside.resize(im.size, Image.NEAREST).filter(ImageFilter.MaxFilter(3))
        alpha = ImageChops.lighter(alpha, ImageChops.invert(outside))
    return alpha

def remove_picture_background(doc, pno, pic, strength, soft=True, inside=True, pick=None):
    """Remove Background on one drawing of a picture: the removed parts become see-through. Its pixels are not
    changed (no quality lost): a transparency mask is added. Other pages showing it keep theirs."""
    from PIL import ImageChops
    x = _private_image(doc, doc[pno], pic["xref"])
    im, old, _ = picture_pixels(doc, x)
    alpha = background_alpha(im.convert("RGB"), strength, soft, inside, pick)
    if old: alpha = ImageChops.darker(alpha, old)          # what was see-through already stays so
    set_soft_mask(doc, x, alpha)

BW_FROM_DPI = 200              # Flatten: pages of text black and white from this resolution (16 greys below it)

def flatten_page_jpeg(page, dpi, quality):
    """One page as a picture at this resolution, in whichever format is smallest (Flatten with a size limit):
    pages with only text and drawings as a picture with few colours (black and white from BW_FROM_DPI, 16 greys
    below that, or 64 colours), which keeps text sharp and is far smaller than JPEG; pages with photos as JPEG at this quality (greyscale if the page has
    no colour). Returns ("jpeg", bytes), ("g4", (width, height, bytes, DecodeParms)) for black and white (g4_pack),
    or ("palette", (width, height, bits, palette, compressed pixels))."""
    from io import BytesIO
    from PIL import Image, ImageChops
    pix = page.get_pixmap(dpi=dpi, annots=True, alpha=False, colorspace=pymupdf.csRGB)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    r, g, b = im.split()
    grey = ImageChops.difference(r, g).getextrema()[1] < 16 and ImageChops.difference(g, b).getextrema()[1] < 16
    if grey: im = im.convert("L")
    best = ("jpeg", jpeg_bytes(im, quality))
    if not image_dpi(page)[0]:                            # no photos on the page: few colours
        if grey and dpi >= BW_FROM_DPI:                    # black and white: crisp at 200 dpi and more, tiny
            g4 = g4_pack(im.point(lambda v: 255 if v > 160 else 0).convert("1", dither=Image.NONE))
            if g4: best = min(best, ("g4", (*im.size, *g4)), key=page_image_size)
            pal = Image.frombytes("P", im.size, im.point(lambda v: 1 if v > 160 else 0).tobytes())
            pal.putpalette([0, 0, 0, 255, 255, 255]); bits = 1
        elif grey:                                         # 16 greys: smooth letter edges at lower resolutions
            pal, bits = im.quantize(16), 4
        else:
            pal, bits = im.quantize(64), 8
        buf = BytesIO(); pal.save(buf, "PNG", bits=bits, optimize=True)
        parts = png_parts(buf.getvalue())
        if parts: best = min(best, ("palette", parts), key=page_image_size)     # (the smallest of the ways)
    return best

def page_image_size(img):
    return len(img[1]) if img[0] == "jpeg" else len(img[1][2]) if img[0] == "g4" else len(img[1][4]) + len(img[1][3])

def png_parts(png):
    """(width, height, bits, palette bytes, compressed pixel data) of a palette PNG, or None. The pixel data
    can go into a PDF unchanged (Flate with PNG predictors), so nothing is decoded or compressed again."""
    import struct
    if png[:8] != b"\x89PNG\r\n\x1a\n": return None
    pos, ihdr, plte, idat = 8, None, b"", []
    while pos < len(png):
        n, kind = struct.unpack(">I4s", png[pos:pos + 8]); data = png[pos + 8:pos + 8 + n]; pos += 12 + n
        if kind == b"IHDR": ihdr = struct.unpack(">IIBBBBB", data)
        elif kind == b"PLTE": plte = data
        elif kind == b"IDAT": idat.append(data)
    if not ihdr or ihdr[3] != 3 or ihdr[6] != 0 or not plte: return None     # palette, not interlaced
    return ihdr[0], ihdr[1], ihdr[2], plte, b"".join(idat)

def insert_page_image(page, img):
    """Put a page picture from flatten_page_jpeg on a new page, covering it. A black-and-white or few-colour picture
    is written as its own image object (each page its own, never shared), its packed pixels used unchanged."""
    if img[0] == "jpeg":
        page.insert_image(page.rect, stream=img[1]); return
    if img[0] == "g4":
        (w, h, data, parms), bits, cs, flt = img[1], 1, "/DeviceGray", "/CCITTFaxDecode"
    else:
        w, h, bits, plte, data = img[1]
        cs, flt = f"[/Indexed/DeviceRGB {len(plte) // 3 - 1}<{plte.hex()}>]", "/FlateDecode"
        parms = f"<</Predictor 15/Colors 1/BitsPerComponent {bits}/Columns {w}>>"
    page.insert_image(page.rect, xref=image_object(page.parent, w, h, bits, f"/ColorSpace{cs}", flt, data, parms),
                      keep_proportion=False)

def image_object(doc, w, h, bits, more, flt, data, parms=None):
    """A new picture object of packed pixels used as they are (more: its colour space, or /ImageMask true, ...)."""
    xref = doc.get_new_xref()
    doc.update_object(xref, f"<</Type/XObject/Subtype/Image/Width {w}/Height {h}/BitsPerComponent {bits}{more}>>")
    doc.update_stream(xref, data, compress=False)          # (this drops any /Filter: set it afterwards)
    doc.xref_set_key(xref, "Filter", flt)
    if parms: doc.xref_set_key(xref, "DecodeParms", parms)
    return xref

def flatten_to_size_doc(doc, target, progress, min_dpi=0, password=None):
    """Flatten so the result is at most target bytes: the quality is chosen from a sample of pages, then every
    page is rendered once, straight at that quality (one page in memory at a time).
    Returns (new document, size, what was done, True if the size was reached)."""
    levels = [lv for lv in SHRINK_LEVELS if lv[0] >= min_dpi]
    n = len(doc)
    idx = sorted({round(i * (n - 1) / (SAMPLE_SIZE - 1)) for i in range(SAMPLE_SIZE)}) if n > SAMPLE_SIZE else list(range(n))
    overhead = 600 * n + 4000                              # page objects, image dictionaries, file structure
    margin = SAFETY if n > SAMPLE_SIZE else 1.0
    workers = Workers(doc, password, jobs=n)
    local = lambda a: flatten_page_jpeg(doc[a[0]], a[1], a[2])
    def fits(level):
        sample = sum(page_image_size(r) for r in workers.map(_w_flatten_size, local, [(i, *level) for i in idx]))
        return sample * n / len(idx) + overhead <= target * margin
    try:
      # pages of text are black and white from BW_FROM_DPI and 16 greys below it, which can be larger: the size
      # doesn't fall steadily with the resolution, so the levels from BW_FROM_DPI are searched first
      for part in ([lv for lv in levels if lv[0] >= BW_FROM_DPI], [lv for lv in levels if lv[0] < BW_FROM_DPI]):
          if not part: continue
          level, found = search_levels(part, fits, progress, "Testing quality on sample pages:")
          if found: break
      for attempt in range(MAX_RETRIES + 1):
        out = pymupdf.open()
        pics = workers.map(_w_flatten_size, local, [(i, *level) for i in range(n)])
        for i, pic in enumerate(pics):
            if i % 3 == 0 or i == n - 1: progress(f"Page {i + 1} / {n} at {level[0]} dpi, quality {level[1]}\u2026")
            r = doc[i].rect
            new = out.new_page(width=r.width, height=r.height)
            insert_page_image(new, pic)
        copy_metadata(doc, out)
        out = pymupdf.open("pdf", out.tobytes(garbage=3, deflate=True, no_new_id=True))
        after = pdf_size(out)
        lower = next_lower(levels, level)
        if after <= target or lower is None or attempt == MAX_RETRIES: break
        progress(f"A little too big ({nice_size(after)}), trying again smaller\u2026")
        level = lower
    finally:
      workers.close()
    return out, after, f"pages at {level[0]} dpi (text pages sharp with few colours, photos JPEG quality {level[1]})", after <= target

ADD_LEVELS = [(ADD_IMAGE_DPI, q) for q in (90, 80, 70, 60)]   # Add Image: sharpness kept, only the JPEG quality tried

def smart_level(img, src_dpi, old, levels=SHRINK_LEVELS, look=SAME_DPI):
    """The smallest packing of a picture that still looks the same at the size it is shown (at `look` dpi): the
    strongest of `levels` (gentle to strong) that passes looks_same (searched by halves), if it saves at least 5%, as (packed,
    level); else None (also at once when even the strongest wouldn't save that)."""
    import io
    from PIL import Image
    if len(encode_image(img, src_dpi, *levels[-1], "color")[0]) >= old * 0.95: return None   # (already small)
    f = min(1, look / src_dpi)
    size = (max(1, round(img.width * f)), max(1, round(img.height * f)))
    best, lo, hi = None, 0, len(levels) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        enc = encode_image(img, src_dpi, *levels[mid], "color")
        if looks_same(img, Image.open(io.BytesIO(enc[0])), size): best, lo = (enc, mid), mid + 1
        else: hi = mid - 1
    return best if best and len(best[0][0]) < old * 0.95 else None

def _w_smart(args, doc=None):                             # (xref, shown dpi, stored size): here too, with doc
    try:
        img = decode_image(doc or _WDOC, args[0])
        return None if img is None else smart_level(img, args[1], args[2])
    except Exception: return None                         # (left as it is)

def shrink_smart(doc, progress=lambda text: None, password=None):
    """Shrink, one click: fonts and file structure packed (no change to the look); scanned pages compacted where
    they still look the same (MRC_SAME); every other picture packed as small as it can be while it looks the same
    as before (smart_level), on several cores, or left as it is. Then each changed picture is seen where it is on
    its pages, before and after (so with what covers it or shows through it): one that looks different there goes
    one level gentler until it looks the same, or back as it was. Returns (size before, after, what was done)."""
    before = pdf_size(doc, password)
    progress("Making fonts smaller\u2026")
    try: doc.subset_fonts()
    except Exception: pass
    scans = [i for i, p in enumerate(doc) if (d := image_dpi(p))[1] and d[0] * paper_scale(p) > MRC_BG_DPI * 1.1]
    packed = compact_scans(doc, scans, progress) if scans else []
    layers = {im[0] for i in packed for im in doc[i].get_images(full=True)}   # (already packed: left as they are)
    items = [it for it in image_items(doc) if it[0] not in layers]
    src = pymupdf.open("pdf", doc.tobytes(no_new_id=True))   # (as it was: to compare with and to go back to)
    if src.needs_pass: src.authenticate(password or "")
    level = {}                                            # picture: the level it is packed at
    with Workers(doc, password, jobs=len(items), least=HEAVY_JOBS) as w:
        for k, ((x, dpi, old, _), enc) in enumerate(zip(items, w.map(_w_smart, lambda a: _w_smart(a, doc),
                                                                     [(x, dpi, old) for x, dpi, old, _ in items])), 1):
            progress(f"Pictures {k} / {len(items)}\u2026")
            if enc: apply_plan(doc, {x: enc[0]}); level[x] = enc[1]
    from PIL import Image
    def seen(d, i, r, f):                                 # how this area of page i looks (f: paper_scale)
        pix = d[i].get_pixmap(dpi=max(1, round(SAME_DPI / f)), clip=r)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    shown = {x: (dpi, old, [(i, r, f) for i, r, f in at if not r.is_empty]) for x, dpi, old, at in items}
    was = {}                                              # (page, area): how it looked before
    def same(x):
        for i, r, f in shown[x][2]:
            k = (i, tuple(r))
            if k not in was: was[k] = seen(src, i, r, f)
            if not looks_same(was[k], seen(doc, i, r, f), was[k].size): return False
        return True
    todo = list(level)
    while todo:
        progress(f"Checking {len(todo)} picture{'s' if len(todo) != 1 else ''} on the pages\u2026")
        todo = [x for x in todo if not same(x)]
        for x in todo:                                    # (looks different on the page: gentler, or as it was)
            level[x] -= 1
            enc = encode_image(decode_image(src, x), shown[x][0], *SHRINK_LEVELS[level[x]], "color") if level[x] >= 0 else None
            if enc and len(enc[0]) < shown[x][1] * 0.95: apply_plan(doc, {x: enc})
            else: restore_picture(doc, src, x); del level[x]
        todo = [x for x in todo if x in level]
    smaller = len(level)
    done = [f"{len(packed)} scanned page{'s' if len(packed) != 1 else ''} compacted"] if packed else []
    if smaller: done.append(f"{smaller} of {len(items)} picture{'s' if len(items) != 1 else ''} smaller, each looking the same")
    elif items: done.append("pictures kept: any smaller would change how they look")
    return before, pdf_size(doc, password), ", ".join(done) or "fonts and file structure"

# ---------- lock indicator ----------
LOCKED_COLOR, UNLOCKED_COLOR = "#9E1B24", "#2E7D4F"
SIZE_HINT = "Please enter a size, for example 2 MB or 500 KB"   # (Flatten's size box, KB or MB)

# ---------- settings (settings.json next to the program, so PdfEdit stays portable) ----------
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
TEXT_SIZE_MIN, TEXT_SIZE_MAX = 6, 40

def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

def save_setting(key, value):
    """Remember one setting; quietly does nothing if the folder can't be written (e.g. a read-only USB stick)."""
    data = load_settings(); data[key] = value
    try:                                                    # (written whole, then put in place: a crash or a full
        with open(SETTINGS_FILE + ".part", "w", encoding="utf-8") as f:   #  disk midway never loses the settings)
            json.dump(data, f, indent=2)
        os.replace(SETTINGS_FILE + ".part", SETTINGS_FILE)
    except OSError:
        pass

# ---------- automatic updates: once a day, a newer pdfedit.py from the latest GitHub release is downloaded
# quietly and put in place when PdfEdit closes (Windows and the Mac app). Only pdfedit.py changes between releases: the
# runtime, launcher, settings.json, passwords.txt and fonts are never touched. ----------
UPDATE_REPO = "navidlukas/PdfEdit"
UPDATE_DIR = os.path.join(DATA_DIR, "update")
UPDATE_FILE = os.path.join(UPDATE_DIR, "pdfedit.py")

def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4])

def _file_version(path):
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r'^APP_VERSION = "([0-9.]+)"', f.read(4000), re.M)
        return m.group(1) if m else None
    except OSError:
        return None

def _update_ready():
    """The version of the downloaded pdfedit.py waiting to be put in place, or None."""
    v = _file_version(UPDATE_FILE)
    return v if v and version_tuple(v) > version_tuple(APP_VERSION) else None

def check_for_update():
    """Once a day (the first start of the day): is there a newer release on GitHub? Then download its
    pdfedit.py, check it against pdfedit.py.sha256 and keep it in update\\ until PdfEdit closes. Silent: any
    problem (no internet...) just means trying again next time. Runs in a background thread."""
    if not (os.path.isdir(os.path.join(APP_DIR, "runtime")) if sys.platform == "win32" else MAC and getattr(sys, "frozen", False)):
        return                                          # (only the released Windows folder and Mac app update)
    import datetime
    today = datetime.date.today().isoformat()
    if load_settings().get("update_checked") == today or _update_ready(): return
    lock = os.path.join(DATA_DIR, "update.lock")         # two PdfEdit windows starting together: one checks
    try:
        if time.time() - os.path.getmtime(lock) < 900: return
    except OSError: pass
    try:
        with open(lock, "w") as f: f.write(str(os.getpid()))
    except OSError:
        return                                          # read-only folder: no updates
    try: _check_for_update(today)
    finally:
        try: os.remove(lock)
        except OSError: pass

def _check_for_update(today):
    import hashlib, urllib.request
    head = {"User-Agent": f"PdfEdit/{APP_VERSION}", "Accept": "application/vnd.github+json"}
    def get(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=30) as r:
            return r.read()
    try:
        rel = json.loads(get(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"))
        new = rel.get("tag_name", "").lstrip("vV")
        assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
        if version_tuple(new) <= version_tuple(APP_VERSION) or "pdfedit.py" not in assets or "pdfedit.py.sha256" not in assets:
            return save_setting("update_checked", today)                 # nothing newer: ask again tomorrow
        want = get(assets["pdfedit.py.sha256"]).decode("ascii", "replace").split()[0].lower()
        data = get(assets["pdfedit.py"])
        if hashlib.sha256(data).hexdigest() != want: return             # damaged: try again next start
        compile(data, "pdfedit.py", "exec")                              # a broken file is never put in place
        if _file_version_of(data) != new: return
        os.makedirs(UPDATE_DIR, exist_ok=True)
        with open(UPDATE_FILE + ".part", "wb") as f: f.write(data)
        os.replace(UPDATE_FILE + ".part", UPDATE_FILE)
        save_setting("update_checked", today)
    except Exception:
        pass

# ---------- fonts from the internet: Google Fonts (since 2010; free fonts, open licences) ----------
# A PDF asking for a font that is neither in it nor on this PC: the font itself (by its name), else its free
# stand-in (SUBSTITUTES), is fetched in the background into the fonts folder. Only the font's name is sent.
FONT_WEB = "https://fonts.googleapis.com/css2"
FONT_RETRY_DAYS = 30    # a font not found is looked up again after this
STANDARD_14 = {"helvetica", "times", "timesroman", "courier", "symbol", "zapfdingbats"}

def missing_font_names(doc):
    """The fonts this PDF asks for without containing them (as named in the PDF; not the standard 14)."""
    out = []
    for page in doc:
        for _, ext, ftype, base, *_ in page.get_fonts():
            name = re.sub(r"^[A-Z]{6}\+", "", base)
            if ext == "n/a" and ftype != "Type3" and name and family_of(name) not in STANDARD_14 and name not in out:
                out.append(name)
    return out

def web_families(name):
    """Google Fonts family names to try for a PDF font name: [(family, stand-in?)] ('OpenSans-Bold': 'Open Sans')."""
    base = re.sub(r"(MT|PS|PSMT)$", "", re.split(r"[-,]", re.sub(r"^[A-Z]{6}\+", "", name))[0])
    for w in sorted(STYLE_WORDS, key=len, reverse=True):
        if base.lower().endswith(w) and len(base) > len(w) + 2: base = base[:-len(w)]
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Za-z])", " ", base).strip()
    out = [(f, False) for f in dict.fromkeys((spaced, base)) if f]
    sub = stand_in(name)
    return out + ([(sub, True)] if sub and norm(sub) not in {norm(f) for f, _ in out} else [])

def fetch_web_font(name):
    """Look the font up on Google Fonts and put it in the fonts folder: (family, style, stand-in?) or None if
    it isn't there. Raises OSError when the internet can't be reached (looked up again another time)."""
    import urllib.request, urllib.error, urllib.parse
    weight, italic = wanted_style(name)
    def get(url):                                         # (an unknown program gets TrueType files)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": f"PdfEdit/{APP_VERSION}"}), timeout=30) as r:
            return r.read()
    for fam, standin in web_families(name):
        for w, it in dict.fromkeys(((weight, italic), (700 if weight >= 600 else 400, italic), (weight, False), (400, False))):
            try:
                css = get(f"{FONT_WEB}?family={urllib.parse.quote(fam)}:ital,wght@{int(it)},{w}").decode("utf-8", "replace")
            except urllib.error.HTTPError:
                continue                                  # (no such family, or not in this weight)
            url = re.search(r"url\((https://fonts\.gstatic\.com/[^)\s]+\.ttf)\)", css)
            if not url: continue
            data = get(url.group(1))
            from io import BytesIO
            from fontTools.ttLib import TTFont
            got = TTFont(BytesIO(data), lazy=True)["name"].getDebugName(1) or ""
            if norm(got) != norm(fam) and not norm(got).startswith(norm(fam)): continue   # (not what was asked for)
            style = style_name(w, it)
            folder = FONT_DIRS[0]; os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, re.sub(r"[^A-Za-z0-9 ]", "", f"{fam} {style}") + ".ttf")
            with open(path + ".part", "wb") as f: f.write(data)
            os.replace(path + ".part", path)
            return fam, style, standin
    return None

def reindex_fonts():
    """Read the font folders again (in the background), after fonts were added."""
    global _sys_fonts
    with _index_lock: _sys_fonts = None
    threading.Thread(target=font_index, daemon=True).start()

def _file_version_of(data):
    m = re.search(rb'^APP_VERSION = "([0-9.]+)"', data[:4000], re.M)
    return m.group(1).decode() if m else None

def install_update_when_closed():
    """Called as PdfEdit closes: put the downloaded pdfedit.py in place (the old one is kept in update\\ as
    pdfedit-previous.py). The next start runs the new version. Nothing is shown. (Windows: it replaces the
    program's own pdfedit.py; Mac: it goes in DATA_DIR, and the app runs it when it is newer than its own.)"""
    v = _update_ready()
    if not v: return
    try:
        target = os.path.join(DATA_DIR, "pdfedit.py")
        prev = os.path.join(UPDATE_DIR, "pdfedit-previous.py")
        import shutil
        if os.path.exists(target): shutil.copy2(target, prev)
        os.replace(UPDATE_FILE, target)
    except Exception:
        pass

def update_installed_note():
    """Removes the note that older versions left after installing an update (updates are silent now)."""
    p = os.path.join(UPDATE_DIR, "installed.txt")
    try:
        with open(p, encoding="ascii") as f: v = f.read().strip()
        os.remove(p)
        return f"PdfEdit was updated to version {v}." if v else None
    except OSError:
        return None

# ---------- window placement ----------
def screen_area(win):
    """(x, y, width, height) of the usable part of the screen the PdfEdit window is on (Windows: without the
    taskbar, on the right monitor); elsewhere the whole screen."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
            top = win.winfo_toplevel()
            hwnd = int(top.wm_frame(), 16) or top.winfo_id()
            mon = ctypes.windll.user32.MonitorFromWindow(wintypes.HWND(hwnd), 1)   # 1 = nearest monitor
            mi = MONITORINFO(); mi.cbSize = ctypes.sizeof(MONITORINFO)
            if ctypes.windll.user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                r = mi.rcWork
                return r.left, r.top, r.right - r.left, r.bottom - r.top
        except Exception:
            pass
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()

def center_on_screen(d, owner, width=None, height=None, move_only=False):
    """Place window d in the middle of the screen (the one the PdfEdit window is on), title bar included."""
    d.update_idletasks()
    w, h = width or d.winfo_reqwidth(), height or d.winfo_reqheight()
    sx, sy, sw, sh = screen_area(owner)
    edge, title = 0, 0
    if d.winfo_ismapped():                               # Windows' title bar and edge, once the window shows
        edge = max(0, d.winfo_rootx() - d.winfo_x()); title = max(0, d.winfo_rooty() - d.winfo_y())
    w, h = min(w, sw - 2 * edge), min(h, sh - title - edge)
    x, y = sx + (sw - w - 2 * edge) // 2, sy + (sh - h - title - edge) // 2
    d.geometry(f"{w}x{h}+{x}+{y}" if (width or height) and not move_only else f"+{x}+{y}")

# ---------- dialog windows: deep maroon frame and title bar, no icon ----------
DIALOG_COLOR = "#6B111A"               # PdfEdit deep maroon: frame, window edge and title bar of every dialog
DIALOG_FRAME = 3                       # frame thickness inside the window (pixels)
HOVER_BG = "#F2E3E5"                   # mouse over a button: soft maroon background (text in DIALOG_COLOR)
PRESS_BG = "#E6CDD1"                   # while a button is pressed
# the look of every window (top bar, tool panel, pop-ups): one set of colours
TEXT = "#2A2627"                       # normal text
MUTED = "#6E6A6B"                      # notes, explanations
BORDER = "#D9D3D4"                     # boxes and buttons: thin outline (maroon while typing in a box)
SOFT_BG = "#FAF8F8"                    # button strip at the bottom of a window, grouped options
BUTTON_BG = "#ECE7E8"                  # pop-up buttons other than the main one (Windows draws no outline round them)
PRIMARY_HOVER, PRIMARY_PRESS = "#560D15", "#440A10"   # the main (maroon) button under the mouse / pressed
ERROR, SUCCESS, WARNING = "#B3261E", "#2E7D4F", "#A15C00"
FRAME_BLUE = "#2a7de1"                 # the frame round a text or picture under the mouse
GREYS = {"#333": "#3A3637", "#333333": "#3A3637", "#444": "#4A4546", "#444444": "#4A4546",
         "#555": MUTED, "#555555": MUTED, "#777": "#857F80", "#777777": "#857F80"}   # old greys -> warm greys

def _colorref(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return b << 16 | g << 8 | r                          # Windows COLORREF: 0x00BBGGRR

def style_window(win, remove_icon=True):
    """Windows 11: title bar and window edge in the dialog colour, white title text (Windows 10 ignores this,
    PdfEdit's own frame still shows). remove_icon: no icon in the title bar (windows with a taskbar button
    keep theirs, Windows shows it on the taskbar)."""
    if sys.platform != "win32": return
    try:
        import ctypes
        from ctypes import wintypes
        hwnd = wintypes.HWND(int(win.wm_frame(), 16))
        dwm = ctypes.windll.dwmapi
        for attr, value in ((34, _colorref(DIALOG_COLOR)), (35, _colorref(DIALOG_COLOR)), (36, _colorref("#FFFFFF"))):
            v = ctypes.c_int(value)                          # 34 border, 35 title bar, 36 title text
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        if remove_icon:
            u = ctypes.windll.user32
            u.SetWindowLongW(hwnd, -20, u.GetWindowLongW(hwnd, -20) | 0x1)   # dialog frame: no title bar icon
            u.SendMessageW(hwnd, 0x80, 0, 0); u.SendMessageW(hwnd, 0x80, 1, 0)   # drop the small and big icon
            u.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x1 | 0x2 | 0x4 | 0x20)       # redraw the frame
    except Exception:
        pass

def family_previews():
    """For each font family: (name Tk can draw it with, symbol font?) - from the first font file of the family."""
    out = {}
    for e in sorted(font_index(), key=lambda e: e["italic"]):   # (an upright face of each entry first)
        f = e.get("listname")
        if f and f not in out: out[f] = (e.get("gdi") or f, e.get("symbol", False))
    out.update(_extra_previews)
    return out

_private_fonts = False
def load_private_fonts():
    """Make the fonts in PdfEdit's fonts folder usable by the window (only inside PdfEdit, nothing is installed),
    so the font list can show them. Once."""
    global _private_fonts
    if _private_fonts: return
    _private_fonts = True
    try:
        for root, _, files in os.walk(FONT_DIRS[0]):
            for f in files:
                if f.lower().endswith(FONT_EXTS): use_font_file(os.path.join(root, f))
    except Exception:
        pass


class FontPicker(tk.Frame):
    """Looks like a drop-down list of fonts; the open list shows each font name written in that font.
    var: StringVar with the chosen name. first: names (like 'Arial  (current)') that stand for another
    family: {shown name: family to draw it in}."""
    ROWS = 14

    def __init__(self, parent, var, values, ui_font, first=None, width=26):
        super().__init__(parent, bd=1, relief="solid", bg="white", cursor="hand2")
        self.var, self.values, self.ui_font, self.first = var, list(values), ui_font, first or {}
        self.lab = tk.Label(self, textvariable=var, font=ui_font, bg="white", anchor="w", width=width, padx=4, takefocus=1)
        self.lab.pack(side="left", fill="x", expand=True)
        for key, step in (("<Up>", -1), ("<Down>", 1)):    # closed too: the arrow keys go to the next font
            self.lab.bind(key, lambda e, step=step: self.step(step))
        self.arrow = tk.Label(self, text="\u25be", font=ui_font, bg="white", padx=4)
        self.arrow.pack(side="right")
        for w in (self, self.lab, self.arrow): w.bind("<Button-1>", lambda e: self.open_safely())
        self.fonts, self.pop = {}, None              # (a None in values is the separator line)
        self.size = abs(ui_font.actual()["size"]) + 2

    def tk_family(self, name):
        """The family Tk can show this font with, or None (not on the computer, or a symbol font)."""
        f, own = self.font_of(name)
        return f.actual()["family"] if own else None

    def font_of(self, name):
        """(Tk font to write this name in, written in its own font?)"""
        if name not in self.fonts:
            load_private_fonts()
            fam = self.first.get(name, name)
            if not hasattr(FontPicker, "_tk"):
                FontPicker._tk = {f.lower() for f in tkfont.families()}; FontPicker._prev = family_previews()
            gdi, symbol = FontPicker._prev.get(fam, (fam, False))
            alike = {"times": "Times New Roman", "timesroman": "Times New Roman", "helvetica": "Arial",
                     "arial": "Arial", "courier": "Courier New", "symbol": "Symbol"}.get(norm(fam), "")   # standard PDF fonts
            pick = next((n for n in (gdi, fam, alike) if n and n.lower() in FontPicker._tk), None)
            self.fonts[name] = ((tkfont.Font(family=pick, size=self.size), True) if pick and not symbol
                                else (self.ui_font, False))
        return self.fonts[name]

    def open_safely(self):
        """Open the list; if anything goes wrong, say so (instead of nothing happening)."""
        try:
            self.open()
        except Exception as ex:
            import traceback
            try:
                if self.pop: self.pop.destroy()
            except tk.TclError: pass
            self.pop = None
            app = self._root()
            if hasattr(app, "error"):
                app.error("Font list", f"The font list could not open:\n{ex}\n\n{traceback.format_exc(limit=3)}",
                          parent=self.winfo_toplevel())
        return "break"

    def open(self):
        if self.pop: return self.close()
        load_private_fonts()
        top = self.winfo_toplevel()
        p = self.pop = tk.Toplevel(self); p.withdraw(); p.overrideredirect(True)   # (not "transient": on Windows that
                                                          # can hide a frameless window behind its owner)
        fr = tk.Frame(p, bd=0, bg="white", highlightthickness=1, highlightbackground=BORDER); fr.pack(fill="both", expand=True)
        self.rowh = rh = int(tkfont.Font(family=self.ui_font.actual()["family"], size=self.size).metrics("linespace") * 1.55)
        w = max(self.winfo_width(), self.ui_font.measure("0") * 34)
        below = self.winfo_screenheight() - (self.winfo_rooty() + self.winfo_height()) - 50   # (taskbar)
        above = self.winfo_rooty() - 10
        rows = min(self.ROWS, len(self.values))
        up = rh * rows > below and above > below          # no room below: the list opens upwards
        rows = max(3, min(rows, int((above if up else below) // rh)))
        cv = self.cv = tk.Canvas(fr, width=w, height=rh * rows, bg="white",
                                 highlightthickness=0, yscrollincrement=1)
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.scroll)
        cv.configure(yscrollcommand=lambda a, b: (sb.set(a, b), self.draw()),
                     scrollregion=(0, 0, w, rh * len(self.values)))
        sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
        p.geometry(f"+{self.winfo_rootx()}+{self.winfo_rooty() - rh * rows - 2 if up else self.winfo_rooty() + self.winfo_height()}")
        self.rows = rows
        self.hot = self.values.index(self.var.get()) if self.var.get() in self.values else 0
        self.drawn = set(); p.update_idletasks()
        cv.yview_moveto(max(0, self.hot - rows // 2) / max(1, len(self.values)))
        self.draw()
        cv.bind("<Motion>", lambda e: self.values[min(len(self.values) - 1, int(cv.canvasy(e.y) // rh))] is not None
                and self.hover_to(int(cv.canvasy(e.y) // rh)))
        cv.bind("<Button-1>", lambda e: self.choose(int(cv.canvasy(e.y) // rh)))
        for wdg in (cv, p):
            wdg.bind("<MouseWheel>", lambda e: self.scroll("scroll", -1 if e.delta > 0 else 1, "units"))
            wdg.bind("<Button-4>", lambda e: self.scroll("scroll", -1, "units"))
            wdg.bind("<Button-5>", lambda e: self.scroll("scroll", 1, "units"))
        self.was = self.var.get()                          # (closed without choosing: back to it)
        p.bind("<Up>", lambda e: self.key_to(self.hot - 1, -1)); p.bind("<Down>", lambda e: self.key_to(self.hot + 1, 1))
        p.bind("<Prior>", lambda e: self.key_to(self.hot - self.rows)); p.bind("<Next>", lambda e: self.key_to(self.hot + self.rows))
        p.bind("<Return>", lambda e: self.choose(self.hot)); p.bind("<Escape>", lambda e: self.close())
        p.bind("<Key>", self.jump)
        p.bind("<Button-1>", lambda e: self.close() if e.widget is p else None)    # a click outside the list
        self.old_grab = top.grab_current()
        p.deiconify(); p.lift()
        try: p.attributes("-topmost", True)               # above the window it belongs to
        except tk.TclError: pass
        p.update_idletasks(); self.grab_list(5)
        cv.bind("<Configure>", lambda e: self.draw())      # drawn again once it really is on screen
        cv.yview_moveto(max(0, self.hot - rows // 2) / max(1, len(self.values))); self.draw()

    def grab_list(self, tries):
        """Send the mouse and keys to the open list. Windows refuses until the list is on screen: try again."""
        if not self.pop: return
        try:
            self.pop.focus_force(); self.pop.grab_set()
        except tk.TclError:
            if tries > 0: self.pop.after(30, lambda: self.grab_list(tries - 1))

    def scroll(self, *a):
        if a[0] == "scroll" and a[2] == "units": self.cv.yview_scroll(int(a[1]) * self.rowh * 3, "units")
        else: self.cv.yview(*a)

    def draw(self):
        """Draw the rows that can be seen (only those: there can be hundreds of fonts)."""
        if not self.pop: return
        cv, rh = self.cv, self.rowh
        a = int(cv.canvasy(0) // rh); b = int((cv.canvasy(0) + cv.winfo_height()) // rh) + 1
        for k in range(max(0, a), min(len(self.values), b + 1)):
            if k in self.drawn: continue
            self.drawn.add(k); name = self.values[k]
            if name is None:                                 # the line between the document's fonts and the rest
                cv.create_line(8, k * rh + rh / 2, 4000, k * rh + rh / 2, fill=BORDER, tags="sep"); continue
            f, own = self.font_of(name)
            cv.create_rectangle(0, k * rh, 4000, (k + 1) * rh, outline="", fill="white", tags=(f"bg{k}", "bg"))
            cv.create_text(10, k * rh + rh / 2, text=name, font=f, anchor="w", fill=TEXT if own else MUTED, tags=f"t{k}")
        self.paint_hot()

    def paint_hot(self):
        self.cv.itemconfigure("bg", fill="white"); self.cv.itemconfigure(f"bg{self.hot}", fill=HOVER_BG)

    def set_hot(self, k, see=True, step=1):
        k = max(0, min(len(self.values) - 1, k))
        if self.values[k] is None:                           # never on the separator
            k = k + step if 0 <= k + step < len(self.values) else k - step
        self.hot = k
        if see:
            rh, top_, h = self.rowh, self.cv.canvasy(0), self.cv.winfo_height()
            if k * rh < top_: self.cv.yview_moveto(k * rh / (rh * len(self.values)))
            elif (k + 1) * rh > top_ + h: self.cv.yview_moveto(((k + 1) * rh - h) / (rh * len(self.values)))
        self.draw(); self.paint_hot()

    def step(self, step):
        """The previous / next font (the separator line skipped), chosen at once: the text shows it."""
        k = self.values.index(self.var.get()) if self.var.get() in self.values else 0
        k = max(0, min(len(self.values) - 1, k + step))
        if self.values[k] is None: k = max(0, min(len(self.values) - 1, k + step))
        if self.values[k] is not None: self.var.set(self.values[k])
        return "break"

    def key_to(self, k, step=1):
        """The keys move through the list and the font is shown as they go (the text shows it at once)."""
        self.set_hot(k, step=step); self.var.set(self.values[self.hot])

    def hover_to(self, k):
        """The mouse over a font: the text shows it at once."""
        if k != self.hot: self.set_hot(k, see=False); self.var.set(self.values[self.hot])

    def jump(self, e):
        """Typing a letter goes to the next font starting with it."""
        c = (e.char or "").lower()
        if not c.isalnum(): return
        n = len(self.values)
        for d in range(1, n + 1):
            k = (self.hot + d) % n
            if self.values[k] and self.values[k].lower().startswith(c): return self.key_to(k)

    def choose(self, k):
        if 0 <= k < len(self.values):
            if self.values[k] is None: return             # (the separator)
            self.was = self.values[k]                      # chosen: kept
        self.close()

    def close(self):
        """Close the list: the chosen font stays; closed without choosing (Esc, a click outside), the font from
        before it opened comes back."""
        if not self.pop: return
        self.var.set(self.was)
        try: self.pop.grab_release()
        except tk.TclError: pass
        self.pop.destroy(); self.pop = None
        if self.old_grab:
            try: self.old_grab.grab_set()
            except tk.TclError: pass
        self.lab.focus_set()


class Dialog(tk.Toplevel):
    """Every PdfEdit window that opens on top: deep maroon frame (and on Windows 11 title bar and edge)."""
    def __init__(self, master=None, **kw):
        kw.setdefault("highlightthickness", DIALOG_FRAME)
        kw.setdefault("highlightbackground", DIALOG_COLOR); kw.setdefault("highlightcolor", DIALOG_COLOR)
        super().__init__(master, **kw)
        self._styled = False
        try: self.attributes("-alpha", 0.0)              # invisible until it's in the middle (no flash top left)
        except tk.TclError: pass
        self.geometry("+-30000+-30000")                  # and off-screen, should a system ignore the invisibility
        self.bind("<Map>", self._style, add="+")
        self.bind("<Escape>", lambda e: self.destroy())  # Esc = Cancel (a window can bind its own)

    def show(self, focus=None):
        """Open modal in the middle of the screen, typing going to focus (a box: its text selected);
        returns when the window is closed."""
        app = self._root()
        center_on_screen(self, app)
        if focus is not None:
            focus.focus_set()
            if isinstance(focus, (tk.Entry, tk.Spinbox)): focus.selection_range(0, "end")
        self.grab_set(); app.wait_window(self)

    def _style(self, e=None):
        if e is not None and e.widget is not self: return
        if not self._styled:
            self._styled = True
            style_window(self, remove_icon=bool(self.wm_transient()))   # own taskbar button: keep the icon
            app = self._root()
            if hasattr(app, "theme_window"):
                try: app.theme_window(self)                # white, warm grey text, PdfEdit buttons and boxes
                except tk.TclError: pass
        self.after_idle(self._reveal)                    # always in the middle of the screen when it appears
    def _reveal(self):
        if not self.winfo_exists(): return
        self.center(); self.update_idletasks()           # moved (and coloured) first...
        try: self.attributes("-alpha", 1.0)              # ...then shown
        except tk.TclError: pass
    def center(self):
        """Middle of the screen, at the window's current size (title bar included)."""
        if not self.winfo_exists(): return
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1 or h <= 1: w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        center_on_screen(self, self.master.winfo_toplevel() if self.master else self, width=w, height=h, move_only=True)

# ---------- tooltips: what a button or menu item does (mouse still on it for 3 seconds) ----------
# ---------- tool icons (drawn from simple outline paths, sharp at any screen scale) ----------
TOOL_ICONS = {
    "find": "M10.5 4a6.5 6.5 0 1 0 0 13a6.5 6.5 0 1 0 0-13zM15.5 15.5L20 20",
    "up": "M12 19V5M6 11l6-6 6 6", "down": "M12 5v14M6 13l6 6 6-6",
    "Read Text": "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 9h8M12 9v7",
    "Fit": "M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5",          # (the zoom control's Fit: four corners of a square)
    "Add Text": "M5 6h14M12 6v13M9 19h6", "Copy Area": "M8 8h11v11H8zM5 16V5h11",
    "Erase": "M15 4l5 5-9 9H7l-3-3zM12 7l5 5",
    "Smart Erase": "M15 4l5 5-9 9H7l-3-3zM12 7l5 5M20 16l.8 1.7 1.7.8-1.7.8L20 21l-.8-1.7-1.7-.8 1.7-.8z",
    "Remove Watermark": "M12 3c4 5 6 8 6 11a6 6 0 0 1-12 0c0-3 2-6 6-11z",
    "Blend": "M9 8a5 5 0 1 0 0 10a5 5 0 1 0 0-10zM15 6a5 5 0 1 0 0 10a5 5 0 1 0 0-10z",
    "Rotate Left": "M4 8V3m0 5h5M4.5 8A8 8 0 1 1 6 18", "Rotate Right": "M20 8V3m0 5h-5M19.5 8A8 8 0 1 0 18 18",
    "Auto Rotate": "M4 12a8 8 0 0 1 14-5l2 2M20 12a8 8 0 0 1-14 5l-2-2M20 4v5h-5M4 20v-5h5",
    "Deskew": "M6 18L10 5h9l-4 13z", "Delete": "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13",
    "Export": "M14 3h-8v18h12V7zM14 3v4h4M12 10v7M9 14l3 3 3-3",
    "Organize": "M4 4h6v7H4zM14 4h6v7h-6zM4 15h6v5H4zM14 15h6v5h-6z",
    "Clean Background": "M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1",
    "Greyscale": "M4 4h16v16H4zM4 12h16M12 4v16", "Black & White": "M4 4h16v16H4zM4 20L20 4",
    "Shrink": "M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5",
    "Add Image": "M4 5h16v14H4zM4 16l5-5 4 4 2-2 5 5M15.5 9v.1",
    "rotate_free": "M19 12a7 7 0 1 1-2.05-4.95M19 4v4h-4",
    "Transform": "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M9 9h6v6H9z",
    "Crop": "M6 2v16h16M2 6h16v16",
    "pick": "M15 4.5l4.5 4.5M17 6.5l-9 9-3.5 1 1-3.5 9-9M4 20l1.5-1.5",
    "original": "M12 3.5a8.5 8.5 0 1 0 0 17a8.5 8.5 0 1 0 0-17M12 3.5v17M12 7h4M12 10.5h5.5M12 14h5M12 17.5h3", "Flatten": "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5",
    "Unlock": "M6 11h12v10H6zM9 11V7a3 3 0 0 1 6 0", "Protect": "M6 11h12v10H6zM9 11V7a3 3 0 0 1 6 0v4M12 15v2",
    "Fill in": "M4 20h4L19 9l-4-4L4 16zM13 7l4 4", "close": "M6 6l12 12M18 6L6 18", "eye": "M2 12A11.5 11.5 0 0 1 22 12A11.5 11.5 0 0 1 2 12ZM12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6", "Sanitize": "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM9 12l2 2 4-4",
    "pin": "M9 4h6l-1 6 4 4H6l4-4zM12 14v7",
    "lock_open": "M6 11h12v10H6zM9 11V7a3 3 0 0 1 6 0", "lock_closed": "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4",
    "undo": "M9 14L4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3", "redo": "M15 14l5-5-5-5M20 9H9a5 5 0 0 0 0 10h3",
    "open": "M3 7h6l2 2h10v10H3z", "file": "M14 3H6v18h12V7zM14 3v4h4", "tick": "M5 12.5l4.5 4.5L19 7", "save": "M5 4h11l3 3v13H5zM8 4v5h7V4M8 20v-6h8v6",
    "print": "M7 9V4h10v5M6 18H4v-8h16v8h-2M7 14h10v6H7z", "pages": "M5 3h10l4 4v14H5zM15 3v4h4",
    "minus": "M5 12h14", "plus": "M12 5v14M5 12h14", "back": "M15 6l-6 6 6 6", "menu": "M6 9l6 6 6-6", "scan": "M4 15h16v5H4zM7 15l3-11h7",
    "info": "M12 11v6M12 7.5v.01M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18z", "text_size": "M4 18L9 6l5 12M6 14h6M15 18l3-7 3 7",
    "copy": "M8 8h12v12H8zM4 16V4h12", "star": "M12 4l2.5 5.2 5.5.8-4 3.9 1 5.6-5-2.7-5 2.7 1-5.6-4-3.9 5.5-.8z",
}

def _icon_polylines(d):
    """Outline path (M L H V C A Z, absolute and relative) -> list of point lists, in a 24 x 24 box."""
    toks = re.findall(r"[MmLlHhVvCcAaZz]|-?\d*\.?\d+(?:e-?\d+)?", d)
    out, cur, x, y, sx, sy, cmd, i = [], None, 0.0, 0.0, 0.0, 0.0, None, 0
    def num():
        nonlocal i
        v = float(toks[i]); i += 1; return v
    while i < len(toks):
        if re.match(r"[A-Za-z]", toks[i]): cmd = toks[i]; i += 1
        elif cmd is None: i += 1; continue
        rel, c = cmd.islower(), cmd.upper()
        if c == "Z":
            if cur: cur.append((sx, sy))
            x, y = sx, sy; cur = None; continue
        if c == "M":
            nx, ny = num(), num()
            if rel: nx, ny = x + nx, y + ny
            x, y, sx, sy = nx, ny, nx, ny; cur = [(x, y)]; out.append(cur)
            cmd = "l" if rel else "L"; continue
        if cur is None: cur = [(x, y)]; out.append(cur)
        if c == "L":
            nx, ny = num(), num()
            if rel: nx, ny = x + nx, y + ny
            x, y = nx, ny; cur.append((x, y))
        elif c == "H":
            nx = num(); x = x + nx if rel else nx; cur.append((x, y))
        elif c == "V":
            ny = num(); y = y + ny if rel else ny; cur.append((x, y))
        elif c == "C":
            p = [num() for _ in range(6)]
            if rel: p = [p[k] + (x if k % 2 == 0 else y) for k in range(6)]
            x0, y0 = x, y
            for k in range(1, 13):
                t = k / 12; u = 1 - t
                cur.append((u**3*x0 + 3*u*u*t*p[0] + 3*u*t*t*p[2] + t**3*p[4], u**3*y0 + 3*u*u*t*p[1] + 3*u*t*t*p[3] + t**3*p[5]))
            x, y = p[4], p[5]
        elif c == "A":
            rx, _, _, large, sweep, nx, ny = num(), num(), num(), num(), num(), num(), num()
            if rel: nx, ny = x + nx, y + ny
            r = max(rx, 1e-6); dx, dy = (nx - x) / 2, (ny - y) / 2
            h = math.hypot(dx, dy); r = max(r, h)
            mx, my = (x + nx) / 2, (y + ny) / 2
            off = math.sqrt(max(0.0, r*r - h*h)) * (1 if bool(large) != bool(sweep) else -1)
            cx, cy = (mx - off * dy / h, my + off * dx / h) if h else (x, y)
            a0, a1 = math.atan2(y - cy, x - cx), math.atan2(ny - cy, nx - cx)
            da = a1 - a0
            if sweep and da < 0: da += 2 * math.pi
            if not sweep and da > 0: da -= 2 * math.pi
            if h < 1e-9: da = 2 * math.pi if sweep else -2 * math.pi
            steps = max(6, int(abs(da) * 10))
            for k in range(1, steps + 1):
                a = a0 + da * k / steps; cur.append((cx + r * math.cos(a), cy + r * math.sin(a)))
            x, y = nx, ny
        else:
            i += 1
    return out

class MacButton(tk.Label):
    """A Mac draws Tk's buttons itself and ignores their colours: there this label stands in for tk.Button (the
    same options, command and invoke), so the buttons look as on Windows."""
    OWN = ("command", "overrelief", "default", "repeatdelay", "repeatinterval")

    def __init__(self, master=None, cnf={}, **kw):
        kw = {**cnf, **kw}
        self.own = {k: kw.pop(k, "") for k in self.OWN}
        super().__init__(master, **kw)
        if not self.bind_class("MacButton"):
            def press(e):
                b = e.widget
                if str(b.cget("state")) != "disabled": b.down = True; b.config(state="active")
            def release(e):
                b = e.widget
                if not getattr(b, "down", False): return
                b.down = False
                if str(b.cget("state")) == "active": b.config(state="normal")
                if 0 <= e.x < b.winfo_width() and 0 <= e.y < b.winfo_height(): b.invoke()
            self.bind_class("MacButton", "<ButtonPress-1>", press)
            self.bind_class("MacButton", "<ButtonRelease-1>", release)
            self.bind_class("MacButton", "<space>", lambda e: e.widget.invoke())
        self.bindtags((self.bindtags()[0], "MacButton") + self.bindtags()[1:])

    def winfo_class(self): return "Button"

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, str): return (cnf, "", "", "", self.own[cnf]) if cnf in self.OWN else super().configure(cnf)
        kw = {**(cnf or {}), **kw}
        self.own.update({k: kw.pop(k) for k in self.OWN if k in kw})
        return super().configure(**kw) if kw or cnf is None else None
    config = configure

    def cget(self, key): return self.own[key] if key in self.OWN else super().cget(key)
    __getitem__ = cget

    def invoke(self):
        if str(self.cget("state")) != "disabled" and self.own["command"]: return self.own["command"]()

if MAC: tk.Button = MacButton

class PillButton(tk.Canvas):
    """A button drawn to the design: nothing behind it until the mouse is on it, then a rounded soft-maroon
    background (darker while pressed); on (a tool in use, Tools pinned): solid maroon with white. An icon and / or
    a text, side by side (stacked: the icon above, as in the Tools grid), centred or from the left (align "w")."""
    _shapes = {}
    @staticmethod
    def shape(w, h, r, col, top=0):
        key = (w, h, r, col, top)
        if key not in PillButton._shapes: PillButton._shapes[key] = tk.PhotoImage(data=rounded_png(w, h, r, col, top))
        return PillButton._shapes[key]
    def __init__(self, parent, command, text="", font=None, fg=TEXT, icon=None, icon_fg=None, bg=BAR_BG,
                 stacked=False, align="c", rest=None, soft=False):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.command, self.text, self.font, self.fg, self.icon, self.rest = command, text, font, fg, icon, rest
        self.icon_fg, self.stacked, self.align, self.state_, self.on = icon_fg or fg, stacked, align, None, False
        self.soft = soft                                   # (on: soft maroon with maroon words, not solid maroon)
        self.bind("<Enter>", lambda e: self.paint("hover")); self.bind("<Leave>", lambda e: self.paint(None))
        self.bind("<ButtonPress-1>", lambda e: self.paint("press"))
        self.bind("<ButtonRelease-1>", self.release)
    def cget(self, key):                                   # (its text and icon, as a tk.Button's)
        return self.text if key == "text" else (self.icon or "") if key == "image" else super().cget(key)
    def invoke(self):
        if self.command: self.command()
    def layout(self, radius, pad=(0, 0), size=None, icon_px=18, gap=7, stroke=1.7):
        """pad: (left/right, top/bottom) round the icon and text; size: (w, h) of the button (else their size)."""
        f, t = self.font, self.text
        tw, th = (f.measure(t), f.metrics("linespace")) if t else (0, 0)
        ip = icon_px if self.icon else 0
        cw, ch = (max(ip, tw), ip + (gap if ip and t else 0) + th) if self.stacked else (ip + (gap if ip and t else 0) + tw, max(ip, th))
        w, h = size or (cw + 2 * pad[0], ch + 2 * pad[1])
        self.config(width=w, height=h); self.delete("all")
        self.bgs = {k: self.shape(w, h, radius, c) for k, c in (("hover", HOVER_BG), ("press", PRESS_BG),
                                                                 ("on", HOVER_BG if self.soft else DIALOG_COLOR),
                                                                 ("rest", self.rest)) if c}
        on = DIALOG_COLOR if self.soft else "#FFFFFF"
        self.icons = {k: icon_photo(self.icon, ip, c, stroke) for k, c in (("rest", self.icon_fg), ("hover", DIALOG_COLOR),
                                                                             ("on", on))} if ip else {}
        self.create_image(0, 0, anchor="nw", tags="bg", state="hidden")
        x = pad[0] if self.align == "w" else (w - cw) // 2
        if self.stacked:
            y = (h - ch) // 2
            if ip: self.create_image(w // 2, y, anchor="n", tags="ic")
            if t: self.create_text(w / 2, y + ip + (gap if ip else 0), anchor="n", text=t, font=f, tags="fg")
        else:
            if ip: self.create_image(x, (h - ip) // 2, anchor="nw", tags="ic")
            if t: self.create_text(x + ip + (gap if ip else 0), h / 2 - text_lift(self, f), anchor="w", text=t, font=f, tags="fg")
        self.paint(self.state_)
    def set_on(self, on):
        self.on = on; self.paint(self.state_)
    def paint(self, state):
        self.state_ = state
        if not self.find_withtag("bg"): return
        look = "on" if self.on else state or ("rest" if self.rest else None)
        if look: self.itemconfigure("bg", image=self.bgs["hover" if look == "hover" else look], state="normal")
        else: self.itemconfigure("bg", state="hidden")
        self.itemconfigure("fg", fill=(DIALOG_COLOR if self.soft else "#FFFFFF") if self.on else DIALOG_COLOR if state else self.fg)
        if self.icons: self.itemconfigure("ic", image=self.icons["on" if self.on else "hover" if state else "rest"])
    def release(self, e):
        inside = 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height()
        self.paint("hover" if inside else None)
        if inside and self.command: self.command()

SMOOTH = 4                     # icons and shapes are drawn this many times larger, then reduced: smooth edges

def rgba(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) + (255,)

def drawn_png(w, h, draw, gap=0, tall=0, lead=0):
    """PNG data of a small picture w x h: draw(ImageDraw, k) draws it k = SMOOTH times larger, then it is reduced;
    gap / lead: empty pixels added on the right (space before a text beside it) / on the left; tall: the height
    with empty rows above and below it (a menu row as tall as a tool panel row)."""
    from PIL import Image, ImageDraw
    import io
    k = SMOOTH; im = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
    draw(ImageDraw.Draw(im), k)
    im = im.resize((w, h), Image.LANCZOS)
    if gap or lead or tall > h:
        wide = Image.new("RGBA", (lead + w + gap, max(h, tall)), (0, 0, 0, 0)); wide.paste(im, (lead, max(0, tall - h) // 2))
        im = wide
    b = io.BytesIO(); im.save(b, "PNG")
    return b.getvalue()

def draw_path(dr, path, scale, colour, width):
    """An SVG path (24 x 24 grid) as lines with round ends."""
    col = rgba(colour)
    for line in _icon_polylines(path):
        pts = [(x * scale, y * scale) for x, y in line]
        if len(pts) > 1: dr.line(pts, fill=col, width=width, joint="curve")
        for qx, qy in (pts[0], pts[-1]):
            dr.ellipse((qx - width / 2, qy - width / 2, qx + width / 2, qy + width / 2), fill=col)

class Slider(tk.Canvas):
    """A maroon slider from lo to hi with named marks that hold the knob a little: drag or click it, or use
    the arrow keys. .value is the number (shown with unit); the line is maroon from origin (default lo) to the
    knob; command() runs after each change. .on = False greys it out (a click then goes to whatever else is bound).
    text(v): words shown in place of the number (wide: the widest of them, for room)."""
    def __init__(self, parent, font, bold, value, marks, command, lo=1, hi=100, origin=None, unit="", chars=50,
                 text=None, wide=""):
        self.k = k = max(1.0, font.metrics("linespace") / 17)
        self.W = round(font.measure("0") * chars)
        self.font, self.bold, self.value, self.marks, self.command = font, bold, value, marks, command
        self.on = True
        self.lo, self.hi, self.origin, self.unit = lo, hi, lo if origin is None else origin, unit
        if text: self.shown = text
        room = max([bold.measure(self.shown(v)) for v in (lo, hi, -abs(hi))] + [bold.measure(wide)])
        super().__init__(parent, width=self.W + round(8 * k) + room + 4, height=round(font.metrics("linespace") * 2.9),
                         highlightthickness=0, takefocus=1, cursor="hand2")
        self.x0, self.x1, self.y = round(10 * k), self.W - round(10 * k), round(12 * k)
        self.bind("<Button-1>", lambda e: (self.focus_set(), self.drag(e))); self.bind("<B1-Motion>", self.drag)
        for key, step in (("<Left>", -1), ("<Right>", 1), ("<Down>", -1), ("<Up>", 1), ("<Prior>", 10), ("<Next>", -10)):
            self.bind(key, lambda e, s=step: self.set(self.value + s))
        self.draw()

    def xq(self, v): return self.x0 + (self.x1 - self.x0) * (v - self.lo) / (self.hi - self.lo)

    def shown(self, v):
        """The number as shown: with its unit, and + / \u2212 when the slider goes below 0."""
        return f"{'+' if self.lo < 0 and v > 0 else chr(0x2212) if v < 0 else ''}{abs(v)}{self.unit}"

    def draw(self):
        k, y, q, F = self.k, self.y, self.value, self.font
        self.delete("all")
        self.create_line(self.x0, y, self.x1, y, width=round(4 * k), fill=BORDER, capstyle="round")
        c = DIALOG_COLOR if self.on else "#C9C2C3"
        self.create_line(self.xq(self.origin), y, self.xq(q), y, width=round(4 * k), fill=c, capstyle="round")
        r = round(9 * k)
        self.create_oval(self.xq(q) - r, y - r, self.xq(q) + r, y + r, fill="white", outline=c, width=max(2, round(2 * k)))
        self.create_text(self.W + round(8 * k), y, text=self.shown(q) if self.on else "", font=self.bold, fill=c, anchor="w")
        near = min((m for m, _ in self.marks), key=lambda m: abs(m - q))
        for m, name in self.marks:
            self.create_line(self.xq(m), y + round(13 * k), self.xq(m), y + round(17 * k), fill="#B5AEAF")
            half = F.measure(name) / 2                    # (a name at the very start begins there)
            self.create_text(self.xq(m) - (min(0, self.xq(m) - half)), y + round(17 * k) + F.metrics("linespace") * 0.65,
                             text=name, font=F, fill=DIALOG_COLOR if self.on and m == near and abs(m - q) <= 5 else MUTED)

    def set(self, v):
        v = max(self.lo, min(self.hi, int(round(v))))
        if v != self.value: self.value = v; self.draw(); self.command()

    def drag(self, e):
        if not self.on: return
        m = min((m for m, _ in self.marks), key=lambda m: abs(self.xq(m) - e.x))
        self.set(m if abs(self.xq(m) - e.x) <= 4 * self.k else self.lo + (e.x - self.x0) / (self.x1 - self.x0) * (self.hi - self.lo))

def tool_icon(name, px, rgb, stroke=1.7, gap=0, tall=0, lead=0):
    """A tool's icon as PNG data, px pixels square, drawn in rgb ('#rrggbb'); gap / lead: empty pixels after /
    before it; tall: its height with space above and below (drawn_png)."""
    def draw(dr, k):
        f = px * k / 24; draw_path(dr, TOOL_ICONS[name], f, rgb, max(1, round(stroke * f)))
    return drawn_png(px, px, draw, gap, tall, lead)

_ICON_PHOTOS = {}
def icon_photo(name, px, rgb, stroke=1.7, tall=0, lead=0, gap=0):
    """A tool's icon as a Tk picture (kept: the same icon in the same colour and size is made once); tall, lead and
    gap as in tool_icon."""
    key = (name, px, rgb, stroke, tall, lead, gap)
    if key not in _ICON_PHOTOS: _ICON_PHOTOS[key] = tk.PhotoImage(data=tool_icon(name, px, rgb, stroke, gap, tall, lead))
    return _ICON_PHOTOS[key]

def rounded_png(w, h, r, fill, top=0):
    """A rounded rectangle w x h (corner radius r) in fill colour, as PNG data; top: empty rows above it."""
    return drawn_png(w, h + top, lambda dr, k: dr.rounded_rectangle((0, top * k, w * k - 1, (h + top) * k - 1), radius=r * k,
                                                                    fill=rgba(fill)))

def fit_text(text, font, width):
    """text, or (when wider than width px) its start and end with an ellipsis between: "ENTA 1890...UAE.pdf"."""
    if font.measure(text) <= width: return text
    tail = text[-min(12, len(text) // 3):]
    head = text[:-len(tail)]
    while head and font.measure(head + "\u2026" + tail) > width: head = head[:-1]
    return (head.rstrip() + "\u2026" + tail) if head else "\u2026" + tail

def text_lift(widget, font):
    """How far (px) text centred by Tk must go up to look centred: Tk centres the line from its ascent to its
    descent, the eye the capital letters (about 0.7 of the font's size high)."""
    size = font.actual()["size"]
    px = -size if size < 0 else size * widget.winfo_fpixels("1p")
    return max(0.0, (font.metrics("ascent") - font.metrics("descent")) / 2 - 0.35 * px)

def mark_icon(kind, on, px, gap):
    """Tick box ('check') or round choice ('radio'), on or off, as PNG data: px high, gap pixels of space after it."""
    def draw(dr, k):
        s = px * k; line = max(k, round(s / 13)); m = round(s * 0.08); box = (m, m, s - m - 1, s - m - 1)
        white, grey, maroon = rgba("#FFFFFF"), rgba("#A39C9D"), rgba(DIALOG_COLOR)
        if kind == "check":
            dr.rounded_rectangle(box, radius=s * 0.2, fill=maroon if on else white, outline=None if on else grey,
                                 width=0 if on else line)
            if on: dr.line([(s * 0.28, s * 0.52), (s * 0.44, s * 0.67), (s * 0.73, s * 0.36)], fill=white,
                           width=round(line * 1.5), joint="curve")
        else:
            dr.ellipse(box, fill=white, outline=maroon if on else grey, width=round(line * (1.4 if on else 1)))
            if on:
                r = s * 0.2; dr.ellipse((s / 2 - r, s / 2 - r, s / 2 + r, s / 2 + r), fill=maroon)
    return drawn_png(px, px, draw, gap)

BADGES = {   # message window symbols: (circle, symbol colour, symbol)
    "info": (HOVER_BG, DIALOG_COLOR, "M12 11v6M12 7.6v.1"), "information": (HOVER_BG, DIALOG_COLOR, "M12 11v6M12 7.6v.1"),
    "question": (HOVER_BG, DIALOG_COLOR, "M9.4 9.4a2.6 2.6 0 1 1 3.8 2.3c-.7.4-1.2.9-1.2 1.6v.5M12 16.9v.1"),
    "warning": ("#FBEEDB", WARNING, "M12 7v6.2M12 16.6v.1"), "error": ("#F9DEDC", ERROR, "M9 9l6 6M15 9l-6 6"),
}

def badge_icon(kind, px):
    """A soft round symbol (i, ?, ! or x) for a message window, as PNG data."""
    back, fore, path = BADGES.get(kind, BADGES["info"])
    def draw(dr, k):
        s = px * k; dr.ellipse((0, 0, s - 1, s - 1), fill=rgba(back))
        draw_path(dr, path, s / 24, fore, round(2.2 * s / 24))
    return drawn_png(px, px, draw)

TITLE = "#6D1220"        # the tool panel's section names: bold maroon at the Text Size, so they read clearly (the owner)
TOOLS_EDGE = 8           # px: the maroon strip on the left edge while the panel isn't pinned; the mouse on it opens it
TOOLS_SLIDE = 0.14       # s: the panel slides in / out this fast
TOOL_SECTIONS = (                                          # the tool panel: sections and their tools
    ("Edit", ("Add Text", "Add Image", "Copy Area", "Erase", "Smart Erase", "Remove Watermark", "Blend")),
    ("Whole document", ("Greyscale", "Black & White", "Clean Background", "Read Text", "Shrink")),
    ("Page", ("Organize", "Rotate Left", "Rotate Right", "Auto Rotate", "Deskew", "Delete", "Export")),
    ("Security", ("Flatten", "Protect", "Unlock", "Sanitize")),
)
EDIT_SHARE, EDIT_MAX = 0.30, 0.5   # a tool open in the panel: this share of the window (at the default text size; it
                                   # grows with File > Text Size), at most EDIT_MAX

TIP_DELAY = 3000                                          # ms without moving the mouse
TIPS = {
    "File": "Open and save PDFs, document properties and PdfEdit settings.",
    "section Edit": "Change what is on the pages: Add Text, Add Image, Copy Area, Erase, Smart Erase, Remove Watermark and "
                    "Blend. (Right-click a picture for its own tools.)",
    "section Whole document": "Change the whole document at once: Greyscale, Black & White, Clean Background, Read Text "
                              "and Shrink.",
    "Add Text": "Click on the page where the new text should go, then type it and choose font, size and colour.",
    "Copy Area": "Drag a box around anything on the page (a picture, text, a logo...) to copy it as one picture, "
                 "then click where the copy should go. Ctrl+V puts the same copy again, also on another page.",
    "Blend": "Make stamps and signatures look part of the page: the whole page becomes one picture at their sharpness "
             "(High, Medium, Low, Very low). To take away a stamp's or signature's background, right-click it: Remove Background.",
    "Remove Watermark": "Remove watermarks that PDF programs add over or under the page (DRAFT, CONFIDENTIAL, logos, see-through text or pictures): one page, a range or all pages.",
    "Greyscale": "Turn text, drawings and pictures into shades of grey. With several pages: see it on the page first, then this page or all pages.",
    "Black & White": "Make text and lines pure black on white and pictures black and white, like a photocopy. With several pages: see it on the page first, then this page or all pages.",
    "section Security": "Protection and privacy before sharing: Flatten, Protect, Unlock and Sanitize.",
    "section Page": "Change the pages themselves: Rotate Left, Rotate Right, Auto Rotate, Deskew, Delete and Export.",
    "Rotate Left": "Turn this page a quarter turn to the left (anticlockwise).",
    "Rotate Right": "Turn this page a quarter turn to the right (clockwise).",
    "Auto Rotate": "Turn sideways or upside-down pages the right way up: this page or all pages. Pages it can't judge are left as they are.",
    "Deskew": "Straighten scanned pages that are slightly tilted: this page or all pages. No quality is lost.",
    "Read Text": "Scanned pages: read their text (Windows' own text reader, on this PC), so it can be found, selected "
                 "and copied. The page looks the same.",
    "Find": "Find text in the document; replace it or erase it (Ctrl+F).",
    "Clean Background": "Scanned pages: make yellowish or grey paper pure white and remove dots and specks. "
                        "Text, lines, stamps and colours stay.",
    "Delete": "Delete one page, a range (3-7) or several pages (1, 4, 7-9).",
    "Organize": "All pages side by side: drag a page to move it; turn or delete it with the icons on it.",
    "Export": "Save pages as new PDF files: in one PDF, one PDF for each range typed, or one PDF for each page. This PDF stays as it is.",
    "Undo": "Undo the last change (Ctrl+Z). Up to 5 steps back, until you save.",
    "Redo": "Redo the change you just undid (Ctrl+Y).",
    "Erase": "Drag a rectangle over the page: everything inside it is removed for good (text, pictures, lines). Undo brings it back until you save.",
    "Smart Erase": "Drag a rectangle: text, stamps, signatures and pictures on top are removed, the background stays. On scans and flattened pages the marks are taken out and the background is rebuilt (patterns and lines continue).",
    "Shrink": "Make the file as small as it can be while every page still looks the same. One click: each picture is checked.",
    "Add Image": "Put a picture on the page: a file (PNG, JPG, …) or, with Ctrl+V, a picture copied in another program. Scroll to size it, click to place it.",
    "Flatten": "Turn every page into a picture, so nothing can be selected, copied or edited any more. Optionally up to a file size.",
    "Protect": "Choose who can open the PDF, and what others may do with it (print, copy text, edit, fill in forms).",
    "Unlock": "Remove the password and all restrictions (printing, copying, editing). Takes effect when you save.",
    "Sanitize": "Remove all hidden document information: title, author, dates, program names, XMP data and the file ID. Takes effect when you save.",
    "\u2212": "Zoom out (Ctrl + mouse wheel down).",
    "+": "Zoom in (Ctrl + mouse wheel up).",
    "1:1": "Actual size: the page as big as on paper (Ctrl+0).",
    "Fit": "Fit: the whole page in the window (Ctrl+9).",
    "lock": "How this PDF is protected. Click for Document Properties.",
    "Open...": "Open a PDF file (Ctrl+O).",
    "Save": "Save the changes to this file (Ctrl+S).",
    "Save As...": "Save the PDF with a new name or in another folder (Ctrl+Shift+S).",
    "Scan...": "Scan pages from your scanner: into a new PDF or into this one, straightened and cleaned if you like.",
    "Print...": "Print the PDF: the printer, pages, copies, size, colour and sides, with each page shown as it comes out (Ctrl+P).",
    "Document Properties": "Everything about this PDF: title, author, dates, security, pages, fonts and more (Ctrl+I).",
    "Set As Default": "Make PdfEdit the app that opens PDF files in Windows.",
    "Right-click Menu (Convert / Combine)": "Add \u201cConvert to PDF\u201d and \u201cCombine PDF files\u201d to the right-click menu in File Explorer.",
    "Text Size...": "Change the text size of PdfEdit's buttons, menus and windows.",
}
TIPS = {k: keys(v) for k, v in TIPS.items()}

# ---------- GUI ----------

class Organizer:
    """Organize (Page section): every page as a small picture in a grid over the page view, the hint bar above it
    (Cancel, Done). The page under the mouse shows Rotate Right and Delete at its top right; a page is dragged to
    move it (a maroon line where it will go; near the top or bottom the view scrolls). Ctrl + wheel or the zoom
    buttons make the pages bigger or smaller, the wheel scrolls. Nothing changes in the PDF until Done (one Undo)."""
    BOX = 220                                              # px (at 96 dpi): the square each page picture fits in
    ACTIONS = (("Rotate Right", "turn"), ("Delete", "delete"))

    def __init__(self, app):
        self.app, P = app, app.bar_px
        self.order = [[i, 0] for i in range(len(app.doc))]  # [page of the document, quarter turns to the right]
        self.page_sizes = [(p.rect.width, p.rect.height) for p in app.doc]   # (as shown; read once: a long PDF)
        self.box, self.pics, self.hot, self.drag = P(self.BOX), {}, None, None
        cv = self.cv = tk.Canvas(app.cv.master, bg=BG, highlightthickness=0, bd=0, yscrollincrement=1)
        self.sb = ttk.Scrollbar(cv, command=cv.yview, style="View.Vertical.TScrollbar")
        cv.configure(yscrollcommand=lambda *a: app.scrolled(self.sb, *a, over=cv, then=self.show))
        cv.place(in_=app.cv, x=0, y=0, relwidth=1, relheight=1); app.place_hint()   # (the hint bar stays on top)
        cv.bind("<Configure>", lambda e: self.layout())
        cv.bind("<Motion>", self.motion); cv.bind("<Leave>", lambda e: self.drag or self.hover(None))
        cv.bind("<Button-1>", self.press); cv.bind("<B1-Motion>", self.moved); cv.bind("<ButtonRelease-1>", self.release)
        cv.bind("<MouseWheel>", lambda e: cv.yview_scroll(-3 * SCROLL_STEP * e.delta * WHEEL // 120, "units"))
        cv.bind(f"<{MOD}-MouseWheel>", lambda e: (self.zoom(1.2 if e.delta > 0 else 1 / 1.2), "break")[1])

    # ---------- the grid
    def sizes(self):
        """(padding round a picture, its card, a cell's width and height)."""
        P = self.app.bar_px
        pad = P(7); card = self.box + 2 * pad
        return pad, card, card + P(30), card + self.app.line + P(30)

    def layout(self):
        """Place every page in the grid (centred, as many columns as fit) and draw what is in view."""
        pad, card, cw, ch = self.sizes()
        W, top = self.cv.winfo_width(), PAGE_MARGIN + (self.app.hint.winfo_reqheight() if self.app.hint_on else 0)
        self.cols = max(1, (W - 2 * PAGE_MARGIN) // cw)
        self.x0, self.y0 = (W - self.cols * cw) // 2, top
        rows = -(-len(self.order) // self.cols)
        self.cv.configure(scrollregion=(0, 0, W, max(self.cv.winfo_height(), top + rows * ch + PAGE_MARGIN)))
        self.cv.delete("all"); self.hot = None; self.show()

    def card(self, k):
        """Page k's card (x0, y0, x1, y1): its picture (centred in the square it fits in) with the padding round it."""
        pad, card, cw, ch = self.sizes()
        i, turn = self.order[k]; w, h = self.page_sizes[i]
        if turn % 2: w, h = h, w
        w, h = round(w * self.box / max(w, h)), round(h * self.box / max(w, h))
        cx, cy = self.x0 + (k % self.cols) * cw + cw // 2, self.y0 + (k // self.cols) * ch + card // 2
        return cx - w // 2 - pad, cy - h // 2 - pad, cx - w // 2 + w + pad, cy - h // 2 + h + pad

    def picture(self, k, look=None):
        """Page k's picture as shown (with its turns), kept; look 'faded' (it is being moved) or 'ghost' (under the
        mouse while moved: smaller, see-through, a little tilted)."""
        i, turn = self.order[k]
        key = (i, turn, self.box, look)
        if key not in self.pics:
            page = self.app.doc[i]; r = page.rect
            z = self.box / max(r.width, r.height)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z).prerotate(90 * turn), alpha=False)
            if look:
                from PIL import Image
                import io
                im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                if look == "faded": im = Image.blend(im, Image.new("RGB", im.size, BG), 0.65)
                else:
                    im = im.resize((round(im.width * 0.6), round(im.height * 0.6)), Image.LANCZOS).convert("RGBA")
                    im.putalpha(200); im = im.rotate(3, expand=True, resample=Image.BICUBIC)
                out = io.BytesIO(); im.save(out, "PNG"); self.pics[key] = tk.PhotoImage(data=out.getvalue())
            else: self.pics[key] = tk.PhotoImage(data=pix.tobytes("ppm"))
        return self.pics[key]

    def show(self):
        """Draw the pages in view (and a row round them) that aren't drawn yet: a long PDF is drawn as it scrolls."""
        if not self.order: return
        pad, card, cw, ch = self.sizes()
        top_row = max(0, int((self.cv.canvasy(0) - self.y0) // ch) - 1)       # (only the rows in view and one round
        end_row = int((self.cv.canvasy(self.cv.winfo_height()) - self.y0) // ch) + 2   #  them: a long PDF stays quick)
        near = range(top_row * self.cols, min(len(self.order), end_row * self.cols))
        for k in self.cv.find_withtag("page"):             # (pages far from the view go, and their pictures below)
            k = int(self.cv.gettags(k)[0][1:])
            if k not in near: self.cv.delete(f"p{k}")
        for k in near:
            y = self.y0 + (k // self.cols) * ch; x0, top, x1, bottom = self.card(k)
            if self.cv.find_withtag(f"p{k}"): continue
            pic = self.picture(k, "faded" if self.drag and self.drag["on"] and self.drag["k"] == k else None)
            cx, cy = (x0 + x1) // 2, (top + bottom) // 2
            a, b = pic.width() // 2, pic.height() // 2
            for e, colour in ((2, "#E4E1DD"), (1, "#D6D2CE")):     # (its edge and a soft shadow, as the pages')
                self.cv.create_rectangle(cx - a - e, cy - b - e + 1, cx + a + e - 1, cy + b + e, fill=colour, width=0, tags=f"p{k}")
            self.cv.create_image(cx, cy, image=pic, tags=(f"p{k}", "page"))
            self.cv.create_text(cx, y + card + self.app.bar_px(6), text=str(k + 1), anchor="n", font=self.app.ui_font,
                                fill=MUTED, tags=f"p{k}")
        if len(self.pics) > 3 * len(near) + 8:            # (a long PDF: only the pictures near the view are kept)
            wanted = {tuple(self.order[k]) for k in near}
            self.pics = {key: p for key, p in self.pics.items() if key[:2] in wanted or key[3] == "ghost"}

    def zoom(self, f):
        """Bigger or smaller pages (f: a factor; None or 'fit': the usual size), the view kept on the same pages."""
        P = self.app.bar_px
        box = P(self.BOX) if f in (None, "fit") else min(P(600), max(P(90), round(self.box * f)))
        if box == self.box: return
        first = self.cv.yview()[0]; self.box = box; self.pics.clear()
        self.layout(); self.cv.yview_moveto(first)
        self.app.draw_zoom(f"{round(box / P(self.BOX) * 100)}%")

    # ---------- the mouse
    def at(self, e):
        """(page under the mouse or None, its action button under the mouse or None)."""
        x, y = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        pad, card, cw, ch = self.sizes()
        col, row = int((x - self.x0) // cw), int((y - self.y0) // ch)   # (its cell, worked out: no search)
        k = row * self.cols + col
        if not (0 <= col < self.cols and row >= 0 and k < len(self.order)): return None, None
        x0, y0, x1, y1 = self.card(k)
        if not (x0 <= x < x1 and y0 <= y < y1): return None, None
        return k, next((act for act, (bx0, by0, bx1, by1) in self.buttons(k) if bx0 <= x < bx1 and by0 <= y < by1), None)

    def buttons(self, k):
        """Page k's action buttons: (action, box), at the top right of its card."""
        P = self.app.bar_px
        x0, y0, x1, y1 = self.card(k); w, h, gap = P(30), P(28), P(4)
        right = x1 - gap - P(3)
        return [(act, (right - (len(self.ACTIONS) - n) * w, y0 + gap + P(3), right - (len(self.ACTIONS) - n - 1) * w, y0 + gap + P(3) + h))
                for n, (_, act) in enumerate(self.ACTIONS)]

    def hover(self, k, act=None):
        """The page under the mouse: its card lit, its buttons (the one under the mouse in maroon)."""
        if (k, act) == self.hot: return
        self.hot = (k, act); self.cv.delete("hover")
        if k is None: return
        P, app = self.app.bar_px, self.app
        x0, y0, x1, y1 = self.card(k)
        self.cv.create_image(x0, y0, anchor="nw", image=PillButton.shape(x1 - x0, y1 - y0, P(6), BORDER), tags="hover")
        self.cv.create_image(x0 + 1, y0 + 1, anchor="nw", image=PillButton.shape(x1 - x0 - 2, y1 - y0 - 2, P(5), "#F7F4F3"), tags="hover")
        self.cv.tag_lower("hover")
        boxes = self.buttons(k)
        bx0, by0, bx1, by1 = boxes[0][1][0] - P(3), boxes[0][1][1] - P(3), boxes[-1][1][2] + P(3), boxes[-1][1][3] + P(3)
        self.cv.create_image(bx0, by0, anchor="nw", image=PillButton.shape(bx1 - bx0, by1 - by0, P(7), LINE), tags="hover")
        self.cv.create_image(bx0 + 1, by0 + 1, anchor="nw", image=PillButton.shape(bx1 - bx0 - 2, by1 - by0 - 2, P(6), "#FFFFFF"), tags="hover")
        for (name, act_), (_, (a0, b0, a1, b1)) in zip(self.ACTIONS, boxes):
            on = act_ == act
            if on: self.cv.create_image(a0, b0, anchor="nw", image=PillButton.shape(a1 - a0, b1 - b0, P(5), HOVER_BG), tags="hover")
            self.cv.create_image((a0 + a1) // 2, (b0 + b1) // 2, image=icon_photo(name, app.icon_px, DIALOG_COLOR if on else "#77706A"),
                                 tags="hover")
        self.cv.config(cursor="hand2" if act else "")

    def motion(self, e):
        if not self.drag: self.hover(*self.at(e))

    def press(self, e):
        k, act = self.at(e)
        if act == "turn":
            self.order[k][1] = (self.order[k][1] + 1) % 4; self.layout(); self.hover(k, act)
        elif act == "delete":
            if len(self.order) == 1: return self.app.say("A PDF needs at least one page")
            del self.order[k]; self.layout(); self.hover(*self.at(e))
        elif k is not None:
            self.drag = dict(k=k, x=e.x, y=e.y, on=False, to=None, job=None)

    def moved(self, e):
        d = self.drag
        if not d: return
        if not d["on"]:
            if abs(e.x - d["x"]) + abs(e.y - d["y"]) < self.app.bar_px(6): return
            d["on"] = True; self.hover(None); self.cv.config(cursor="fleur")
            self.cv.delete(f"p{d['k']}"); self.show()           # (it fades where it was)
        d["e"] = e; self.place_drag()

    def place_drag(self):
        """While a page is moved: the see-through page under the mouse, the line where it would go, and scrolling
        near the top or bottom of the view."""
        d = self.drag; e = d["e"]; P = self.app.bar_px
        x, y = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        pad, card, cw, ch = self.sizes(); n = len(self.order)
        row = min(max(0, int((y - self.y0) // ch)), (n - 1) // self.cols)
        col = min(max(0, round((x - self.x0) / cw)), self.cols, n - row * self.cols)
        d["to"] = row * self.cols + col
        lx, ly = self.x0 + col * cw, self.y0 + row * ch + pad
        self.cv.delete("drag")
        self.cv.create_rectangle(lx - P(1), ly, lx + P(2), ly + self.box, fill=DIALOG_COLOR, width=0, tags="drag")
        ghost = self.picture(d["k"], "ghost")
        self.cv.create_image(x + P(10), y + P(10), anchor="nw", image=ghost, tags="drag")
        h, edge = self.cv.winfo_height(), P(40)
        step = -1 if e.y < edge else 1 if e.y > h - edge else 0
        if d["job"]: self.cv.after_cancel(d["job"]); d["job"] = None
        if step:
            self.cv.yview_scroll(step * SCROLL_STEP, "units")
            d["job"] = self.cv.after(30, self.place_drag)

    def release(self, e):
        d, self.drag = self.drag, None
        if not d: return
        if d["job"]: self.cv.after_cancel(d["job"])
        self.cv.config(cursor="")
        if d["on"]:
            k, to = d["k"], d["to"] - (d["to"] > d["k"])
            self.order.insert(to, self.order.pop(k))
            self.layout(); self.hover(*self.at(e))

    def close(self):
        self.cv.destroy(); self.app.organizer = None; self.app.hide_hint(); self.app.show()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PdfEdit"); self.geometry("900x1000")              # size when un-maximized
        _ICON_PHOTOS.clear(); PillButton._shapes.clear()   # (pictures kept for the window: none from an earlier one)
        try: self.state("zoomed")                                        # start maximized (Windows)
        except tk.TclError:
            try: self.attributes("-zoomed", True)                        # (Linux)
            except tk.TclError: pass
        self.doc, self.path, self.undo, self.redo, self.tops, self.imgs, self.spans = None, None, [], [], [], {}, {}
        self.infos = {}                                    # page: page_info (paper, size, dpi, a scan's pixels)
        self.fields = {}                                   # page: its form fields (page_fields)
        self.lefts, self.panning, self.password, self.limits = [], False, None, None
        self._note_until = 0
        self.zoom = self.actual = self.winfo_fpixels("1i") / 72   # 1:1 = real size on screen
        self.fitted, self.fit_size, self.fit_view, self.fit_at = False, None, None, 0   # (at Fit until zoomed: fit_again)
        self.mark_imgs = {}                                # (Find's see-through marks, by size and colour)
        self.filling = None                                # (the form field being typed in: its close(save))
        if sys.platform == "win32":
            try:                                           # own taskbar button with the PdfEdit icon (not Python's)
                import ctypes; ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PdfEdit.PdfEdit")
            except Exception: pass
        try: self.iconbitmap(default=ICON_FILE)            # window + dialogs (Windows reads the .ico directly)
        except Exception:
            try:
                from PIL import Image, ImageTk
                self._icon = ImageTk.PhotoImage(Image.open(ICON_FILE).convert("RGBA").resize((64, 64)))
                self.iconphoto(True, self._icon)
            except Exception: pass
        # one font for the toolbar, File menu and status text: File > Text Size changes it everywhere at once
        base = tkfont.nametofont("TkDefaultFont").actual()
        if "Segoe UI" in tkfont.families(self): base["family"] = "Segoe UI"     # the Windows look of the design
        self.default_text_size = 13 if MAC else 11          # (a Mac's points are smaller on screen)
        size = load_settings().get("text_size", self.default_text_size)
        if not isinstance(size, int) or not TEXT_SIZE_MIN <= size <= TEXT_SIZE_MAX: size = self.default_text_size
        self.ui_font = tkfont.Font(family=base["family"], size=size)
        self.ui_bold = tkfont.Font(family=base["family"], size=size, weight="bold")
        self.ui_title = tkfont.Font(family=base["family"], size=size, weight="bold")   # dialog headings: same size, bold
        self.ui_mono = tkfont.Font(family="Consolas" if sys.platform == "win32" else "Menlo" if MAC else "Courier", size=size)
        self.set_tk_fonts(size)
        self.setup_styles()                                # lists and scrollbars in PdfEdit's look
        fam = self.ui_font.actual()["family"]
        semi = "Segoe UI Semibold" if "Segoe UI Semibold" in tkfont.families(self) else None   # the design's 500-600 weight
        self.bar_font = tkfont.Font(family=semi or fam, size=-13)      # (sizes set by size_bar from the Text Size)
        self.bar_bold = tkfont.Font(family=semi or fam, size=-13, weight="normal" if semi else "bold")
        self.bar_small = tkfont.Font(family=fam, size=-12)
        self.bar_tiny = tkfont.Font(family=semi or fam, size=-11, weight="normal" if semi else "bold")
        # the File menu: opened from the PDF mark at the top left
        menu = tk.Menu(self, tearoff=0, font=self.ui_font, bg="white", fg=TEXT, activebackground=HOVER_BG,
                       activeforeground=DIALOG_COLOR, bd=1, relief="flat", activeborderwidth=0)
        acc = (lambda k: "Command-" + k.replace("+", "-")) if MAC else (lambda k: "Ctrl+" + k)   # (a Mac shows \u2318)
        self.menu_items = {}                               # label: [icon, keys]: drawn at the Text Size by size_menu
        def item(label, icon, command, keys=None):
            menu.add_command(label=label, command=command, compound="left")
            self.menu_items[label] = [icon, acc(keys) if keys else ""]
        item("Open...", "open", self.open, "O"); item("Save", "save", self.save, "S")
        item("Save As...", "save", self.save_as, "Shift+S"); item("Print...", "print", self.print_pdf, "P")
        if sys.platform == "win32": item("Scan...", "scan", self.scan)   # (Windows' own scanning)
        menu.add_separator()
        item("Document Properties", "info", self.show_info, "I")
        menu.add_separator()
        if not MAC:                                        # (Windows' default app and Explorer menu)
            item("Set As Default", "star", self.set_default)
            self.ctx_var = tk.BooleanVar(value=context_menu_on())
            item("Right-click Menu (Convert / Combine)",   # (its tick on the right, with the keys:
                 "copy", lambda: (self.ctx_var.set(not self.ctx_var.get()), self.toggle_context_menu()))
            def tick(*a):                                  #  Windows' own tick overlaps a larger font's first letter)
                self.menu_items["Right-click Menu (Convert / Combine)"][1] = "\u2714" if self.ctx_var.get() else ""
                if hasattr(self, "line"): self.size_menu()
            self.ctx_var.trace_add("write", tick); tick()
        item("Text Size...", "text_size", self.ask_text_size)
        self.file_menu = menu
        def menu_tip(e=None):
            self.hide_tip()
            try: i = menu.index("active")
            except tk.TclError: i = None
            if i is None or menu.type(i) == "separator": return
            text = TIPS.get(menu.entrycget(i, "label"))
            if text: self.tip_job = self.after(TIP_DELAY, lambda: self.show_tip(text))
        menu.bind("<<MenuSelect>>", menu_tip)
        menu.bind("<Unmap>", lambda e: self.hide_tip(), add="+")
        self.dirty = False                                 # changes not yet saved
        self.new_size = None                               # after Flatten, Shrink: the size once saved
        self.compact = False                               # save with compact file structure (after Shrink)
        self.is_new = False                                # a new PDF (Combine / Convert) not saved yet
        self.saved_at = None                               # when this PDF was last saved by PdfEdit (the status bar)
        self.protocol("WM_DELETE_WINDOW", self.on_close)   # closing the window asks to save first
        if MAC:                                            # PDFs opened in Finder; \u2318Q asks to save too
            self.createcommand("::tk::mac::OpenDocument", self.open_documents)
            self.createcommand("::tk::mac::Quit", self.on_close)
        self.erasing, self.erase_start = False, None        # Erase mode: drag one rectangle
        self.moving = None                                 # moving a text run (press on its box border)
        self.hl_item = None                                # (page, text run or picture, trash button box) under the mouse
        self.adding = False                                # Add Text: waiting for a click on the page
        self.locked = None                                 # Transform / Crop: the picture locked for editing
        self.organizer = None                              # Organize: the grid of pages, while it is open
        self.busy = self.inside = False                    # a long job running (progress_to); inside its progress
        self.files, self.cur = [], 0                       # the open PDFs (dicts of DOC_STATE) and the one shown
        self.erase_kind = "Erase"                          # "Erase" (everything) or "Smart Erase" (keeps the background)
        self._anim, self._anim_job = None, None             # smooth zoom in progress
        self.tool_buttons, self.erase_btns = [], {}        # the tools in the panel (build_tools)
        self.tip, self.tip_job = None, None
        # the top bar: the PDF mark (File menu), Open, Save, Print | Undo, Redo | the file's name and size;
        # on the right the page, its paper and dpi, the zoom, Find and the protection
        bar = self.bar = tk.Frame(self, height=56, bg=BAR_BG); bar.pack(fill="x"); bar.pack_propagate(False)
        tk.Frame(self, height=1, bg=LINE).pack(fill="x")
        self.brand = tk.Canvas(bar, bg=BAR_BG, highlightthickness=0, bd=0, cursor="hand2")
        self.brand.bind("<Button-1>", lambda e: self.post_file_menu())
        self.add_tip(self.brand, TIPS.get("File", ""))
        self.bar_items = []                                # (None: a divider)
        for item_ in (("open", "Open", self.open, "Open..."), ("save", "Save", self.save, "Save"),
                      ("print", "Print", self.print_pdf, "Print..."), None,
                      ("undo", "", self.do_undo, "Undo"), ("redo", "", self.do_redo, "Redo"), None):
            if item_ is None: self.bar_items.append(None); continue
            k, text, cmd, tip = item_
            b = PillButton(bar, cmd, text=text, font=self.bar_font, fg="#3B3B3B", icon=k)
            b.tool = tip; self.bar_items.append(b); self.add_tip(b, TIPS.get(tip, ""))
        self.seps = [tk.Frame(bar, width=1, bg=LINE) for _ in range(2)]
        self.name_cv = tk.Canvas(bar, bg=BAR_BG, highlightthickness=0, bd=0)   # the file's name and its size on disk;
        self.name_cv.bind("<Enter>", lambda e: self.paint_name(True))         #  several PDFs open: their number, a
        self.name_cv.bind("<Leave>", lambda e: self.paint_name(False))        #  triangle, and a click lists them
        self.name_cv.bind("<Button-1>", lambda e: self.file_list())
        self.full_name, self.disk_text, self.name_parts = "", "", []
        # "Page 1 of 3  \u00b7  A4  \u00b7  300 dpi": the size is clicked to switch units (mm, cm, in)
        bar_label = lambda: tk.Label(bar, fg="#8B857E", font=self.bar_font, bg=BAR_BG, pady=0, bd=0, padx=0)
        self.page_lbl, self.size_lbl, self.dpi_lbl = bar_label(), bar_label(), bar_label()
        unit = load_settings().get("size_unit"); self.size_unit = unit if unit in SIZE_UNITS else "mm"
        self.size_lbl.bind("<Button-1>", lambda e: self.next_unit())
        self.size_lbl.bind("<Enter>", lambda e: self.size_lbl.cget("cursor") and self.size_lbl.config(fg=DIALOG_COLOR), add="+")
        self.size_lbl.bind("<Leave>", lambda e: self.size_lbl.config(fg="#8B857E"), add="+")
        self.add_tip(self.size_lbl, self.size_tip)
        self.zoom_cv = tk.Canvas(bar, bg=BAR_BG, highlightthickness=0, bd=0, cursor="hand2")
        def zoom_part(e):                                  # \u2212 / the percentage / + / Fit
            return sum(e.x >= x for x in self.zoom_parts)
        def zoom_click(e):
            self.set_zoom((1 / 1.2, None, 1.2, "fit")[zoom_part(e)])
        def zoom_hover(e):
            part = zoom_part(e)
            for k in range(4): self.zoom_cv.itemconfigure(f"zh{k}", state="normal" if k == part else "hidden")
            self.hide_tip(); tip = TIPS.get(("\u2212", "1:1", "+", "Fit")[part], "")
            if tip: self.tip_job = self.after(TIP_DELAY, lambda: self.show_tip(tip))
        self.zoom_cv.bind("<Button-1>", zoom_click); self.zoom_cv.bind("<Motion>", zoom_hover)
        self.zoom_cv.bind("<Leave>", lambda e: (self.zoom_cv.itemconfigure("zh", state="hidden"), self.hide_tip()))
        self.find_btn = PillButton(bar, self.find, font=self.bar_font, fg="#3B3B3B", icon="find")
        self.find_btn.tool = "Find"; self.add_tip(self.find_btn, TIPS.get("Find", ""))
        self.lock = PillButton(bar, lambda: self.doc and self.show_info(), font=self.bar_font, fg=UNLOCKED_COLOR,
                               icon="lock_open", text="")
        self.add_tip(self.lock, TIPS["lock"])
        self.file_locked = False
        bar.bind("<Configure>", self.layout_bar)
        # the status bar: messages on the left, when the PDF was saved on the right
        sbar = self.sbar = tk.Frame(self, height=28, bg=BAR_BG); sbar.pack(side="bottom", fill="x"); sbar.pack_propagate(False)
        tk.Frame(self, height=1, bg=LINE).pack(side="bottom", fill="x")
        self.status = tk.Label(sbar, anchor="w", fg="#8B857E", font=self.bar_small, bg=BAR_BG, padx=0, pady=0, bd=0, text="Ready")
        self.status.pack(side="left", padx=(18, 0))
        self.saved_lbl = tk.Label(sbar, anchor="e", fg="#8B857E", font=self.bar_small, bg=BAR_BG, padx=0, pady=0, bd=0)
        self.saved_lbl.pack(side="right", padx=(0, 18))
        # the tools on the left (build_tools), then the page view
        body = tk.Frame(self, bg=BG); body.pack(fill="both", expand=True)
        self.tools = tk.Frame(body, bg=PANEL_BG); self.tools.pack_propagate(False)     # (placed by place_tools)
        self.panel_line = tk.Frame(body, width=1, bg=LINE)
        self.edge = tk.Frame(body, width=TOOLS_EDGE, bg=DIALOG_COLOR, cursor="hand2")   # (unpinned: the mouse on it
        self.edge.bind("<Enter>", lambda e: self.show_tools()); self.edge.bind("<Button-1>", lambda e: self.show_tools())
        self.add_tip(self.edge, "Tools: move the mouse here")                             #  slides the panel in)
        view = self.view = tk.Frame(body, bg=BG); view.pack(side="left", fill="both", expand=True)
        self.cv = tk.Canvas(view, bg=BG, highlightthickness=0, yscrollincrement=1)    # pixel exact (smooth zoom)
        def yscroll(*a):                                   # scrollbar arrows: one SCROLL_STEP per click
            if len(a) == 3 and a[0] == "scroll" and a[2] == "units": return self.cv.yview_scroll(int(a[1]) * SCROLL_STEP, "units")
            return self.cv.yview(*a)
        self.sb = ttk.Scrollbar(view, command=yscroll, style="View.Vertical.TScrollbar")     # (over the view's edges,
        self.hsb = ttk.Scrollbar(view, orient="horizontal", command=self.cv.xview, style="View.Horizontal.TScrollbar")
        self.cv.configure(yscrollcommand=lambda *a: self.scrolled(self.sb, *a),         #  only while there is
                          xscrollcommand=lambda *a: self.scrolled(self.hsb, *a))        #  more to see)
        self.cv.pack(fill="both", expand=True)
        self.size_bar()
        self.after(2000, self.show_saved)
        self.build_hint()
        self.build_tools()
        self.cv.bind("<Motion>", self.hover); self.cv.bind("<Configure>", lambda e: (self.edit and self.resize_tools(), self.fit_again(), self.draw()))
        self.cv.bind("<Button-1>", self.press)
        for b in ("<Button-2>", "<Control-Button-1>") if MAC else ("<Button-3>",):
            self.cv.bind(b, self.context_menu)             # right-click: Copy / Paste (a Mac: also Control-click)
        self.cv.bind("<B1-Motion>", self.drag); self.cv.bind("<ButtonRelease-1>", self.release)   # drag to move the view
        self.cv.bind("<MouseWheel>", self.wheel)
        # Ctrl + wheel over the page: zoom only (without this the wheel's scroll ran too and the page jumped)
        self.cv.bind(f"<{MOD}-MouseWheel>", lambda e: (self.set_zoom(1.2 if e.delta > 0 else 1 / 1.2), "break")[1])
        self.cv.bind("<Shift-MouseWheel>", lambda e: self.cv.xview_scroll(-e.delta * WHEEL // 120, "units"))
        self.bind(f"<{MOD}-MouseWheel>", lambda e: self.set_zoom(1.2 if e.delta > 0 else 1 / 1.2))
        self.bind(f"<{MOD}-o>", lambda e: self.open())        # works with no PDF open too
        self.bind("<Control-Tab>", lambda e: self.next_document(1))   # the next open PDF (Control on a Mac too)
        self.bind("<Control-ISO_Left_Tab>" if sys.platform.startswith("linux") else "<Control-Shift-Tab>",
                  lambda e: self.next_document(-1))
        for k, f in {f"<{MOD}-s>": self.save, f"<{MOD}-S>": self.save_as, f"<{MOD}-z>": self.do_undo,
                     "<Command-Z>" if MAC else "<Control-y>": self.do_redo,
                     f"<{MOD}-0>": lambda: self.set_zoom(None), f"<{MOD}-9>": lambda: self.set_zoom("fit"),
                     f"<{MOD}-f>": self.find, f"<{MOD}-h>": lambda: self.find(replace=True),
                     f"<{MOD}-i>": self.show_info, f"<{MOD}-p>": self.print_pdf, "<Escape>": self.cancel_mode, "<Return>": self.apply_crop,
                     f"<{MOD}-v>": self.paste_key, f"<{MOD}-V>": self.paste_key,
                     "<Prior>": lambda: self.goto(self.current() - 1), "<Next>": lambda: self.goto(self.current() + 1),
                     "<Home>": lambda: self.goto(0), "<End>": lambda: self.goto(len(self.doc) - 1)}.items():
            typing = k[-3:] in ("-v>", "-V>", "-z>", "-Z>", "-y>", "-h>") or k in ("<Return>", "<Home>", "<End>", "<Prior>", "<Next>")
            self.bind(k, lambda e, f=f, typing=typing: self.doc and not (typing and isinstance(e.widget, (tk.Entry, tk.Text)))
                      and f())                             # (in a box being typed in, these keys are the box's own)

    def load(self, path, keep_zoom=False, password=None, data=None):
        """Open a PDF. If it needs a password: try the given one, then passwords.txt, then ask.
        Returns False (and keeps the current document) if no password was given.
        With data: a new PDF that isn't saved yet (Combine, Convert); path is the name suggested for it."""
        doc, pw, note = (pymupdf.open("pdf", data) if data is not None else pymupdf.open(path)), None, ""
        if doc.needs_pass:
            pw, line = unlock(doc, password)
            if pw:
                note = "Unlocked with password from passwords.txt:  \u201c%s\u201d" % pw if line else ""
            else:
                pw = self.ask_password(os.path.basename(path), doc)
                if pw is None:
                    doc.close(); self.say("Not opened: " + os.path.basename(path) + " needs a password")
                    return False
                note = "Unlocked with the password you entered"
        reset_cache(); self.leave()
        if not keep_zoom: self.custom_colours = [0xFFFFFF] * 16   # (another document: empty)
        if self.doc: self.doc.close()
        if not self.files: self.files, self.cur = [{}], 0
        self.doc, self.path, self.undo, self.redo, self.password = doc, path, [], [], pw
        self.limits = limits_of(doc)
        if not keep_zoom:
            self.hide_hint()
            if doc.is_form_pdf:                            # (before Fit: the bar takes some of the window)
                self.show_hint("Fill in", "This PDF has a form: click a field to fill it in. Tab goes to the next field, "
                               "Enter keeps what you typed.", cancel=None)
            self.update_idletasks()                        # (the window's and the bar's sizes as they are now)
            self.fitted, self.fit_size = bool(len(doc)), None; self.fit_again()   # the whole first page in view
        self.fetch_fonts()
        self.is_new = data is not None                     # only in PdfEdit so far: Save asks where to put it
        self.dirty, self.new_size, self.saved_at = self.is_new, None, None
        self.file_locked = bool(pw or doc.metadata.get("encryption"))     # protection of the file on disk
        self.compact = doc.xref_get_key(-1, "Type")[1] == "/XRef"         # saved compactly (object streams)?
        self.set_title()
        self.reset(); self.cv.yview_moveto(0)
        if note: self.say(note)
        return True

    def fetch_fonts(self):
        """Fonts this PDF asks for, not in it nor on this PC: looked up on Google Fonts in the background (each
        name once; one not found again after FONT_RETRY_DAYS). Silent; a small note when a font was added."""
        import datetime, queue
        today = datetime.date.today()
        seen = load_settings().get("font_lookups", {})
        def due(name):
            when, found = seen.get(name, ("", False))
            try: return found or (today - datetime.date.fromisoformat(when)).days >= FONT_RETRY_DAYS
            except ValueError: return True
        names = [n for n in missing_font_names(self.doc) if due(n)]
        if not names: return
        done = queue.Queue()
        def job():                                         # (no Tk here: the answers go back through the queue)
            out = []
            for n in names:
                if find_font(n)[0] or substitute_font(n)[0]: continue   # (on this PC, or its stand-in already fetched)
                try: out.append((n, fetch_web_font(n)))
                except Exception: break                    # (no internet: another time)
            done.put(out)
        def finished():
            try: out = done.get_nowait()
            except queue.Empty: return self.after(500, finished)
            if not out: return
            seen = load_settings().get("font_lookups", {})
            for n, got in out: seen[n] = (today.isoformat(), bool(got))
            save_setting("font_lookups", seen)
            added = list(dict.fromkeys(f"{fam} {style}" + (f" (a free match for {re.split(r'[-,]', n)[0]})" if sub else "")
                                       for n, got in out if got for fam, style, sub in [got]))
            if added:
                reindex_fonts()
                self.toast("Font added: " + ", ".join(added) if len(added) < 3 else f"{len(added)} fonts added: " + ", ".join(added))
        threading.Thread(target=job, daemon=True).start(); self.after(500, finished)

    def toast(self, text, ms=5000):
        """A note that something happened by itself (a font was added): in the status bar, for ms."""
        self.say(text, ms)

    def say(self, text, ms=5000):
        """Show a message in the status bar for at least ms (scrolling won't replace it)."""
        self.status.config(text=text or "Ready"); self._note_until = time.time() + ms / 1000

    def show_saved(self):
        """The status bar's right end: unsaved changes, or when PdfEdit last saved this PDF (checked every 2 s)."""
        if self.doc and (self.dirty or self.is_new): text = "Not saved yet" if self.is_new else "Unsaved changes"
        elif self.doc and self.saved_at:
            m = int(time.time() - self.saved_at) // 60
            text = "Saved just now" if m < 1 else f"Saved {m} minute{'s' * (m != 1)} ago" if m < 60 else \
                "Saved at " + time.strftime("%H:%M", time.localtime(self.saved_at))
        else: text = ""
        if self.saved_lbl.cget("text") != text: self.saved_lbl.config(text=text)
        self.after(2000, self.show_saved)

    def protected(self):
        """Is the current document protected (open password, or restrictions such as no editing/printing)?"""
        return bool(self.doc and (self.password or self.limits or self.doc.metadata.get("encryption")))

    def set_title(self):
        """The window's title: PdfEdit and the file's name only (the owner's choice: the rest is in the top bar). The
        top bar: the name, its size on disk (as last saved) and, after Flatten or Shrink, the size it will have once
        saved; the protection."""
        size = "" if self.is_new or not os.path.exists(self.path) else "  \u00b7  " + nice_size(os.path.getsize(self.path))
        if self.new_size and self.dirty:
            size += ("  \u2192  " if size else "  \u00b7  ") + f"about {nice_size(self.new_size)} when saved"
        self.full_name = os.path.basename(self.path)      # (in the top bar: layout_bar fits it to the room there)
        self.title("PdfEdit - " + self.full_name)
        self.disk_text = "  \u00b7 " + ("not saved yet" if self.is_new else size[5:].replace("  \u2192  ", " \u2192 "))
        self.show_lock()

    def layout_bar(self, e=None):
        """The top bar (design "A", slim; 18 px at the ends, 6 px between buttons, each centred): the PDF mark (10 px
        after it), Open, Save, Print | Undo, Redo | the file's name and size; from the right the protection, Find (8 px
        before it), the zoom and the page (14 px after it). Where the window is too narrow: Open / Save / Print lose
        their words, the name loses its middle, then the page goes."""
        W = self.bar.winfo_width()
        if W <= 1: return
        P, H, B = self.bar_px, int(self.bar.cget("height")), self.btn_h
        mid = lambda w: (H - w.winfo_reqheight()) // 2
        def left_part(words):                              # (each item and its x, to the divider before the name)
            if words != self.bar_words:
                self.bar_words = words
                for b in self.bar_items:
                    if b: b.text = b.label if words else ""; b.layout(P(7), size=b.sizes[words], icon_px=self.icon_px, gap=P(6))
            x, out = P(18) + int(self.brand.cget("width")) + P(16), []   # (the mark, 10 + 6 px; buttons 6 px apart;
            for b in self.bar_items:                       #  a divider 8 + 6 px either side; the name 14 + 6 px after)
                if b is None: x += P(8); out.append((None, x)); x += 1 + P(14); continue
                out.append((b, x)); x += b.sizes[words][0] + P(6)
            return out, x + P(14)
        right = W - P(18)                                  # (right to left: protection, Find, zoom, page, each with the
        spots = []                                         #  space to what is on its right)
        page_w = sum(lbl.winfo_reqwidth() for lbl in (self.page_lbl, self.size_lbl, self.dpi_lbl))
        for w, gap in ((self.lock, 0), (self.find_btn, P(6)), (self.zoom_cv, P(14)), ("page", P(20))):
            right -= gap + (page_w if w == "page" else w.winfo_reqwidth()); spots.append((w, right))
        right -= P(20)
        n = len(self.files)
        more = [(f"{n}", self.bar_font, MUTED, P(7)), ("\u25be", self.bar_font, TEXT, P(3))] if n > 1 else []
        disk = (self.disk_text, self.bar_font, "#9A948D", 0)
        name_w = self.bar_bold.measure(self.full_name)
        disk_w = sum(f.measure(t) + g for t, f, _, g in more + [disk])
        items, x = left_part(True)                         # (the whole name first: Open / Save / Print lose their
        if x + name_w + disk_w > right: items, x = left_part(False)   #  words; no room for the page: it goes, the
        if x + min(name_w, P(120)) + disk_w > right:       #  name and its size have their space)
            right = spots[2][1] - P(20); spots = spots[:3]
        self.brand.place(x=P(18), y=mid(self.brand))
        sep = iter(self.seps)
        for b, bx in items:
            if b is None: next(sep).place(x=bx, y=(H - round(B * 0.6)) // 2, width=1, height=round(B * 0.6))
            else: b.place(x=bx, y=(H - B) // 2)
        if x + P(80) + disk_w > right:                     # (still no room: the size goes, then the name is cut)
            disk_w -= self.bar_font.measure(disk[0]); disk = None
        name = (fit_text(self.full_name, self.bar_bold, max(P(40), right - x - disk_w)), self.bar_bold, TEXT, 0)
        lift = round(text_lift(self, self.bar_font))       # (words centred by their capitals, as on buttons)
        self.name_parts = [name] + more + ([disk] if disk else []); pad = P(8)   # (its background reaches 8 px past the words)
        self.name_cv.config(width=pad + sum(f.measure(t) + g for t, f, _, g in self.name_parts) + pad, height=B)
        self.name_cv.place(x=x - pad, y=(H - B) // 2)
        self.name_ys = [(H - f.metrics("linespace")) // 2 - lift - (H - B) // 2 for _, f, _, _ in self.name_parts]
        self.paint_name()
        for w, wx in spots:
            if w == "page":
                for lbl in (self.page_lbl, self.size_lbl, self.dpi_lbl):
                    lbl.place(x=wx, y=mid(lbl) - lift); wx += lbl.winfo_reqwidth()
            else: w.place(x=wx, y=mid(w))
        if len(spots) == 3:
            for lbl in (self.page_lbl, self.size_lbl, self.dpi_lbl): lbl.place_forget()

    def paint_name(self, hover=False):
        """The file's name in the top bar (and, several PDFs open, their number and a triangle; with the mouse on it
        a soft maroon background, as a button's)."""
        cv, P = self.name_cv, self.bar_px
        many = len(self.files) > 1; hover = hover and many
        cv.delete("all"); cv.config(cursor="hand2" if many else "")
        if hover: cv.create_image(0, 0, anchor="nw", image=PillButton.shape(int(cv.cget("width")), int(cv.cget("height")), P(7), HOVER_BG))
        x = P(8)
        for k, (t, f, fg, gap) in enumerate(self.name_parts):
            x += gap
            cv.create_text(x, self.name_ys[k], text=t, font=f, anchor="nw", fill=DIALOG_COLOR if hover and k < 3 else fg)
            x += f.measure(t)

    def file_list(self):
        """The open PDFs, under the file's name (several open): the shown one ticked, each one's size on disk and
        a maroon dot for unsaved edits; the row under the mouse in soft maroon with a cross that closes it;
        Open another PDF at the bottom. Spaced as the File menu and the tool panel."""
        if len(self.files) < 2: return
        self.stash()
        P, I, B, f, fb = self.bar_px, self.icon_px, self.btn_h, self.ui_font, self.ui_bold
        rows = [(st["path"], k == self.cur, st["dirty"],
                 "not saved yet" if st["is_new"] or not os.path.exists(st["path"]) else nice_size(os.path.getsize(st["path"])))
                for k, st in enumerate(self.files)]
        names = [(fb if on else f).measure(os.path.basename(p)) for p, on, _, _ in rows]
        size_w = max(f.measure(r[3]) for r in rows); x_w = I + P(2); dot = P(7)   # (the cross's square, as the icons)
        open_text, open_keys = "Open another PDF\u2026", keys("Ctrl+O")
        text_x = P(10) + I + P(11)
        W = max(text_x + max(names) + P(14) + dot + P(10) + size_w + P(10) + x_w,
                text_x + f.measure(open_text) + P(18) + f.measure(open_keys)) + P(12)
        sep_h = P(7); H = B * len(rows) + sep_h + B + 2
        w = tk.Toplevel(self); w.overrideredirect(True); w.configure(bg="#CFCBC7")
        cv = tk.Canvas(w, width=W, height=H, bg="#FFFFFF", highlightthickness=0, bd=0); cv.pack(padx=1, pady=1)
        x0, y0 = self.name_cv.winfo_rootx(), self.bar.winfo_rooty() + self.bar.winfo_height() - 2
        w.geometry(f"+{x0}+{y0}")
        ty = lambda r, font: 1 + r * B + (B - font.metrics("linespace")) // 2
        hot = [None, False]                                # (the row under the mouse; the mouse on its cross)
        def at(e):                                         # (the row under the mouse and whether on its cross; from
            x, y = e.x_root - cv.winfo_rootx(), e.y_root - cv.winfo_rooty()   #  the screen: a click outside comes too)
            if not (0 <= x < W and 0 <= y < H): return None, False
            r = (y - 1) // B
            if 0 <= r < len(rows): return r, x >= W - P(12) - x_w
            return (len(rows), False) if y >= 1 + B * len(rows) + sep_h else (None, False)
        def paint():
            cv.delete("all")
            for r, (p, on, dirty, size) in enumerate(rows):
                y = 1 + r * B; lit = hot[0] == r
                if lit: cv.create_rectangle(0, y, W, y + B, fill=HOVER_BG, width=0)
                cv.create_image(P(10), y + (B - I) // 2, anchor="nw",
                                image=icon_photo("tick" if on else "file", I, DIALOG_COLOR if on or lit else "#77706A", 2 if on else 1.6))
                font = fb if on else f
                cv.create_text(text_x, ty(r, font), text=os.path.basename(p), font=font, anchor="nw", fill=DIALOG_COLOR if lit else TEXT)
                sx = W - P(12) - x_w - P(10) - size_w
                if dirty: cv.create_image(sx - P(10) - dot, y + (B - dot) // 2, anchor="nw", image=PillButton.shape(dot, dot, dot / 2, DIALOG_COLOR))
                cv.create_text(sx + size_w, ty(r, f), text=size, font=f, anchor="ne", fill=MUTED)
                if lit or on:
                    bx = W - P(12) - x_w; by = y + (B - x_w) // 2
                    if lit and hot[1]: cv.create_image(bx, by, anchor="nw", image=PillButton.shape(x_w, x_w, P(5), "#E9D3D6"))
                    cv.create_image(bx + x_w // 2, by + x_w // 2, image=icon_photo("close", round(I * 0.65), DIALOG_COLOR if lit else "#77706A", 1.8))
            y = 1 + B * len(rows) + sep_h // 2
            cv.create_line(2, y, W - 2, y, fill=BORDER)
            y += sep_h - sep_h // 2; lit = hot[0] == len(rows)
            if lit: cv.create_rectangle(0, y, W, y + B, fill=HOVER_BG, width=0)
            cv.create_image(P(10), y + (B - I) // 2, anchor="nw", image=icon_photo("open", I, DIALOG_COLOR if lit else "#77706A", 1.6))
            ry = y + (B - f.metrics("linespace")) // 2
            cv.create_text(text_x, ry, text=open_text, font=f, anchor="nw", fill=DIALOG_COLOR if lit else TEXT)
            cv.create_text(W - P(12), ry, text=open_keys, font=f, anchor="ne", fill=MUTED)
        def move(e):
            got = list(at(e))
            if got != hot: hot[:] = got; paint()
        def close(e=None):
            if w.winfo_exists(): w.grab_release(); w.destroy()
        def click(e):
            r, on_x = at(e); close()
            if r is None: return
            if r == len(rows): self.open()
            elif on_x: self.close_document(r)
            else: self.switch_to(r)
        paint()
        w.bind("<Motion>", move); w.bind("<Button-1>", click); w.bind("<Escape>", close)
        w.bind("<FocusOut>", lambda e: w.after(50, lambda: w.winfo_exists() and not w.focus_get() and close()))   # (another program)
        w.update_idletasks(); w.lift(); w.focus_force(); w.grab_set()   # (a click anywhere else in PdfEdit closes it)

    def set_tk_fonts(self, n):
        """Tk's own fonts (used by every window part that has no font of its own) follow the chosen size."""
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont",
                     "TkSmallCaptionFont", "TkIconFont", "TkTooltipFont", "TkFixedFont"):
            try: tkfont.nametofont(name).configure(size=n)
            except tk.TclError: pass

    # ---------- the look of every window ----------
    def setup_styles(self):
        """ttk parts (lists, scrollbars) in PdfEdit's look; Tk's own default colours, to know what to restyle."""
        probe = [tk.Frame(self), tk.Label(self), tk.Button(self), tk.Checkbutton(self)]
        self.default_bgs = {w.cget("bg") for w in probe} | {"SystemButtonFace", "#d9d9d9", "#ececec"}
        self.default_fgs = {w.cget("fg") for w in probe[1:]} | {"SystemButtonText", "SystemWindowText", "black", "#000000"}
        for w in probe: w.destroy()
        st = ttk.Style(self)
        try: st.theme_use("clam")                          # (the one theme whose colours can all be set)
        except tk.TclError: pass
        st.configure("Treeview", background="white", fieldbackground="white", foreground=TEXT, bordercolor=BORDER,
                     lightcolor=BORDER, darkcolor=BORDER, borderwidth=1)
        st.map("Treeview", background=[("selected", HOVER_BG)], foreground=[("selected", DIALOG_COLOR)])
        st.configure("Treeview.Heading", background=SOFT_BG, foreground=MUTED, relief="flat", bordercolor=LINE,
                     lightcolor=SOFT_BG, darkcolor=SOFT_BG, padding=(6, 4))
        st.map("Treeview.Heading", background=[("active", HOVER_BG)], foreground=[("active", DIALOG_COLOR)])
        for o in ("Vertical", "Horizontal"):               # light scrollbars (pop-ups) ...
            st.configure(f"{o}.TScrollbar", background="#DDD7D8", troughcolor="white", bordercolor="white",
                         lightcolor="#DDD7D8", darkcolor="#DDD7D8", arrowcolor=MUTED, gripcount=0, arrowsize=14, relief="flat")
            st.map(f"{o}.TScrollbar", background=[("pressed", "#B5AEAF"), ("active", "#C9C2C3")])
            st.configure(f"View.{o}.TScrollbar", background="#D6D2CD", troughcolor=BG, bordercolor=BG,
                         lightcolor="#D6D2CD", darkcolor="#D6D2CD", arrowcolor="#9A948D", gripcount=0, arrowsize=14,
                         relief="flat")                    # ... and ones on the grey beside the page view
            st.map(f"View.{o}.TScrollbar", background=[("pressed", "#B9B3AC"), ("active", "#C9C4BE")])

    def mark_images(self, kind):
        """(off, on) pictures for tick boxes / round choices, sized to the text."""
        px = max(13, round(self.ui_font.metrics("linespace") * 0.78))
        key = (kind, px)
        cache = self.__dict__.setdefault("_marks", {})
        if key not in cache:
            gap = max(6, px // 2)
            cache[key] = tuple(tk.PhotoImage(data=mark_icon(kind, on, px, gap)) for on in (False, True))
        return cache[key]

    def style_button(self, b, surface="white"):
        """A pop-up button: the main one (b.primary) solid maroon, the others soft grey."""
        if getattr(b, "primary", False):
            look = dict(bg=DIALOG_COLOR, fg="white", activebackground=PRIMARY_PRESS, activeforeground="white",
                        highlightbackground=DIALOG_COLOR, highlightcolor=PRIMARY_PRESS, disabledforeground="#C9A3A8",
                        font=self.ui_bold)
            normal, hover = (DIALOG_COLOR, "white"), (PRIMARY_HOVER, "white")
        else:
            look = dict(bg=BUTTON_BG, fg=TEXT, activebackground=PRESS_BG, activeforeground=DIALOG_COLOR,
                        highlightbackground=BUTTON_BG, highlightcolor=DIALOG_COLOR, disabledforeground="#B5AEAF")
            normal, hover = (BUTTON_BG, TEXT), (HOVER_BG, DIALOG_COLOR)
        b.config(relief="flat", bd=0, overrelief="flat", highlightthickness=1, padx=14, pady=5, cursor="hand2", **look)
        if not getattr(b, "themed", False):
            def enter(e):
                if str(b.cget("state")) != "disabled": b.config(bg=b.look[1][0], fg=b.look[1][1])
            b.bind("<Enter>", enter, add="+")
            b.bind("<Leave>", lambda e: b.config(bg=b.look[0][0], fg=b.look[0][1]), add="+")
        b.look, b.themed = (normal, hover), True


    def section(self, d, text):
        """A small spaced-out section name in a pop-up (R E S O L U T I O N)."""
        F = self.ui_font
        tk.Label(d, text=" ".join(text.upper()), font=(F.actual()["family"], max(7, F.actual()["size"] - 2), "bold"),
                 fg=MUTED, anchor="w").pack(fill="x", padx=24, pady=(18, 8))

    def size_box(self, row, n, changed, empty=False):
        """A size box with KB / MB buttons after it, in row: (entry, size() -> bytes, None if empty or -1 if not a
        size). n: the size shown at first, in KB up to 1 MB as everywhere (empty: only
        its unit). changed(): a unit clicked or the box typed in."""
        unit = {"v": "KB" if n < 1048576 else "MB"}
        v = tk.StringVar(row, value="" if empty else f"{max(1, round(n / 1024))}" if unit["v"] == "KB" else f"{n / 1048576:.1f}")
        en = tk.Entry(row, textvariable=v, width=8, font=self.ui_title, justify="center"); en.pack(side="left", padx=8, ipady=2)
        chips = {}
        def paint():
            for u, b in chips.items(): self.paint_chip(b, unit["v"] == u)
        def pick(u): unit["v"] = u; paint(); changed()
        for u in ("KB", "MB"): chips[u] = self.chip(row, u, lambda u=u: pick(u), width=0)
        def size():
            t = v.get().replace(",", ".").strip()
            if not t: return None
            try: x = float(t)
            except ValueError: return -1
            return int(x * (1024 if unit["v"] == "KB" else 1048576)) if x > 0 else -1
        paint(); v.trace_add("write", lambda *_: changed())
        return en, size

    def chip(self, parent, text, command, width=4):
        """One of a row of choice buttons (paint_chip shows which is chosen)."""
        b = tk.Button(parent, text=text, width=width, relief="flat", bd=0, overrelief="flat", pady=5, highlightthickness=1,
                      activebackground=PRESS_BG, activeforeground=DIALOG_COLOR, cursor="hand2", command=command)
        b.no_style = True; b.pack(side="left", padx=(0, 6)); self.paint_chip(b, False)
        return b

    def paint_choices(self, chips, st, off):
        """Rows of choice buttons {(key, value): button}: the chosen one (st[key]) marked, what off(key, value) says
        the device can't do greyed out (Print, Scan)."""
        for (k, v), b in chips.items():
            no = off(k, v)
            b.config(state="disabled" if no else "normal"); self.paint_chip(b, st[k] == v)
            if no: b.config(fg="#BBB")

    def paint_chip(self, b, on):
        b.config(font=self.ui_bold if on else self.ui_font, bg=HOVER_BG if on else "white", fg=DIALOG_COLOR if on else TEXT,
                 highlightbackground=DIALOG_COLOR if on else BORDER)

    def footer(self, d, side="top", gap=16):
        """The strip at the bottom of a pop-up that holds its buttons (main button and Cancel on the right).
        Returns the frame to put the buttons in."""
        f = tk.Frame(d, bg=SOFT_BG); f.pack(side=side, fill="x", pady=(gap, 0) if side == "top" else 0)
        tk.Frame(f, height=1, bg=LINE).pack(fill="x")
        inner = tk.Frame(f, bg=SOFT_BG); inner.pack(fill="x", padx=16, pady=12)
        return inner

    def theme_window(self, top):
        """Give a pop-up and everything in it PdfEdit's look. Parts with colours of their own (colour swatches,
        the button strip) keep them."""
        top.config(bg="white"); self._theme(top, "white")

    def _theme(self, w, surface):
        if getattr(w, "no_theme", False): return
        cls = w.winfo_class()
        try: default = w.cget("bg") in self.default_bgs
        except tk.TclError: default = False
        inside = surface
        if isinstance(w, FontPicker):
            w.config(bd=0, relief="flat", highlightthickness=1, highlightbackground=BORDER,
                     highlightcolor=DIALOG_COLOR)          # (maroon while the arrow keys go to it)
            w.arrow.config(fg=MUTED); return
        if cls in ("Frame", "Toplevel", "Labelframe"):
            relief, bd = str(w.cget("relief")), int(float(w.cget("bd") or 0))
            if cls == "Frame" and bd > 0 and relief != "flat":       # a grouped box: soft panel, thin line
                w.config(relief="flat", bd=0, bg=SOFT_BG, highlightthickness=1, highlightbackground=LINE,
                         highlightcolor=LINE)
            elif default: w.config(bg=surface)
            inside = w.cget("bg")
        elif cls == "Label":
            if default: w.config(bg=surface)
            fg = str(w.cget("fg"))
            if fg in self.default_fgs: w.config(fg=TEXT)
            elif fg.lower() in GREYS: w.config(fg=GREYS[fg.lower()])
        elif cls == "Button":
            if not getattr(w, "no_style", False): self.style_button(w, surface)
        elif cls in ("Checkbutton", "Radiobutton") and MAC:        # (a Mac draws ticks its own way: grey bars here)
            w.config(bg=surface, activebackground=surface, fg=TEXT, highlightthickness=0, cursor="hand2")
        elif cls in ("Checkbutton", "Radiobutton"):
            off, on = self.mark_images("check" if cls == "Checkbutton" else "radio")
            w.config(indicatoron=False, image=off, selectimage=on, tristateimage=off, compound="left", relief="flat",
                     offrelief="flat", overrelief="flat", bd=0, highlightthickness=0, bg=surface, activebackground=surface,
                     selectcolor=surface, fg=TEXT, activeforeground=TEXT, disabledforeground="#B5AEAF", cursor="hand2")
        elif cls in ("Entry", "Spinbox"):
            w.config(relief="flat", bd=4, bg="white", fg=TEXT, highlightthickness=1, highlightbackground=BORDER,
                     highlightcolor=DIALOG_COLOR, insertbackground=TEXT, selectbackground=PRESS_BG, selectforeground=TEXT,
                     disabledbackground=SOFT_BG, readonlybackground=SOFT_BG)
            if cls == "Spinbox":
                w.config(buttonbackground=SOFT_BG, buttonuprelief="flat", buttondownrelief="flat", buttoncursor="hand2")
        elif cls == "Text":
            if str(w.cget("relief")) != "flat" or int(float(w.cget("bd") or 0)) > 0:
                w.config(relief="flat", bd=0, highlightthickness=1, highlightbackground=BORDER, highlightcolor=DIALOG_COLOR,
                         padx=8, pady=6)
            w.config(bg="white", fg=TEXT, insertbackground=TEXT, selectbackground=PRESS_BG, selectforeground=TEXT,
                     inactiveselectbackground="#EFE3E5")
        elif cls == "Canvas":
            if default: w.config(bg=surface)
        for c in w.winfo_children():
            if not isinstance(c, tk.Toplevel): self._theme(c, inside)

    def message(self, title, text, kind="info", buttons=(("OK", True),), parent=None):
        """PdfEdit's own message box (Windows' standard one can't change its text size): uses the chosen text
        size, sits in the middle of the screen. Returns the value of the button clicked (Esc / X: the last)."""
        owner = parent or self
        d = Dialog(owner); d.title(title); d.resizable(False, False)
        if owner.winfo_viewable(): d.transient(owner)
        res = [buttons[-1][1]]
        body = tk.Frame(d); body.pack(fill="both", expand=True, padx=24, pady=(22, 0))
        try:
            d.badge = tk.PhotoImage(data=badge_icon(kind, max(28, round(self.ui_font.metrics("linespace") * 1.9))))
            tk.Label(body, image=d.badge).pack(side="left", anchor="n", padx=(0, 16))
        except Exception: pass
        tk.Label(body, text=text, font=self.ui_font, justify="left", anchor="w",
                 wraplength=self.ui_font.measure("0") * 64).pack(side="left", fill="both", pady=(2, 0))
        bf = self.footer(d, gap=20)
        def pick(v): res[0] = v; d.destroy()
        btns = []
        for k, (label, value) in reversed(list(enumerate(buttons))):   # right-aligned, in the given order
            b = tk.Button(bf, text=label, width=max(10, len(label) + 2), font=self.ui_font, command=lambda v=value: pick(v))
            b.primary = k == 0                             # the first button is the main one
            b.pack(side="right", padx=(8, 0)); btns.append(b)
        btns[-1].focus_set()                               # the first button is the default
        d.bind("<Return>", lambda e: pick(buttons[0][1])); d.bind("<Escape>", lambda e: pick(buttons[-1][1]))
        d.protocol("WM_DELETE_WINDOW", lambda: pick(buttons[-1][1]))
        center_on_screen(d, self); d.lift(); d.grab_set(); owner.wait_window(d)
        return res[0]

    def ask_yes_no(self, title, text, parent=None):
        return self.message(title, text, "question", (("Yes", True), ("No", False)), parent)
    def info(self, title, text, parent=None): self.message(title, text, "information", parent=parent)
    def warn(self, title, text, parent=None): self.message(title, text, "warning", parent=parent)
    def error(self, title, text, parent=None): self.message(title, text, "error", parent=parent)

    def bar_px(self, n):
        """n pixels of the design at this screen's scale (100 %: as they are)."""
        return max(1, round(n * self.bar_scale))

    def size_bar(self):
        """The bars' measurements (design "A", slim): their words are the chosen Text Size; icons as tall as a line
        of it, buttons a line plus 12 px, the top bar 10 px taller (38 px at 13 px words), the status bar a line plus
        6 px; the PDF mark 6 px less than a button; spaces in screen pixels (bar_px). Also the File menu (size_menu) and
        the tool panel (size_tools)."""
        self.bar_scale = self.winfo_fpixels("1i") / 96
        P, n = self.bar_px, self.ui_font.cget("size")
        for f in (self.bar_font, self.bar_bold, self.bar_small): f.configure(size=n)
        self.line = self.bar_font.metrics("linespace")
        self.icon_px = max(12, round(self.line * 0.95))
        I, B = self.icon_px, self.line + P(12)
        self.btn_h = B
        self.bar.config(height=B + P(10)); self.sbar.config(height=self.line + P(6))
        for b in self.bar_items:
            if not b: continue
            b.label = getattr(b, "label", b.text)
            b.sizes = {False: (B, B), True: (I + P(6) + self.bar_font.measure(b.label) + 2 * P(10) if b.label else B, B)}
        self.bar_words = None
        self.find_btn.layout(P(7), size=(B, B), icon_px=I)
        c, m = self.brand, B - P(6)                        # the PDF mark (the File menu)
        self.bar_tiny.configure(size=-max(7, round(m * 0.39)))
        c.config(width=m, height=m); c.delete("all")
        c.create_image(0, 0, anchor="nw", image=PillButton.shape(m, m, round(m / 4), DIALOG_COLOR))
        c.create_text(m / 2, m / 2 - text_lift(self, self.bar_tiny), text="PDF", fill="#FFFFFF", font=self.bar_tiny)
        self.size_menu()
        self._zoom_text = None; self.draw_zoom(getattr(self, "zoom_shown", "100%"))
        self.show_lock()
        if hasattr(self, "tool_sections"): self.size_tools()
        self.after_idle(self.layout_bar)

    def size_menu(self):
        """The File menu spaced as the tool panel (rows a button tall, the icon 10 px in, 11 px before the words, 12 px
        after the keys). Tk on Windows makes a row its picture's height + 1 px, puts the picture at the menu's 1 px
        border and the words 2 px after it, and the keys at the right edge: so the icon's picture carries the space
        (and trailing spaces the keys'). macOS spaces its own menus."""
        P, I, B = self.bar_px, self.icon_px, self.btn_h
        pad = "" if MAC else " " * max(1, round(P(12) / self.ui_font.measure(" ")))
        for label, (icon, keys) in self.menu_items.items():
            pic = icon_photo(icon, I, "#77706A", 1.8) if MAC else \
                  icon_photo(icon, I, "#77706A", 1.8, tall=B - 1, lead=P(10) - 1, gap=P(11) - 2)
            self.file_menu.entryconfig(self.file_menu.index(label), image=pic, accelerator=keys + pad if keys else "")

    def post_file_menu(self):
        b = self.brand
        self.file_menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height() + self.bar_px(10))

    def set_text_size(self, n, remember=True):
        """Text size (points) of the toolbar buttons, File menu, lock indicator and status text."""
        self.ui_font.configure(size=n); self.ui_bold.configure(size=n); self.ui_title.configure(size=n)
        self.ui_mono.configure(size=n); self.set_tk_fonts(n)
        self.size_bar()
        self.resize_tools(); self.place_hint(); self.relayout()   # (the panel takes its new width)
        if remember: save_setting("text_size", n)

    def ask_text_size(self):
        """File > Text Size: type a number; the toolbar changes as you type. OK keeps it, Cancel goes back."""
        old = self.ui_font.cget("size")
        d = Dialog(self); d.title("Text Size"); d.transient(self); d.resizable(False, False)
        tk.Label(d, text="Text size of the buttons and status bar", font=self.ui_title,
                 anchor="w").pack(fill="x", padx=20, pady=(18, 4))
        tk.Label(d, text=f"Enter a number from {TEXT_SIZE_MIN} to {TEXT_SIZE_MAX}  (default {self.default_text_size})",
                 font=self.ui_font, fg="#444", anchor="w").pack(fill="x", padx=20, pady=(0, 10))
        v = tk.StringVar(value=str(old))
        sp = tk.Spinbox(d, from_=TEXT_SIZE_MIN, to=TEXT_SIZE_MAX, increment=1, textvariable=v, width=6,
                        font=self.ui_title, justify="center")
        sp.pack(padx=20, anchor="w", ipady=3)
        err = tk.Label(d, text="", fg=ERROR, font=self.ui_font, anchor="w"); err.pack(fill="x", padx=20, pady=(4, 0))
        def value():
            try: n = int(v.get().strip())
            except ValueError: return None
            return n if TEXT_SIZE_MIN <= n <= TEXT_SIZE_MAX else None
        def preview(*_):
            n = value()
            if n is None:
                err.config(text=f"Please enter a whole number from {TEXT_SIZE_MIN} to {TEXT_SIZE_MAX}")
            else:
                err.config(text=""); self.set_text_size(n, remember=False)
                center_on_screen(d, self)                  # this window grows/shrinks with the size: keep it centred
        v.trace_add("write", preview)
        def ok(e=None):
            n = value()
            if n is None: return preview()
            self.set_text_size(n); d.destroy(); self.say(f"Text size {n}")
        def cancel(e=None):
            self.set_text_size(old, remember=False); d.destroy()
        def default():
            v.set(str(self.default_text_size))
        bf = self.footer(d, gap=10)
        tk.Button(bf, text="Default", width=10, font=self.ui_font, command=default).pack(side="left")
        tk.Button(bf, text="Cancel", width=10, font=self.ui_font, command=cancel).pack(side="right", padx=(8, 0))
        b = tk.Button(bf, text="OK", width=10, font=self.ui_font, command=ok); b.primary = True; b.pack(side="right")
        d.bind("<Return>", ok); d.bind("<Escape>", cancel); d.protocol("WM_DELETE_WINDOW", cancel)
        center_on_screen(d, self); sp.focus_set(); sp.selection_range(0, "end"); d.grab_set()

    def show_lock(self):
        """The protection, top right: locked (with the password), restricted, unlocked-until-you-save, or not."""
        if not self.doc: state, text = "open", ""
        elif self.password: state, text = "locked", f"Locked   password: \u201c{self.password}\u201d"
        elif self.protected(): state, text = "locked", "Restricted   (no open password)"
        elif self.file_locked: state, text = "unlocked", "Unlocked   (Save to apply)"
        else: state, text = "open", "Not protected"
        b, P = self.lock, self.bar_px
        b.text, b.icon = text, "lock_closed" if state == "locked" else "lock_open"
        b.fg = b.icon_fg = LOCKED_COLOR if state == "locked" else UNLOCKED_COLOR
        if text: b.layout(P(7), size=(self.icon_px + P(6) + self.bar_font.measure(text) + 2 * P(10), self.btn_h),
                          icon_px=self.icon_px, gap=P(6))
        else: b.config(width=1)
        self.layout_bar()

    def remove_security(self):
        """Remove the open password and all restrictions; the next Save writes the PDF unprotected. Can be undone."""
        if not self.doc: return
        if not self.protected():
            return self.say("This PDF has no password or restrictions")
        pos = self.cv.yview()[0]
        self.checkpoint()
        plain = self.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE, no_new_id=True)   # same content, no encryption
        self.doc.close(); self.doc = pymupdf.open("pdf", plain); self.password = self.limits = None
        reset_cache(); self.reset(); self.cv.yview_moveto(pos); self.set_title()
        self.say("Unlocked: Save to write the PDF without password or restrictions   (Undo to revert)")

    def sanitize(self):
        """Remove all metadata (document info, XMP, file ID, application data); the next Save writes the
        PDF without it. Can be undone until you save."""
        if not self.doc: return
        if not metadata_found(self.doc):
            return self.say("This PDF has no metadata to remove")
        self.checkpoint()
        sanitize(self.doc)
        self.say("Sanitized: all hidden document information removed. Save to write the PDF without it   (Undo to revert)")

    def ask_password(self, name, doc, owner=None):
        """Ask for the password of a protected PDF until it is right; returns it, or None if cancelled."""
        owner = owner or self
        d = Dialog(owner); d.title("Password required"); d.resizable(False, False)
        if owner.winfo_viewable(): d.transient(owner)
        res, v, keep = [None], tk.StringVar(), tk.BooleanVar(value=True)
        tk.Label(d, text=f"{name} is password protected.", font=self.ui_title, anchor="w").pack(fill="x", padx=24, pady=(20, 2))
        tk.Label(d, text="No matching password in passwords.txt. Enter the password to open it:",
                 font=self.ui_font, fg="#555", anchor="w").pack(fill="x", padx=24, pady=(0, 10))
        en = tk.Entry(d, textvariable=v, show="•", font=self.ui_font, width=36); en.pack(fill="x", padx=24, ipady=2)
        err = tk.Label(d, text="", fg=ERROR, font=self.ui_bold, anchor="w"); err.pack(fill="x", padx=24, pady=(4, 0))
        tk.Checkbutton(d, text="Remember this password in passwords.txt", variable=keep, anchor="w", font=self.ui_font).pack(fill="x", padx=24)
        def ok(e=None):
            pw = v.get()
            if pw and doc.authenticate(pw):
                if keep.get():
                    try: remember_password(pw)
                    except OSError as x: self.warn("PdfEdit", f"Could not write passwords.txt:\n{x}", parent=d)
                res[0] = pw; d.destroy()
            else:
                err.config(text="Wrong password, try again."); v.set(""); en.focus_set()
        bf = self.footer(d, gap=14)
        tk.Button(bf, text="Cancel", width=10, font=self.ui_font, command=d.destroy).pack(side="right", padx=(8, 0))
        b = tk.Button(bf, text="Open", width=10, font=self.ui_font, command=ok); b.primary = True; b.pack(side="right")
        d.bind("<Return>", ok)
        center_on_screen(d, self); d.lift(); d.attributes("-topmost", True)    # in front, middle of the screen
        d.after(300, lambda: d.winfo_exists() and d.attributes("-topmost", False))
        en.focus_force(); d.grab_set(); owner.wait_window(d)
        return res[0]

    def open(self):
        """Open one PDF or several (each its own, in the file list on the file's name)."""
        for p in filedialog.askopenfilenames(parent=self, filetypes=[("PDF", "*.pdf")]): self.add_document(p)

    # --- several PDFs open: one shown, the others kept as they were (the list on the file's name) ---

    DOC_STATE = ("doc", "path", "undo", "redo", "password", "limits", "is_new", "dirty", "new_size", "saved_at",
                 "file_locked", "compact", "custom_colours", "zoom", "fitted", "fit_size")

    def leave(self):
        """Before another document is shown (or this one replaced): a form field being typed in is kept, Erase
        mode and a tool open in the panel (or Organize) end."""
        if self.filling: self.filling(True)
        if self.erasing: self.erase_off()
        self.end_edit()

    def stash(self):
        """Keep the shown document as it is (its Undo, zoom and place in the view) in its entry of self.files."""
        st = self.files[self.cur]
        for k in self.DOC_STATE: st[k] = getattr(self, k)
        st["view"] = (self.cv.canvasx(0), self.cv.canvasy(0))

    def show_document(self, k):
        """Show the document of entry k of self.files, as it was left."""
        self.cur, st = k, self.files[k]
        for key in self.DOC_STATE: setattr(self, key, st[key])
        self.hide_hint(); reset_cache(); self.set_title(); self.reset()
        if self.fitted: self.fit_again()
        else: self.view_to(*st["view"]); self.show()

    def switch_to(self, k):
        """Another open document (from the file list, Ctrl+Tab)."""
        if k == self.cur or not 0 <= k < len(self.files): return
        self.leave(); self.stash(); self.show_document(k)

    def next_document(self, step):
        if len(self.files) > 1: self.switch_to((self.cur + step) % len(self.files))
        return "break"                                     # (Ctrl+Tab: not the next field)

    def add_document(self, path, data=None):
        """Open another PDF beside those open (shown at once); one already open is shown instead. With data: a new
        PDF not saved yet (Convert, Scan), path the name suggested for it. False if it was not opened."""
        for k, st in enumerate(self.files):
            if data is None and k != self.cur and not st["is_new"] and same_file(st["path"], path):
                return self.switch_to(k) or True
        if data is None and self.doc and not self.is_new and same_file(self.path, path): return True
        if not self.doc:
            try: return self.load(path, data=data)
            except Exception as e: return self.error("PdfEdit", f"Could not open file:\n{e}") or False
        self.leave(); self.stash(); was = self.cur
        self.files.append({}); self.cur = len(self.files) - 1; self.doc = None
        try: ok = self.load(path, data=data)
        except Exception as e: ok = self.error("PdfEdit", f"Could not open file:\n{e}") or False
        if not ok: del self.files[-1]; self.show_document(was)
        return ok

    def close_document(self, k):
        """Close one of the open documents (the cross in the file list), asking about unsaved edits."""
        self.switch_to(k)
        if self.dirty and not self.keep_or_drop(): return
        self.doc.close(); del self.files[self.cur]
        self.show_document(min(self.cur, len(self.files) - 1))

    # --- continuous view: all pages stacked, only the visible ones are rendered ---

    def reset_keep_view(self):
        """Re-render after a change that keeps every page's size (colours, watermarks): the view stays
        exactly where it was, to the pixel."""
        x, y = self.cv.canvasx(0), self.cv.canvasy(0)
        reset_cache(); self.reset()
        self.view_to(x, y); self.show()

    def reset(self):
        """Forget rendered pages and text positions (after an edit, undo or new file) and redraw."""
        if getattr(self, "_anim", None):                   # a new document mid-zoom: stop the zoom
            if self._anim_job: self.after_cancel(self._anim_job)
            self._anim, self._anim_job = None, None; self.cv.delete("zoomprev")
        if self.locked: self.unlock()                      # (Undo or another document: the locked picture may be gone)
        self.imgs, self.spans, self.pics, self.tables, self.infos, self.fields = {}, {}, {}, {}, {}, {}
        self.cv.delete("img"); self.draw()

    def draw(self, render=True):
        """Lay out the pages. Already rendered pages are kept and moved (at their old size until the
        new rendering replaces them), so there is no blank flash while zooming."""
        if not self.doc: return
        if self.filling: self.filling(True)                # (a form field being typed in: kept before it moves)
        self.tops, self.lefts, sizes, w, h = self._layout(self.zoom, self.cv.winfo_width(),
                                                                self.cv.winfo_height())
        self.cv.delete("page"); self.cv.delete("hl")
        for x, y, (pw, ph) in zip(self.lefts, self.tops, sizes):
            self.cv.create_rectangle(x, y, x + pw, y + ph, fill="white", width=0, tags="page")
        for i, got in self.imgs.items():
            self.cv.coords(f"img{i}", self.lefts[i] + got[3][0], self.tops[i] + got[3][1])
        self.cv.tag_raise("img")
        self.cv.configure(scrollregion=(0, 0, w, h))
        if render: self.show()

    def scrolled(self, bar, first, last, over=None, then=None):
        """The view moved: its scrollbar (shown over the view's edge only when there is more to see), the pages
        (over, then: another view, Organize's, and what draws its pages)."""
        bar.set(first, last); over = over or self.cv
        if float(first) <= 0 and float(last) >= 1: bar.place_forget()
        elif bar is not self.hsb: bar.place(in_=over, relx=1, anchor="ne", relheight=1)
        else: bar.place(in_=self.cv, rely=1, anchor="sw", relwidth=1, width=-self.sb.winfo_width() if self.sb.winfo_ismapped() else 0)
        self.after_idle(then or self.show)

    def current(self):
        return self.page_at(self.cv.canvasy(self.cv.winfo_height() / 2))

    def page_at(self, y):
        return max(0, next((i for i, t in enumerate(self.tops) if t > y), len(self.tops)) - 1)

    def show(self):
        if not self.tops: return
        a, b = self.page_at(self.cv.canvasy(0)), self.page_at(self.cv.canvasy(self.cv.winfo_height()))
        for i in list(self.imgs):                         # free pages far away
            if i < a - 2 or i > b + 2: del self.imgs[i]; self.cv.delete(f"img{i}")
        cw, ch = self.cv.winfo_width(), self.cv.winfo_height()
        vx, vy = self.cv.canvasx(0), self.cv.canvasy(0)
        z = self.zoom
        for i in range(a, b + 1):
            page = self.page_shown(i)
            W, H = math.ceil(page.rect.width * z), math.ceil(page.rect.height * z)
            # the part of the page in view, in its pixels (a page over RENDER_MAX is drawn only round the view)
            seen = (max(0, vx - self.lefts[i]), max(0, vy - self.tops[i]),
                    min(W, vx + cw - self.lefts[i]), min(H, vy + ch - self.tops[i]))
            got = self.imgs.get(i)
            if not got or got[1] != z or not (got[3][0] <= seen[0] and got[3][1] <= seen[1] and
                                              got[3][0] + got[2].width >= seen[2] and got[3][1] + got[2].height >= seen[3]):
                if W * H <= self.RENDER_MAX: part = (0, 0, W, H)
                else:                                      # (and half a window round it, for scrolling)
                    part = (max(0, seen[0] - cw / 2), max(0, seen[1] - ch / 2), min(W, seen[2] + cw / 2), min(H, seen[3] + ch / 2))
                r = page.rect
                pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False,
                                      clip=pymupdf.Rect(r.x0 + part[0] / z, r.y0 + part[1] / z, r.x0 + part[2] / z, r.y0 + part[3] / z))
                # PPM = raw pixels: Tk shows it almost instantly (PNG took 30-180 ms to pack and unpack per page)
                got = self.imgs[i] = (tk.PhotoImage(data=pix.tobytes("ppm")), z, pix,   # pix: for smooth zooming
                                      (pix.x - round(r.x0 * z), pix.y - round(r.y0 * z)))   # (where the part is on the page)
            x, y = self.lefts[i] + got[3][0], self.tops[i] + got[3][1]
            if self.cv.find_withtag(f"img{i}"):
                self.cv.itemconfigure(f"img{i}", image=got[0]); self.cv.coords(f"img{i}", x, y)
            else:
                self.cv.create_image(x, y, image=got[0], anchor="nw", tags=(f"img{i}", "img"))
        self.draw_shadows(a, b)
        if self.edit: self.edit_follow()
        self.draw_marks()
        i = self.current()
        self.show_page_info(i)
        self.draw_zoom(f"{round(self.zoom / self.actual * 100)}%")
        if time.time() > self._note_until:               # don't hide a message that was just shown
            self.status.config(text="Ready")

    def draw_shadows(self, a, b):
        """The soft shadow under pages a..b, as the design's (14 px lower, 40 px blur, 8 %; and 1 px, 2 px, 6 %): on the
        plain grey it is a few nested grey boxes, darker towards the page."""
        self.cv.delete("shadow")
        base = [int(BG[k:k + 2], 16) for k in (1, 3, 5)]
        grey = lambda a: "#%02x%02x%02x" % tuple(round(c * (1 - a)) for c in base)
        rings = [(d + 2, 14, grey(0.08 * 0.5 * math.erfc(d / 28.3))) for d in range(38, -1, -4)] + [(1, 1, grey(0.07))]
        for i in range(a, b + 1):
            x0, y0 = self.lefts[i], self.tops[i]
            x1, y1 = x0 + math.ceil(self.doc[i].rect.width * self.zoom), y0 + math.ceil(self.doc[i].rect.height * self.zoom)
            for e, dy, colour in rings:
                self.cv.create_rectangle(x0 - e, y0 + dy - e, x1 + e, y1 + dy + e, fill=colour, width=0, tags="shadow")
        self.cv.tag_lower("shadow")

    def goto(self, i):
        i = min(max(i, 0), len(self.tops) - 1)
        self.cv.yview_moveto((self.tops[i] - PAGE_MARGIN) / float(self.cv.cget("scrollregion").split()[3]))

    ZOOM_TIME = 0.18                                      # seconds for one smooth zoom step
    RENDER_MAX = 25_000_000                               # pixels: a page larger than this at the zoom is drawn round the view

    def view_space(self):
        """(width, height) in px a page has in the page view: below the hint bar while it shows, PAGE_MARGIN round it."""
        m = PAGE_MARGIN
        return (self.cv.winfo_width() - 2 * m,
                self.cv.winfo_height() - 2 * m - (self.hint.winfo_reqheight() if getattr(self, "hint_on", False) else 0))

    def fit_again(self):
        """A document opens at Fit, and stays fitted as the window gets its size (or is resized) until it is zoomed
        (only the window's size: a bar or panel showing in it doesn't change the zoom; none before the page view is
        on screen, when it has no size yet)."""
        size, view = (self.winfo_width(), self.winfo_height()), (self.cv.winfo_width(), self.cv.winfo_height())
        settling = size == self.fit_size and view != self.fit_view and time.time() - self.fit_at < 1   # (its layout
        if self.doc and self.fitted and (size != self.fit_size or settling) and min(view) > 50:      #  still moving)
            self.zoom, self.fit_size, self.fit_view, self.fit_at = self.fit_zoom(0), size, view, time.time()

    def fit_zoom(self, i):
        """The zoom at which the whole of page i fits in the window."""
        (W, H), r = self.view_space(), self.doc[i].rect
        return max(0.01, min((W - 1) / r.width, (H - 1) / r.height))

    def set_zoom(self, f):
        """Zoom in or out smoothly around the middle of the window (like a map): the spot in the middle
        stays there while the page grows or shrinks, then the sharp pages replace the preview at once.
        f: a factor, None for 1:1, "fit" for the whole page in view (it is then centred)."""
        if self.organizer: return self.organizer.zoom(f)  # (Organize: its pages bigger or smaller)
        if not self.doc or not self.tops: return
        self.fitted = False
        a = self._anim
        start = a["target"] if a else self.zoom
        cw, ch = self.cv.winfo_width(), self.cv.winfo_height()
        mx, my = self.cv.canvasx(cw / 2), self.cv.canvasy(ch / 2)
        i = self.page_at(my)
        fit = self.fit_zoom(i)
        target = self.actual if f is None else fit if f == "fit" else min(max(5, fit), max(min(0.3, fit), start * f))
        if a:                                              # zooming again during a zoom: continue from here
            a.update(z_from=a["z_now"], target=target, t0=time.time())
            return
        if f == "fit":                                     # (the page's middle, to put in the window's middle)
            r = self.doc[i].rect; mx, my = self.lefts[i] + r.width * self.zoom / 2, self.tops[i] + r.height * self.zoom / 2
        anchor = (i, (mx - self.lefts[i]) / self.zoom, (my - self.tops[i]) / self.zoom)   # that spot, in page units
        self.cv.delete("zoomprev")
        self.cv.create_image(self.cv.canvasx(0), self.cv.canvasy(0), anchor="nw", tags="zoomprev")
        self._anim = dict(anchor=anchor, z_from=self.zoom, z_now=self.zoom, target=target, t0=time.time(),
                          size=(cw, ch), frame=None)
        self._zoom_step()

    def _layout(self, z, W, H):
        """Page positions at zoom z for a window W x H: tops, lefts, sizes, the scroll area's width and
        height. A page has PAGE_MARGIN of grey on every side where it reaches the edge of the page view, and is
        centred when it is narrower. The scroll area is at least the window (pages shorter than it stay at the top:
        nothing to scroll, so Undo, the mouse wheel and redraws never move them). While the hint bar shows, the
        pages start below it (it covers nothing)."""
        m = PAGE_MARGIN
        y = m + (self.hint.winfo_reqheight() if getattr(self, "hint_on", False) else 0)
        tops, lefts, sizes, maxw = [], [], [], 0
        for p in self.doc:
            w, h = math.ceil(p.rect.width * z), math.ceil(p.rect.height * z)     # whole pixels, as pages are drawn
            tops.append(y); lefts.append(max(m, (W - w) // 2)); sizes.append((w, h))
            y += h + m; maxw = max(maxw, w)
        return tops, lefts, sizes, max(W, maxw + 2 * m), max(H, y)

    def view_to(self, x, y):
        """Scroll the view so that canvas point (x, y) is at its top-left (wherever the scroll area starts)."""
        x0, y0, x1, y1 = (float(v) for v in str(self.cv.cget("scrollregion")).split())
        if x1 > x0: self.cv.xview_moveto((x - x0) / (x1 - x0))
        if y1 > y0: self.cv.yview_moveto((y - y0) / (y1 - y0))

    def _view_at(self, z):
        """Layout at zoom z and the top-left of the view that keeps the anchor in the middle (kept inside
        the pages, as scrolling would)."""
        a = self._anim; cw, ch = a["size"]
        tops, lefts, sizes, TW, TH = self._layout(z, cw, ch)
        i, px, py = a["anchor"]
        vx = min(max(0, lefts[i] + px * z - cw / 2), max(0, TW - cw))
        vy = min(max(0, tops[i] + py * z - ch / 2), max(0, TH - ch))
        return tops, lefts, sizes, vx, vy

    def _zoom_step(self):
        """One frame of the smooth zoom: the pictures already on screen, scaled, in one window-sized image."""
        from PIL import Image
        a = self._anim
        if a is None: return
        t = min(1.0, (time.time() - a["t0"]) / self.ZOOM_TIME)
        e = 1 - (1 - t) ** 3                               # ease out: fast start, gentle stop
        z = a["z_from"] * (a["target"] / a["z_from"]) ** e
        a["z_now"] = z
        cw, ch = a["size"]
        tops, lefts, sizes, vx, vy = self._view_at(z)
        frame = Image.new("RGB", (cw, ch), BG)
        first = max(0, self.page_at_list(tops, vy) - 1)
        for k in range(first, len(tops)):
            sx, sy = lefts[k] - vx, tops[k] - vy
            w, h = sizes[k]
            if sy > ch: break
            if sx + w < 0 or sy + h < 0 or sx > cw: continue
            # the part of page k that is in the window, on screen and in page units
            x0, y0, x1, y1 = max(0, sx), max(0, sy), min(cw, sx + w), min(ch, sy + h)
            if x1 - x0 < 1 or y1 - y0 < 1: continue
            box = (int(x0), int(y0), int(x1), int(y1))
            frame.paste((255, 255, 255), box)
            got = self.imgs.get(k)
            if got:
                pix, f, (ox, oy) = got[2], got[1] / z, got[3]          # (f: rendered pixels per pixel now)
                c = [max(0, (x0 - sx) * f - ox), max(0, (y0 - sy) * f - oy),
                     min(pix.width, (x1 - sx) * f - ox), min(pix.height, (y1 - sy) * f - oy)]
                to = [round(sx + (c[0] + ox) / f), round(sy + (c[1] + oy) / f), round(sx + (c[2] + ox) / f), round(sy + (c[3] + oy) / f)]
                if c[2] - c[0] >= 1 and c[3] - c[1] >= 1 and to[2] > to[0] and to[3] > to[1]:
                    buf = pix.samples_mv if hasattr(pix, "samples_mv") else pix.samples           # no copy
                    src = Image.frombuffer("RGB", (pix.width, pix.height), buf, "raw", "RGB", pix.stride, 1)
                    frame.paste(src.resize((to[2] - to[0], to[3] - to[1]), Image.BILINEAR, box=tuple(c)), to[:2])
        a["frame"] = tk.PhotoImage(data=b"P6 %d %d 255\n" % (cw, ch) + frame.tobytes())
        self.cv.itemconfigure("zoomprev", image=a["frame"]); self.cv.tag_raise("zoomprev")
        if t < 1:
            self._anim_job = self.after(12, self._zoom_step)
        else:
            self._zoom_finish()

    def page_at_list(self, tops, y):
        return max(0, next((i for i, t in enumerate(tops) if t > y), len(tops)) - 1)

    def _zoom_finish(self):
        """Zoom reached: lay out the pages, scroll to the same view, render the sharp pages, and only then
        remove the preview. All in one go, so the screen changes once, from preview to sharp pages."""
        a = self._anim
        self.zoom = a["target"]
        vx, vy = self._view_at(self.zoom)[-2:]
        self.draw(render=False)
        self.view_to(vx, vy)                               # where the preview was
        self.cv.coords("zoomprev", self.cv.canvasx(0), self.cv.canvasy(0)); self.cv.tag_raise("zoomprev")
        self.show()
        self.cv.delete("zoomprev")
        self._anim = None; self._anim_job = None

    # --- editing ---

    def span_box(self, i, s):
        """Where text run s of page i is on the screen (canvas coordinates), rotated pages included."""
        r = (pymupdf.Rect(s["bbox"]) * self.doc[i].rotation_matrix).normalize()
        return (self.lefts[i] + r.x0 * self.zoom, self.tops[i] + r.y0 * self.zoom,
                self.lefts[i] + r.x1 * self.zoom, self.tops[i] + r.y1 * self.zoom)

    def span_at(self, e):
        if not self.tops: return None, None
        cx, cy, i = self.mouse_page(e)
        if i not in self.spans: self.spans[i] = list(spans(self.doc[i]))
        for s in self.spans[i]:
            x0, y0, x1, y1 = self.span_box(i, s)
            if x0 <= cx <= x1 and y0 <= cy <= y1: return i, s
        return i, None

    BORDER_GRIP = 4                                       # pixels either side of a text box's border that grab it
    SNAP = 7                                              # pixels: closer than this to another item's edge = aligned
    GUIDE = "#e0218a"                                     # colour of the alignment lines

    def page_changed(self, i):
        """Page i was edited: forget what was found on it and draw it again."""
        reset_cache()
        for found in (self.imgs, self.spans, getattr(self, "pics", {}), getattr(self, "tables", {}), self.infos, self.fields):
            found.pop(i, None)
        self.cv.delete(f"img{i}"); self.show()

    def mouse_page(self, e):
        """Where the mouse is on the page view (canvas coordinates), and the page under it."""
        cx, cy = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        return cx, cy, self.page_at(cy)

    def load_items(self, i):
        """Find page i's text runs and movable pictures, once (scans and page backgrounds can't be moved)."""
        if i not in self.spans: self.spans[i] = list(spans(self.doc[i]))
        if not hasattr(self, "pics"): self.pics = {}
        if i not in self.pics:
            try:
                area = abs(self.doc[i].rect)
                self.pics[i] = [q for q in page_pictures(self.doc[i]) if abs(q["bbox"] & self.doc[i].rect) < 0.85 * area]
            except Exception:
                self.pics[i] = []

    def page_items(self, i):
        """The texts and (movable) pictures of page i."""
        self.load_items(i)
        return [s for s in self.spans[i] if s["text"].strip()] + self.pics[i]

    def span_base(self, i, s):
        """Where a text run's letters sit on the screen: (x where it starts, y of its baseline), or None when
        the text doesn't run left to right on the screen."""
        if "origin" not in s: return None
        m = self.doc[i].rotation_matrix
        a = pymupdf.Point(s["origin"]) * m
        d = s.get("dir", (1, 0)); b = pymupdf.Point(s["origin"][0] + d[0] * 10, s["origin"][1] + d[1] * 10) * m
        if b.x - a.x < 9 or abs(b.y - a.y) > 0.5: return None
        return self.lefts[i] + a.x * self.zoom, self.tops[i] + a.y * self.zoom

    def snap_lines(self, i, skip=None):
        """Lines of the other items on page i, on screen: ([(x, box)], [(y, box)], [(baseline y, box)]) - where
        texts start and end, the edges of pictures, and the lines texts sit on (their baselines)."""
        items = self.page_items(i)
        key = (i, self.zoom, self.lefts[i], self.tops[i], id(skip), id(self.spans[i]), id(self.pics[i]))
        got = getattr(self, "_snap", None)
        if got and got[0] == key: return got[1]
        xs, ys, bases = [], [], []
        for it in items:
            if it is skip: continue
            b = self.span_box(i, it)
            if b[2] - b[0] < 1 or b[3] - b[1] < 1: continue
            base = None if "xref" in it else self.span_base(i, it)
            if base:                                       # text: where its letters start, its end, its baseline
                xs += [(base[0], b), (b[2], b)]; bases.append((base[1], b))
            else:                                          # picture: its edges
                xs += [(b[0], b), (b[2], b)]; ys += [(b[1], b), (b[3], b)]
        self._snap = (key, (xs, ys, bases))
        return xs, ys, bases

    def snap(self, values, lines):
        """The shift (closest first) that lines one of values up with one of lines, and that line: (shift, (v, box))
        or (0, None) when none is within SNAP pixels."""
        best = (self.SNAP + 0.01, None)
        for v in values:
            for t in lines:
                if abs(t[0] - v) < abs(best[0]): best = (t[0] - v, t)
        return best if best[1] else (0, None)

    def draw_guides(self, i, gx=None, gy=None, box=None, cross=None):
        """Alignment lines: a line through x = gx[0] / y = gy[0], from the item it lines up with (gx[1] / gy[1])
        to box. cross: (x, y) of the Add Text point - its lines run over the whole page, pink where aligned."""
        self.cv.delete("guide")
        L, T = self.lefts[i], self.tops[i]; r = self.doc[i].rect
        R, B = L + r.width * self.zoom, T + r.height * self.zoom
        if cross:
            x, y = cross
            self.cv.create_line(x, T, x, B, fill=self.GUIDE if gx else "#7aa7e6", dash=() if gx else (4, 3), tags="guide")
            self.cv.create_line(L, y, R, y, fill=self.GUIDE if gy else "#7aa7e6", dash=() if gy else (4, 3), tags="guide")
        for g, vertical in ((gx, True), (gy, False)):
            if not g or not g[1]: continue
            v, other = g[0], g[1][1]
            if cross:                                      # mark the item it lines up with
                self.cv.create_rectangle(*other, outline=self.GUIDE, dash=(2, 2), tags="guide"); continue
            boxes = [other] + ([box] if box else [])
            if vertical:
                self.cv.create_line(v, min(b[1] for b in boxes) - 6, v, max(b[3] for b in boxes) + 6, fill=self.GUIDE, tags="guide")
            else:
                self.cv.create_line(min(b[0] for b in boxes) - 6, v, max(b[2] for b in boxes) + 6, v, fill=self.GUIDE, tags="guide")
        self.cv.tag_raise("guide")

    def add_point(self, e):
        """Where Add Text would put the text for this mouse position: (page, x, y) on screen - x where its letters
        start, y the line they sit on (baseline) - lined up with a nearby text's start and baseline (or a
        picture's edges) when close, and the lines it lines up with."""
        i = self.page_at(self.cv.canvasy(e.y))
        x, y = self._clamp(i, e)
        xs, ys, bases = self.snap_lines(i)
        dx, gx = self.snap([x], xs); dy, gy = self.snap([y], bases + ys)
        return i, x + dx, y + dy, (x + dx, gx) if gx else None, (y + dy, gy) if gy else None

    def border_at(self, e):
        """(page, text run or picture) whose blue box border is under the mouse (within BORDER_GRIP pixels),
        or (None, None). Text comes first; a picture is a dict with "xref"."""
        if not self.tops: return None, None
        cx, cy, i = self.mouse_page(e)
        self.load_items(i)
        for s in self.spans[i] + list(reversed(self.pics[i])):  # (the picture drawn last is on top)
            if near_outline(self.item_quad(i, s), cx, cy, self.BORDER_GRIP): return i, s   # (turned frames too)
        return None, None

    def picture_at(self, e, scans=False):
        """(page, picture) the mouse is over (the one drawn last when they overlap), or (None, None).
        Scans and page backgrounds (BORDER_GRIP's 85% rule) count only with scans (the right-click menu)."""
        if not self.tops: return None, None
        cx, cy, i = self.mouse_page(e)
        self.load_items(i)
        for q in reversed(page_pictures(self.doc[i]) if scans else self.pics[i]):
            if point_in(self.item_quad(i, q), cx, cy): return i, q      # (inside its own outline, turned too)
        return None, None

    TRASH = 20                                            # size of the trash-bin button on a blue frame (pixels)

    def on_trash(self, e):
        """True if the mouse is on the trash-bin button of the frame that is showing."""
        h = getattr(self, "hl_item", None)
        if not h or not self.cv.find_withtag("trash"): return False      # (the frame was cleared: zoom, new page)
        x0, y0, x1, y1 = h[2]; cx, cy = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        return x0 - 2 <= cx <= x1 + 2 and y0 - 2 <= cy <= y1 + 2

    def draw_trash(self, box, hot=False):
        """A small trash bin on the frame's top-right corner (red while the mouse is on it)."""
        t = self.TRASH; x1, y0 = box[2], box[1]
        r = (x1 - t / 2, y0 - t / 2, x1 + t / 2, y0 + t / 2)
        bg, fg = (ERROR, "white") if hot else ("white", DIALOG_COLOR)
        self.cv.create_rectangle(*r, fill=bg, outline=DIALOG_COLOR if not hot else bg, width=1, tags=("hl", "trash"))
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2; u = t / 20
        self.cv.create_line(cx - 6 * u, cy - 4 * u, cx + 6 * u, cy - 4 * u, fill=fg, width=max(1, round(1.5 * u)), tags=("hl", "trash"))
        self.cv.create_rectangle(cx - 2 * u, cy - 6.5 * u, cx + 2 * u, cy - 4 * u, outline=fg, width=1, tags=("hl", "trash"))
        self.cv.create_polygon(cx - 4.5 * u, cy - 2.5 * u, cx + 4.5 * u, cy - 2.5 * u, cx + 3.5 * u, cy + 6.5 * u,
                               cx - 3.5 * u, cy + 6.5 * u, fill="", outline=fg, width=max(1, round(1.3 * u)), tags=("hl", "trash"))
        for k in (-1.5, 0, 1.5):
            self.cv.create_line(cx + k * u, cy - 0.5 * u, cx + k * u, cy + 4.5 * u, fill=fg, tags=("hl", "trash"))
        return r

    def table_at(self, e):
        """(page, table) whose area is under the mouse, or (None, None). Found once per page, when first needed."""
        if not self.tops: return None, None
        cx, cy, i = self.mouse_page(e)
        if not hasattr(self, "tables"): self.tables = {}
        if i not in self.tables: self.tables[i] = page_tables(self.doc[i])
        for t in self.tables[i]:
            x0, y0, x1, y1 = self.span_box(i, t)
            if x0 - 3 <= cx <= x1 + 3 and y0 - 3 <= cy <= y1 + 3: return i, t
        return None, None

    def hover(self, e):
        if getattr(self, "picking", None): return self.picking["move"](e)
        if getattr(self, "pasting", None) and self.tops: return self.paste_move(e)
        if self.adding and self.tops:                      # Add Text: show where the text will start
            i, x, y, gx, gy = self.add_point(e)
            self.draw_guides(i, gx, gy, cross=(x, y))
            return self.cv.config(cursor="crosshair")
        if self.erasing: return self.cv.config(cursor="crosshair")
        if getattr(self, "moving", None): return
        if self.locked: return self.locked_hover(e)
        if self.on_trash(e):                               # on the bin: keep the frame, light up the bin
            i, s, r = self.hl_item
            self.cv.delete("trash"); self.draw_trash(self.trash_box(i, s), hot=True)
            return self.cv.config(cursor="hand2")
        fi, f = self.field_at(e) if self.doc else (None, None)
        if f:                                              # a form field: typed in, or ticked / chosen
            self.cv.delete("hl"); self.hl_item = None
            return self.cv.config(cursor="xterm" if f[2] == pymupdf.PDF_WIDGET_TYPE_TEXT else "hand2")
        bi, bs = self.border_at(e)
        i, s = (bi, bs) if bs else self.span_at(e)
        if not s:                                          # on a table, but not on one of its texts: the table
            ti, t = self.table_at(e)
            if t: i, s = ti, t
        if not s:                                          # anywhere over a picture: its frame
            pi, q = self.picture_at(e)
            if q: i, s = pi, q
        if not s and getattr(self, "hl_item", None):       # just outside the frame, near its bin: keep the frame
            hi, hs, hr = self.hl_item; cx, cy = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
            if hr[0] - 8 <= cx <= hr[2] + 8 and hr[1] - 8 <= cy <= hr[3] + 8: i, s = hi, hs
        self.cv.delete("hl"); self.hl_item = None
        if s:
            q = self.item_quad(i, s)
            self.cv.create_polygon(*[c for pt in q for c in pt], outline=FRAME_BLUE, fill="", width=2 if bs else 1, tags="hl")
            self.hl_item = (i, s, self.draw_trash(self.trash_box(i, s)))
        table = bool(s) and "table" in s
        picture = bool(s) and "xref" in s
        self.cv.config(cursor="fleur" if bs else "" if table or picture else "xterm" if s else "")

    GRIP = 4                                              # half the size of a picture's corner handles (pixels)
    GRIPS = (0, 1, 2, 3)                                  # Transform: resize handles on the corners (corners())
    KNOB, STEM = 11, 26                                   # the rotate handle: radius, and its stem above the top edge

    def item_quad(self, i, s):
        """The outline of a text or picture on the view: a picture's own corners (top-left, top-right,
        bottom-right, bottom-left), so a turned picture has a turned frame; a text's box."""
        if "transform" not in s: return corners(self.span_box(i, s))
        return [(self.lefts[i] + x * self.zoom, self.tops[i] + y * self.zoom) for x, y in picture_corners(self.doc[i], s)]

    def trash_box(self, i, s):
        """Where the bin goes: on the top-right corner of the frame."""
        x, y = self.item_quad(i, s)[1]
        return (x, y, x, y)

    def knob_spot(self, q):
        """The rotate handle of a picture outline q: where its stem starts and its centre (above the top edge)."""
        (x0, y0), (x1, y1) = q[0], q[1]
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        cx, cy = centre_of(q); d = math.hypot(mx - cx, my - cy) or 1
        n = ((mx - cx) / d, (my - cy) / d)                 # outwards, square to the top edge
        k = self.STEM + self.KNOB
        return (mx, my), (mx + n[0] * k, my + n[1] * k)

    def draw_knob(self, q, tags):
        """The rotate handle of picture outline q (tags: what the canvas items are tagged with)."""
        (sx, sy), (kx, ky) = self.knob_spot(q)
        r, n = self.KNOB, ((kx - sx) / (self.STEM + self.KNOB), (ky - sy) / (self.STEM + self.KNOB))
        self.cv.create_line(sx, sy, kx - n[0] * r, ky - n[1] * r, fill=FRAME_BLUE, width=1.5, tags=tags)
        self.cv.create_oval(kx - r, ky - r, kx + r, ky + r, fill="white", outline=FRAME_BLUE, width=2, tags=(*tags, "knob"))
        if not getattr(self, "knob_icon", None):
            self.knob_icon = tk.PhotoImage(data=tool_icon("rotate_free", 2 * r - 6, FRAME_BLUE, 2.0))
        self.cv.create_image(kx, ky, image=self.knob_icon, tags=(*tags, "knob"))

    def knob_at(self, e):
        """Is the mouse on the rotate handle of the picture being transformed?"""
        L = self.locked
        if not L or L["crop"]: return False
        (_, _), (kx, ky) = self.knob_spot(self.item_quad(L["page"], L["pic"]))
        return math.hypot(self.cv.canvasx(e.x) - kx, self.cv.canvasy(e.y) - ky) <= self.KNOB + 3

    def grip_at(self, e):
        """The handle the mouse is on (Transform: a corner, from GRIPS; Crop: 0-7, see crop_handles), or None."""
        L = self.locked
        if not L: return None
        cx, cy = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        spots = self.crop_handles() if L["crop"] else {k: self.item_quad(L["page"], L["pic"])[k] for k in self.GRIPS}
        for k, (x, y) in spots.items():
            if abs(cx - x) <= self.GRIP + 3 and abs(cy - y) <= self.GRIP + 3: return k
        return None

    # --- Transform and Crop (right-click a picture): that picture is locked for editing ---

    def lock_picture(self, i, pic, crop=False):
        """Transform: the picture keeps its frame with handles (corners: resize, circle: rotate, inside: move)
        whatever the mouse passes over, until Done, Esc or a click outside. Crop: handles on its edges and corners
        cut it down; Enter or Crop applies."""
        if not self.tool_ready(): return
        self.cv.delete("hl"); self.hl_item = None
        self.locked = dict(page=i, pic=pic, crop=[0.0, 0.0, 1.0, 1.0] if crop else None)
        if crop:
            self.show_hint("Crop", "Drag the edges or corners to the part that should stay",
                           ok=("Crop \u00b7 Enter", self.apply_crop))
        else:
            self.show_hint("Transform", "Drag a corner to resize, the circle to rotate, the picture to move",
                           cancel="Done \u00b7 Esc")
        self.draw_locked()

    def unlock(self, note=""):
        self.locked = None; self.cv.delete("hl"); self.hide_hint(); self.cv.config(cursor="")
        if note: self.say(note)
        return True

    def draw_locked(self):
        """The locked picture's frame and handles (and, cropping, the cut-away parts dimmed)."""
        L = self.locked; self.cv.delete("hl")
        q = self.item_quad(L["page"], L["pic"]); g = self.GRIP
        self.cv.create_polygon(*[v for pt in q for v in pt], outline=FRAME_BLUE, fill="", width=2, tags="hl")
        if L["crop"]:
            u0, v0, u1, v1 = L["crop"]
            for a, b, c, d in ((0, 0, 1, v0), (0, v1, 1, 1), (0, v0, u0, v1), (u1, v0, 1, v1)):
                if c > a and d > b:
                    pts = [self.crop_point(u, v) for u, v in ((a, b), (c, b), (c, d), (a, d))]
                    self.cv.create_polygon(*[v for pt in pts for v in pt], fill=TEXT, stipple="gray50", outline="", tags="hl")
            pts = [self.crop_point(u, v) for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))]
            self.cv.create_polygon(*[v for pt in pts for v in pt], outline=FRAME_BLUE, fill="", width=2, dash=(6, 3), tags="hl")
            spots = self.crop_handles().values()
        else:
            spots = [q[k] for k in self.GRIPS]
            self.draw_knob(q, ("hl",))
        for x, y in spots:
            self.cv.create_rectangle(x - g, y - g, x + g, y + g, fill="white", outline=FRAME_BLUE, tags=("hl", "grip"))

    def crop_point(self, u, v):
        """Point (u, v) of the locked picture (fractions of its own width and height) on the view."""
        q = self.item_quad(self.locked["page"], self.locked["pic"])
        return (q[0][0] + u * (q[1][0] - q[0][0]) + v * (q[3][0] - q[0][0]),
                q[0][1] + u * (q[1][1] - q[0][1]) + v * (q[3][1] - q[0][1]))

    def crop_handles(self):
        """Crop handles: 0-3 the corners (top-left, top-right, bottom-right, bottom-left), 4-7 the middles of the
        top, right, bottom and left edges."""
        u0, v0, u1, v1 = self.locked["crop"]; um, vm = (u0 + u1) / 2, (v0 + v1) / 2
        return {k: self.crop_point(u, v) for k, (u, v) in enumerate(((u0, v0), (u1, v0), (u1, v1), (u0, v1),
                                                                     (um, v0), (u1, vm), (um, v1), (u0, vm)))}

    def crop_drag(self, e):
        """Move the crop handle being dragged to the mouse (along the picture's own sides)."""
        L = self.locked; q = self.item_quad(L["page"], L["pic"])
        ax, ay, bx, by = q[1][0] - q[0][0], q[1][1] - q[0][1], q[3][0] - q[0][0], q[3][1] - q[0][1]
        px, py = self.cv.canvasx(e.x) - q[0][0], self.cv.canvasy(e.y) - q[0][1]
        det = ax * by - ay * bx
        if not det: return
        u, v = (px * by - py * bx) / det, (ax * py - ay * px) / det                 # the mouse, in the picture's sides
        k, c = L["dragging"], L["crop"]
        least = 8 / min(math.hypot(ax, ay), math.hypot(bx, by))                    # at least 8 pixels stay
        if k in (0, 3, 7): c[0] = min(max(0.0, u), c[2] - least)
        if k in (1, 2, 5): c[2] = max(min(1.0, u), c[0] + least)
        if k in (0, 1, 4): c[1] = min(max(0.0, v), c[3] - least)
        if k in (2, 3, 6): c[3] = max(min(1.0, v), c[1] + least)
        self.draw_locked()

    def apply_crop(self):
        if self.edit: return self.edit.ok()               # (Enter: Apply of the tool open in the panel)
        L = self.locked
        if not L or not L["crop"]: return
        box = tuple(L["crop"])
        if box == (0.0, 0.0, 1.0, 1.0): return self.unlock("Not cropped")
        i, pic = L["page"], L["pic"]
        self.unlock()
        self.change_one_picture(i, "Crop", "Picture cropped: the parts cut away are removed from the file.",
                                lambda: crop_picture(self.doc, i, pic, box))

    def locked_hover(self, e):
        self.draw_locked()
        g = self.grip_at(e); L = self.locked
        if g is not None and g < 4: return self.grip_cursor(g)
        if g is not None: return self.cv.config(cursor="sb_v_double_arrow" if g in (4, 6) else "sb_h_double_arrow")
        if self.knob_at(e): return self.cv.config(cursor="exchange")
        inside = point_in(self.item_quad(L["page"], L["pic"]), self.cv.canvasx(e.x), self.cv.canvasy(e.y))
        self.cv.config(cursor="fleur" if inside and not L["crop"] else "")

    def locked_press(self, e):
        """Mouse down while a picture is locked: a handle, the circle or the picture itself (Transform);
        a click outside it finishes Transform."""
        L = self.locked; i, pic = L["page"], L["pic"]; g = self.grip_at(e)
        if L["crop"]:
            if g is not None: L["dragging"] = g
            return
        if g is not None: return self.move_start(i, pic, e, grip=g)
        if self.knob_at(e): return self.move_start(i, pic, e, turn=True)
        if point_in(self.item_quad(i, pic), self.cv.canvasx(e.x), self.cv.canvasy(e.y)): return self.move_start(i, pic, e)
        self.unlock("Transform done")

    def relock(self, i):
        """After a move, resize or rotate of the locked picture: find it again (it has a new place) and redraw."""
        L = self.locked; self.load_items(i)
        L["pic"] = next((q for q in self.pics[i] if q["xref"] == L["pic"]["xref"] and q["nth"] == L["pic"]["nth"]), None)
        if L["pic"]: self.draw_locked()
        else: self.unlock()

    def grip_cursor(self, k):
        try: self.cv.config(cursor="size_nw_se" if k in (0, 2) else "size_ne_sw")      # (Windows)
        except tk.TclError: self.cv.config(cursor="sizing")

    def press(self, e):
        """Mouse down: on a text box's or picture's frame, start moving it; on text, edit it; a picture being
        transformed or cropped: its handles; anywhere else, start moving the view (drag to pan)."""
        if self.filling: self.filling(True)                # (a form field being typed in: kept first)
        if getattr(self, "picking", None):                  # the eyedropper (first: a text window is waiting)
            return self.picking["click"](e) if 0 <= e.x < self.cv.winfo_width() and 0 <= e.y < self.cv.winfo_height() \
                else self.picking["cancel"]()
        if getattr(self, "pasting", None): return self.paste_place(e)
        if self.edit and self.edit.click and self.edit.click(self.cv.canvasx(e.x), self.cv.canvasy(e.y)): return
        if self.erasing: return self.erase_press(e)
        if self.adding: return self.add_text_at(e)
        if self.locked: return self.locked_press(e)
        if self.doc and self.on_trash(e): return self.delete_item(*self.hl_item[:2])
        if self.doc and (f := self.field_at(e))[1]: return self.fill_field(*f)
        if self.doc:
            bi, bs = self.border_at(e)
            if bs: return self.move_start(bi, bs, e)
        if self.doc and self.span_at(e)[1]: return self.click(e)
        self.panning = True; self.cv.scan_mark(e.x, e.y); self.cv.config(cursor="fleur")

    def drag(self, e):
        if self.erase_start: return self.erase_drag(e)
        if getattr(self, "moving", None): return self.move_drag(e)
        if self.locked and self.locked.get("dragging") is not None: return self.crop_drag(e)
        if self.panning: self.cv.scan_dragto(e.x, e.y, gain=1)     # the page follows the mouse

    def release(self, e):
        if self.erase_start: return self.erase_release(e)
        if getattr(self, "moving", None): return self.move_release(e)
        if self.locked: self.locked["dragging"] = None
        if self.panning:
            self.panning = False; self.cv.config(cursor=""); self.hover(e)

    def delete_item(self, i, s):
        """The trash bin on a blue frame: delete that text run, picture or table (Undo brings it back)."""
        if "table" in s:
            self.cv.delete("hl"); self.hl_item = None
            self.checkpoint()
            self.config(cursor="watch"); self.update_idletasks()
            try:
                delete_table(self.doc, i, s)
            except Exception as ex:
                if self.undo: self.undo.pop()
                self.config(cursor="")
                return self.error("Delete", f"Could not delete the table:\n{ex}")
            self.config(cursor=""); self.page_changed(i)
            return self.say("Deleted the table frame: its lines and shading are gone, the text stays.   (Undo to bring it back)")
        picture = "xref" in s
        self.cv.delete("hl"); self.hl_item = None
        self.checkpoint()
        self.config(cursor="watch"); self.update_idletasks()
        try:
            if picture:
                if not delete_picture(self.doc, i, s):
                    raise ValueError("this picture is part of a drawing and can't be deleted on its own")
            else:
                edit_span(self.doc, i, s, "")
        except Exception as ex:
            if self.undo: self.undo.pop()
            self.config(cursor="")
            return self.error("Delete", f"Could not delete the {'picture' if picture else 'text'}:\n{ex}")
        self.config(cursor="")
        self.page_changed(i)
        if picture: return self.say("Deleted the picture.   (Undo to bring it back)")
        t = s["text"].strip(); t = t if len(t) <= 30 else t[:28] + "\u2026"
        self.say(f"Deleted \u201c{t}\u201d.   (Undo to bring it back)")

    # --- Move text: press on the blue box's border, drag, release ---

    def move_start(self, i, s, e, grip=None, turn=False):
        """Start moving a text or picture (drag its frame), resizing a picture (grip: the corner dragged) or
        rotating it (turn: its rotate handle)."""
        box, q = self.span_box(i, s), self.item_quad(i, s)
        start = (self.cv.canvasx(e.x), self.cv.canvasy(e.y)); c = centre_of(q)
        self.moving = dict(page=i, span=s, start=start, box=box, quad=q, d=(0, 0), grip=grip, turn=turn, scale=1.0,
                           anchor=None if grip is None else q[(grip + 2) % 4], centre=c, angle=0,
                           a0=math.degrees(math.atan2(start[1] - c[1], start[0] - c[0])),
                           base=math.degrees(math.atan2(q[1][1] - q[0][1], q[1][0] - q[0][0])))
        self.cv.delete("hl")
        got = self.imgs.get(i)                             # a copy of the text or picture follows the mouse
        if got and got[1] == self.zoom and grip is None:
            from PIL import Image
            pix = got[2]
            src = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            L, T = self.lefts[i] + got[3][0], self.tops[i] + got[3][1]
            cb = (round(box[0] - L), round(box[1] - T), round(box[2] - L), round(box[3] - T))
            part = src.crop(cb)
            if part.width > 0 and part.height > 0:
                self.moving["part"] = part.convert("RGBA")
                if turn:                                   # the picture itself dimmed while its copy turns
                    self.cv.create_polygon(*[v for pt in q for v in pt], fill="white", outline="", stipple="gray50",
                                           tags="moveghost")
                else:
                    self.moving["photo"] = tk.PhotoImage(data=b"P6 %d %d 255\n" % part.size + part.tobytes())
                    self.cv.create_image(box[0], box[1], image=self.moving["photo"], anchor="nw", tags="moveghost")
        self.cv.create_polygon(*[v for pt in q for v in pt], outline=FRAME_BLUE, fill="", width=2, dash=(6, 3),
                               tags=("moveghost", "outline"))
        if turn: self.turn_drag(self.moving, *start); self.cv.config(cursor="exchange")
        elif grip is None: self.cv.config(cursor="fleur")
        else: self.grip_cursor(grip)
        self.say("Rotate picture: drag the round handle and let go \u2014 hold Shift for steps of 15\u00b0   (Esc to cancel)"
                 if turn else "Resize picture: drag the corner and let go   (Esc to cancel)" if grip is not None else
                 f"Move {'picture' if 'xref' in s else 'text'}: drag to the new place and let go   (Esc to cancel)")
        self._note_until = time.time() + 3600

    def move_drag(self, e):
        m = self.moving; i = m["page"]
        p = self.doc[i].rect
        cx, cy = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        if m["turn"]: return self.turn_drag(m, cx, cy, steps=bool(getattr(e, "state", 0) & 1))
        if m["grip"] is not None: return self.resize_drag(m, i, p, cx, cy)
        dx, dy = cx - m["start"][0], cy - m["start"][1]
        x0, y0, x1, y1 = m["box"]                          # keep the text on its page
        dx = min(max(dx, self.lefts[i] - x0), self.lefts[i] + p.width * self.zoom - x1)
        dy = min(max(dy, self.tops[i] - y0), self.tops[i] + p.height * self.zoom - y1)
        xs, ys, bases = self.snap_lines(i, skip=m["span"])  # line up with nearby items when close:
        base = None if "xref" in m["span"] else self.span_base(i, m["span"])
        if base:                                           # text: its start, end and baseline
            sx, gx = self.snap([base[0] + dx, x1 + dx], xs)
            sy, gy = self.snap([base[1] + dy], bases)          # on the same line as another text first,
            if not gy: sy, gy = self.snap([y0 + dy, y1 + dy], ys)   # else level with a picture's edge
        else:                                              # picture: its edges
            sx, gx = self.snap([x0 + dx, x1 + dx], xs); sy, gy = self.snap([y0 + dy, y1 + dy], ys + bases)
        dx += sx; dy += sy
        nb = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
        self.draw_guides(i, (gx[0], gx) if gx else None, (gy[0], gy) if gy else None, box=nb)
        self.cv.move("moveghost", dx - m["d"][0], dy - m["d"][1])
        m["d"] = (dx, dy)

    def resize_drag(self, m, i, p, cx, cy):
        """Resizing: the opposite corner stays, proportions are kept, the picture stays on its page."""
        (ax, ay), q = m["anchor"], m["quad"]
        gx, gy = q[m["grip"]]
        dx, dy = gx - ax, gy - ay; d2 = dx * dx + dy * dy or 1
        sc = ((cx - ax) * dx + (cy - ay) * dy) / d2       # how far along its diagonal the corner is dragged
        L, T = self.lefts[i], self.tops[i]; R, B = L + p.width * self.zoom, T + p.height * self.zoom
        for x, y in q:                                     # no corner off the page
            if x > ax: sc = min(sc, (R - ax) / (x - ax))
            if x < ax: sc = min(sc, (L - ax) / (x - ax))
            if y > ay: sc = min(sc, (B - ay) / (y - ay))
            if y < ay: sc = min(sc, (T - ay) / (y - ay))
        sc = max(sc, 8 / min(math.dist(q[0], q[1]), math.dist(q[1], q[2])))
        m["scale"] = sc
        self.cv.coords("outline", *[v for x, y in q for v in (ax + (x - ax) * sc, ay + (y - ay) * sc)])

    def turn_drag(self, m, cx, cy, steps=False):
        """Rotating: the picture turns with the mouse round its centre (its copy shown turned, with the angle) in
        whole degrees; it settles on 0, 90, 180 and 270 degrees when close, Shift: steps of 15 degrees."""
        c = m["centre"]
        a = math.degrees(math.atan2(cy - c[1], cx - c[0])) - m["a0"]
        total = m["base"] + a
        near = round(total / (15 if steps else 90)) * (15 if steps else 90)
        total = near if steps or abs(total - near) <= 3 else round(total)   # (whole degrees, as the label shows)
        a = (total - m["base"] + 180) % 360 - 180
        m["angle"] = a
        self.cv.delete("turnghost")
        q = turn_points(m["quad"], c, a)
        if m.get("part"):
            from PIL import Image
            import io
            b = io.BytesIO(); m["part"].rotate(-a, resample=Image.BICUBIC, expand=True).save(b, "PNG")
            m["photo"] = tk.PhotoImage(data=b.getvalue())
            self.cv.create_image(*c, image=m["photo"], tags=("moveghost", "turnghost"))
        self.cv.coords("outline", *[v for pt in q for v in pt]); self.cv.tag_raise("outline")
        self.draw_knob(q, ("moveghost", "turnghost"))
        shown = (total + 180) % 360 - 180
        text = ("\u2212" if shown < -0.5 else "") + f"{abs(round(shown))}\u00b0"
        (_, _), (kx, ky) = self.knob_spot(q); F = self.ui_bold; w = F.measure(text) + 16; h = F.metrics("linespace") + 8
        x = kx + self.KNOB + 7
        self.cv.create_rectangle(x, ky - h / 2, x + w, ky + h / 2, fill=TEXT, outline="", tags=("moveghost", "turnghost"))
        self.cv.create_text(x + w / 2, ky, text=text, fill="white", font=F, tags=("moveghost", "turnghost"))

    def move_cancel(self, note="Move cancelled"):
        self.moving = None; self.cv.delete("moveghost"); self.cv.delete("guide"); self.cv.config(cursor=""); self._note_until = 0
        self.say(note)
        if self.locked: self.draw_locked()
        return True

    def move_release(self, e):
        m = self.moving
        self.move_drag(e)
        dx, dy = m["d"]; self.cv.delete("guide")
        sizing, turning = m["grip"] is not None, m["turn"]
        if (abs(m["angle"]) < 0.5 if turning else abs(m["scale"] - 1) < 0.01 if sizing else abs(dx) < 2 and abs(dy) < 2):
            return self.move_cancel("Not rotated" if turning else "Not resized" if sizing else "Not moved")
        i, s = m["page"], m["span"]
        self.checkpoint()
        self.config(cursor="watch"); self.update_idletasks()
        picture = "xref" in s
        page_pt = lambda pt: ((pt[0] - self.lefts[i]) / self.zoom, (pt[1] - self.tops[i]) / self.zoom)
        try:
            if turning:
                if not rotate_picture(self.doc, i, s, m["angle"], page_pt(m["centre"])):
                    raise ValueError("this picture is part of a drawing and can't be rotated on its own")
            elif sizing:
                at = page_pt(m["anchor"])
                if not resize_picture(self.doc, i, s, m["scale"], at):
                    raise ValueError("this picture is part of a drawing and can't be resized on its own")
            elif picture:
                if not move_picture(self.doc, i, s, dx / self.zoom, dy / self.zoom):
                    raise ValueError("this picture is part of a drawing and can't be moved on its own")
            else:
                move_span(self.doc, i, s, dx / self.zoom, dy / self.zoom)
        except Exception as ex:
            if self.undo: self.undo.pop()
            self.config(cursor=""); self.move_cancel("Could not move it")
            return self.error("Move", f"Could not move the {'picture' if picture else 'text'}:\n{ex}")
        self.config(cursor="")
        self.moving = None; self.cv.delete("moveghost"); self.cv.delete("guide"); self._note_until = 0
        self.page_changed(i)
        if self.locked: self.relock(i)
        if turning:
            a = m["angle"]
            return self.say(f"Rotated the picture by {'\u2212' if a < 0 else ''}{abs(round(a))}\u00b0.   (Undo to turn it back)")
        if sizing: return self.say(f"Resized the picture to {round(m['scale'] * 100)} %.   (Undo to change it back)")
        if picture:
            return self.say("Moved the picture.   (Undo to move it back)")
        t = s["text"].strip(); t = t if len(t) <= 30 else t[:28] + "…"
        self.say(f"Moved “{t}”.   (Undo to move it back)")

    # --- Erase: click the button, drag one rectangle, release: everything inside is deleted ---

    @property
    def erase_btn(self):
        """The button of the erase mode that is on (or last used)."""
        return self.erase_btns[self.erase_kind]

    def erase(self, kind="Erase"):
        if not self.doc: return
        if self.erasing:
            same = kind == self.erase_kind
            self.erase_off(f"{self.erase_kind} cancelled")
            if same: return
        if self.adding: self.add_text_off()
        self.erase_kind = kind
        self.erasing = True; self.cv.delete("hl"); self.cv.config(cursor="crosshair")
        self.set_active(self.erase_btn, True)               # the chosen erase button is on
        if getattr(self, "pasting", None): self.paste_off()
        self.show_hint(kind, "Drag a rectangle over what to delete" if kind == "Erase" else
                       "Drag a box around what to copy" if kind == "Copy Area" else
                       "Drag a rectangle over text or marks to remove \u2014 the background stays")

    def erase_content(self):
        self.erase("Smart Erase")

    # --- Copy Area: drag a box around anything, then click where the copy goes (Ctrl+V: again) ---

    def copy_area_mode(self):
        self.erase("Copy Area")

    def copy_area_done(self, i, rect):
        """The box is drawn: copy what is inside it, then let the copy follow the mouse."""
        self.erase_off()
        try:
            c = copy_area(self.doc, i, rect)
        except Exception as ex:
            return self.error("Copy Area", f"Could not copy this area:\n{ex}")
        copy_to_clipboard(c); self.set_copied(c)           # (also for PdfEdit's other windows)
        self.paste_start(hint="Copied. ")

    def set_copied(self, c):
        """Something copied in PdfEdit (Ctrl+V puts it again, until something is copied in another program)."""
        self.copied, self.copied_seq = c, clipboard_seq()

    def add_image(self):
        """Add Image: choose a picture file; it then follows the mouse (scroll to size it) and a click places it."""
        if not self.tool_ready(): return
        path = filedialog.askopenfilename(parent=self, title="Add Image",
                                          filetypes=[("Pictures", " ".join(PICTURE_FILES)), ("All files", "*.*")])
        if not path: return
        try:
            with open(path, "rb") as f: pic = read_picture(f.read())
        except Exception as ex:
            return self.error("Add Image", f"Could not open this picture:\n{ex}")
        self.place_picture(pic, file=True)

    STAMP_MM = (40, 50)        # a stamp's or signature's usual size (round: across; else wide) when its file can't say
    REMEMBERED = 100           # stamp sizes remembered (the latest)

    def place_picture(self, pic, file=False):
        """A picture to place, at its real size on the real paper the page stands for (real_paper): as it was
        last placed (its ink's size in mm, remembered by picture_key), from a scanner's dpi, or for a stamp or
        signature file (file: chosen with Add Image, not a screenshot pasted) that can't say a usual size
        (STAMP_MM); anything else from its dpi, at most half the page. A PdfEdit copy keeps its own size.
        Scrolling changes it."""
        page = self.doc[self.current()]; im, r = pic["im"], page.rect
        if "size" in pic:                                  # (a PdfEdit copy: its own size)
            self.copied = dict(pic, tool="Add Image", w=pic["size"][0], h=pic["size"][1])
        else:
            paper, k = real_paper(r.width, r.height, image_dpi(page)[1]); mm = 72 / 25.4 * k   # (page points per real mm)
            box, key = ink_box(im), picture_key(im); bw, bh = box[2] - box[0], box[3] - box[1]
            known = load_settings().get("stamp_sizes", {}).get(key)
            about = False
            if known: f, how = known[0] * mm / bw, "remembered"
            elif pic["scanned"]: f, how = 72 * k / pic["dpi"], f"from its {round(pic['dpi'])} dpi scan"
            elif file and _ink_on_paper(on_white(im), STAMP_PAPER):     # (a stamp: round, its width across; a signature: wide)
                f, how, about = self.STAMP_MM[not 0.8 <= bw / bh <= 1.25] * mm / bw, "its file doesn't say its size", True
            else:
                f, how = 72 / pic["dpi"], ""
                f *= min(1, r.width * 0.5 / (im.width * f), r.height * 0.5 / (im.height * f))
            self.copied = dict(pic, tool="Add Image", w=im.width * f, h=im.height * f, key=key, ink=(bw, bh), mm=mm,
                               about=about, how=how, paper=paper + (" (an enlarged page)" if k > 1.01 else
                                                                    " (a reduced page)" if k < 0.99 else ""))
        self.copied_seq = clipboard_seq()
        self.paste_start()

    def ink_size(self, c):
        """The ink of the picture being placed, in real mm: (width, height)."""
        f = c["w"] / c["im"].width / c["mm"]
        return c["ink"][0] * f, c["ink"][1] * f

    def paste_key(self):
        """Ctrl+V: a picture copied in another program since PdfEdit's last copy, else PdfEdit's copy again."""
        if not self.tool_ready(): return
        mine = getattr(self, "copied", None)
        if not mine or clipboard_seq() != getattr(self, "copied_seq", None):
            pic = clipboard_picture()
            if pic: return self.place_picture(pic)
        self.paste_start()

    def paste_start(self, hint=""):
        """The copy (or picture to add) follows the mouse; a click puts it there; scrolling sizes a picture."""
        from PIL import Image
        import io
        c = getattr(self, "copied", None)
        if not c or not self.doc: return
        if self.erasing: self.erase_off()
        if self.adding: self.add_text_off()
        self.cv.delete("hl"); self.hl_item = None; self.cv.delete("paste")
        w, h = max(1, round(c["w"] * self.zoom)), max(1, round(c["h"] * self.zoom))
        if "preview" not in c:                             # (a small copy: quick to redraw while sizing)
            im = c["im"] if "im" in c else Image.frombytes("RGB", (c["pix"].width, c["pix"].height), c["pix"].samples)
            im = im.copy(); im.thumbnail((1600, 1600)); c["preview"] = im
        im = c["preview"].resize((w, h), Image.LANCZOS)
        if im.mode == "RGBA": b = io.BytesIO(); im.save(b, "PNG"); photo = tk.PhotoImage(data=b.getvalue())
        else: photo = tk.PhotoImage(data=b"P6 %d %d 255\n" % (w, h) + im.convert("RGB").tobytes())
        self.pasting = dict(img=photo, w=w, h=h, zoom=self.zoom)
        px, py = self.winfo_pointerx() - self.cv.winfo_rootx(), self.winfo_pointery() - self.cv.winfo_rooty()
        cx, cy = self.cv.canvasx(px), self.cv.canvasy(py)
        self.cv.create_image(cx - w / 2, cy - h / 2, image=self.pasting["img"], anchor="nw", tags=("paste", "pasteimg"))
        self.cv.create_rectangle(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2, outline=FRAME_BLUE, width=2, dash=(6, 3), tags="paste")
        self.cv.config(cursor="fleur")
        tool = c.get("tool", "Copy Area")
        if "ink" in c:                                     # (an added picture: its real size, as it changes)
            iw, ih = self.ink_size(c)
            hint += (f"{'About ' if c['about'] else ''}{iw:.0f} \u00d7 {ih:.0f} mm"
                     + (f" on {c['paper']}" if c["paper"] else "") + (f"  ({c['how']})" if c["how"] else "") + "   \u00b7   ")
        self.show_hint(tool, hint + f"Click where the {'picture' if 'im' in c else 'copy'} should go"
                       + ("" if c.get("text") else " \u2014 scroll to make it bigger or smaller"))

    def paste_size(self, e):
        """Mouse wheel while placing a picture: 10 % bigger or smaller (proportions kept, at most the page)."""
        c = self.copied
        if c.get("text"): return
        r = self.doc[self.mouse_page(e)[2]].rect
        f = 1.1 if e.delta > 0 else 1 / 1.1
        f = min(f, r.width / c["w"], r.height / c["h"]); f = max(f, 12 / min(c["w"], c["h"]))
        c["w"] *= f; c["h"] *= f
        self.paste_start(); self.paste_move(e)

    def wheel(self, e):
        if getattr(self, "pasting", None): return self.paste_size(e)
        self.cv.yview_scroll(-3 * SCROLL_STEP * e.delta * WHEEL // 120, "units")

    def paste_spot(self, e):
        """(page, top-left x, y on screen) for the copy under the mouse: centred on it, kept on the page and
        lined up with nearby items' edges and text baselines when close; and the lines it lines up with."""
        P = self.pasting
        if P["zoom"] != self.zoom: self.paste_start(); P = self.pasting       # zoom changed: new size
        cx, cy, i = self.mouse_page(e)
        r = self.doc[i].rect; L, T = self.lefts[i], self.tops[i]
        x = min(max(cx - P["w"] / 2, L), L + r.width * self.zoom - P["w"])
        y = min(max(cy - P["h"] / 2, T), T + r.height * self.zoom - P["h"])
        xs, ys, bases = self.snap_lines(i)
        sx, gx = self.snap([x, x + P["w"]], xs); sy, gy = self.snap([y, y + P["h"]], ys + bases)
        return i, x + sx, y + sy, (gx[0], gx) if gx else None, (gy[0], gy) if gy else None

    def paste_move(self, e):
        if not self.cv.find_withtag("pasteimg"): self.paste_start()   # (the view was redrawn: another PDF...)
        i, x, y, gx, gy = self.paste_spot(e); P = self.pasting
        self.cv.coords("pasteimg", x, y)
        for it in self.cv.find_withtag("paste"):
            if self.cv.type(it) == "rectangle": self.cv.coords(it, x, y, x + P["w"], y + P["h"])
        self.draw_guides(i, gx, gy, box=(x, y, x + P["w"], y + P["h"]))
        self.cv.tag_raise("paste"); self.cv.tag_raise("guide")

    def paste_place(self, e):
        i, x, y, _, _ = self.paste_spot(e)
        at = ((x - self.lefts[i]) / self.zoom, (y - self.tops[i]) / self.zoom)
        self.paste_off()
        self.checkpoint()
        c = self.copied; tool = c.get("tool", "Copy Area")
        if "ink" in c:                                     # (the size it was placed at: next time the same)
            sizes = load_settings().get("stamp_sizes", {}); sizes.pop(c["key"], None)
            sizes[c["key"]] = [round(v, 1) for v in self.ink_size(c)]
            save_setting("stamp_sizes", dict(list(sizes.items())[-self.REMEMBERED:]))
        try:
            if c.get("text"): paste_text_run(self.doc, i, c["text"], at)   # real text
            else: paste_area(self.doc, i, dict(c, data=picture_stream(c, c["w"])) if "im" in c else c, at)
        except Exception as ex:
            if self.undo: self.undo.pop()
            return self.error(tool, f"Could not put the {'picture' if 'im' in c else 'copy'} here:\n{ex}")
        self.page_changed(i)
        self.say(("Text pasted. Click it to edit, drag its frame border to move it" if c.get("text") else
                  ("Picture added" if "im" in c else "Copy placed") + ". Drag its frame to move it, a corner to resize it")
                 + keys("; Ctrl+V puts it again.   (Undo to remove it)"))
        self._note_until = time.time() + 10

    def item_at(self, e):
        """(page, item) under the mouse, as the blue frame shows it: a text run, a table or a picture."""
        if not self.doc or not self.tops: return None, None
        i, s = self.border_at(e)
        if not s: i, s = self.span_at(e)
        if not s: i, s = self.table_at(e)
        if not s: i, s = self.picture_at(e)
        return (i, s) if s else (None, None)

    def context_menu(self, e):
        """Right-click: Copy what is in the blue frame under the mouse; Paste once something is copied."""
        if not self.doc or self.erasing or self.adding or getattr(self, "moving", None): return
        if getattr(self, "pasting", None): return self.paste_off("Paste cancelled")
        i, s = self.item_at(e)
        if not s: i, s = self.picture_at(e, scans=True)    # a scan or full-page picture: its picture tools too
        menu = tk.Menu(self, tearoff=0, font=self.ui_font, activebackground=HOVER_BG, activeforeground=DIALOG_COLOR,
                       bg="white", relief="solid", bd=1)
        if self.field_at(e)[1]:
            menu.add_command(label="Lock answers (make the form part of the page)", command=self.lock_answers)
        if s:
            kind = "table" if "table" in s else "picture" if "xref" in s else "text"
            menu.add_command(label=f"Copy {kind}", command=lambda: self.copy_item(i, s))
            if kind == "picture": menu.add_command(label="Save as PNG\u2026", command=lambda: self.save_png(i, s))
            if kind == "text" and (word := self.word_at(e, i, s)):
                menu.add_command(label=f"Find \u201c{word}\u201d", command=lambda: self.find(query=word))
        if getattr(self, "copied", None) or clipboard_picture():
            menu.add_command(label=keys("Paste      Ctrl+V"), command=self.paste_key)
        if s and "xref" in s:
            menu.add_separator()
            menu.add_command(label="Transform", command=lambda: self.lock_picture(i, s))
            menu.add_command(label="Crop", command=lambda: self.lock_picture(i, s, crop=True))
            menu.add_separator()
            menu.add_command(label="Remove Background", command=lambda: self.remove_background(i, s))
            menu.add_separator()
            for kind in ("Greyscale", "Black & White", "Auto Enhance", "Contrast", "Brightness"):
                menu.add_command(label=kind, command=lambda k=kind: self.picture_tool(k, i, s))
            menu.add_command(label="Hue", command=lambda: self.hue(i, s))
            if covers_page(self.doc[i], s):
                menu.add_command(label="Clean Background", command=lambda: self.clean_background(i))
        if s:
            menu.add_separator(); menu.add_command(label="Delete", command=lambda: self.delete_item(i, s))
        if not menu.index("end") is None:
            try: menu.tk_popup(e.x_root, e.y_root)
            finally: menu.grab_release()

    def save_png(self, i, s):
        """Save as PNG (a picture's right-click menu): the picture as it shows, see-through parts kept, at its own
        resolution (a stamp or signature to use again)."""
        got = picture_pixels(self.doc, s["xref"])
        if not got: return self.error("Save as PNG", "This picture can't be saved: it has no colours of its own.")
        im, alpha, _ = got
        if alpha: im = im.convert("LA" if im.mode == "L" else "RGBA"); im.putalpha(alpha)
        name = os.path.splitext(os.path.basename(self.path))[0] + f" - picture page {i + 1}.png"
        p = filedialog.asksaveasfilename(parent=self, defaultextension=".png", filetypes=[("PNG picture", "*.png")],
                                         initialdir=os.path.dirname(os.path.abspath(self.path)), initialfile=name,
                                         title="Save picture as PNG")
        if not p: return
        try: shown_picture(im, picture_corners(self.doc[i], s)).save(p, "PNG")
        except Exception as ex: return self.error("Save as PNG", f"Could not save the picture:\n{ex}")
        self.say(f"Saved {os.path.basename(p)} ({nice_size(os.path.getsize(p))})")

    def word_at(self, e, i, s):
        """The word of text run s (page i) under the mouse, for Find (its letter by where the mouse is along the run)."""
        x0, _, x1, _ = self.span_box(i, s)
        t = s["text"]; k = min(len(t) - 1, max(0, int((self.cv.canvasx(e.x) - x0) / max(1, x1 - x0) * len(t))))
        a = b = k
        while a > 0 and not t[a - 1].isspace(): a -= 1
        while b < len(t) and not t[b].isspace(): b += 1
        return t[a:b].strip(".,;:()[]\"'")[:40]

    def copy_item(self, i, s):
        """Copy a text run (as real text, and its words to the Windows clipboard), a picture or a table (as a
        picture of its frame). The copy then follows the mouse: a click puts it there (Ctrl+V: again)."""
        x0, y0, x1, y1 = self.span_box(i, s)
        z, L, T = self.zoom, self.lefts[i], self.tops[i]
        rect = pymupdf.Rect((x0 - L) / z, (y0 - T) / z, (x1 - L) / z, (y1 - T) / z)
        try:
            c = copy_area(self.doc, i, rect)
            text = None if ("xref" in s or "table" in s) else copy_text_run(self.doc, i, s)
        except Exception as ex:
            return self.error("Copy", f"Could not copy it:\n{ex}")
        c["text"] = text
        if not text: copy_to_clipboard(c)                  # a picture: also for PdfEdit's other windows
        self.set_copied(c)
        if text:
            try: self.clipboard_clear(); self.clipboard_append(s["text"])   # the words, for other programs too
            except tk.TclError: pass
        what = "Text" if text else "Picture" if "xref" in s else "Table" if "table" in s else "Text (as a picture)"
        self.paste_start(hint=f"{what} copied. ")          # like Copy Area: the copy follows the mouse at once

    def paste_off(self, note=None):
        self.pasting = None; self.cv.delete("paste"); self.cv.delete("guide"); self.cv.config(cursor=""); self.hide_hint()
        self._note_until = 0
        if note: self.say(note)

    # --- the floating tool panel: hidden at the left edge, slides over the page (the page never moves) ---

    # ---------- Fill in forms ----------
    FIELD_TINT = (70, 130, 230, 45)                       # the light blue over a form's fields

    def page_fields(self, i):
        """Page i's form fields that can be filled in (not buttons or signatures): [(box on the page as displayed,
        xref, kind)], found once."""
        if i not in self.fields:
            page, keep = self.doc[i], (pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.PDF_WIDGET_TYPE_CHECKBOX,
                                       pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON, pymupdf.PDF_WIDGET_TYPE_COMBOBOX,
                                       pymupdf.PDF_WIDGET_TYPE_LISTBOX)
            self.fields[i] = [(w.rect * page.rotation_matrix, w.xref, w.field_type)
                              for w in page.widgets() or [] if w.field_type in keep]
        return self.fields[i]

    def field_at(self, e):
        """The form field under the mouse: (page, (box, xref, kind)) or (page, None)."""
        if not self.tops or not self.doc.is_form_pdf: return None, None
        cx, cy, i = self.mouse_page(e)
        x, y = (cx - self.lefts[i]) / self.zoom, (cy - self.tops[i]) / self.zoom
        return i, next((f for f in self.page_fields(i) if f[0].contains(pymupdf.Point(x, y))), None)

    @staticmethod
    def widget(page, xref):
        """Form field xref of page (keep page while using it: a field needs its page)."""
        return next(w for w in page.widgets() if w.xref == xref)

    def fill_field(self, i, f):
        """A click on a form field: a text field gets a box to type in (its own font size; Tab: on to the next field,
        Enter keeps it, Esc cancels); a tick box or round choice is ticked or unticked; a list shows its choices.
        Each answer is one Undo step."""
        box, xref, kind = f
        page = self.doc[i]; w = self.widget(page, xref)
        if w.field_flags & 1: return self.say("This field is read-only")
        def keep(value):                                   # the answer, stored in the form (Undo takes it back)
            self.checkpoint(); page = self.doc[i]; w = self.widget(page, xref)
            if kind == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:     # (the others of its group off)
                for o in page.widgets():
                    if o.field_name == w.field_name and o.xref != xref: o.field_value = "Off"; o.update()
                w = self.widget(page, xref)
            w.field_value = value; w.update(); self.page_changed(i)
        if kind in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON):
            on = w.field_value not in ("Off", "", False, None)
            if kind == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON and on: return
            return keep("Off" if on else w.on_state())
        x, y = self.lefts[i] + box.x0 * self.zoom, self.tops[i] + box.y0 * self.zoom
        if kind in (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX):
            menu = tk.Menu(self, tearoff=0, font=self.ui_font, bg="white", fg=TEXT, activebackground=HOVER_BG,
                           activeforeground=DIALOG_COLOR, relief="solid", bd=1)
            for c in w.choice_values or []:
                value, shown = (c[0], c[1]) if isinstance(c, (list, tuple)) else (c, c)
                menu.add_command(label=("\u2713  " if value == w.field_value else "     ") + str(shown),
                                 command=lambda v=value: keep(v))
            return menu.tk_popup(self.cv.winfo_rootx() + int(x - self.cv.canvasx(0)),
                                 self.cv.winfo_rooty() + int(y + box.height * self.zoom - self.cv.canvasy(0)) + 2)
        size = (w.text_fontsize or min(12, box.height * 0.7)) * self.zoom
        many = bool(w.field_flags & pymupdf.PDF_TX_FIELD_IS_MULTILINE)
        look = dict(relief="flat", bd=0, highlightthickness=2, highlightbackground=DIALOG_COLOR, highlightcolor=DIALOG_COLOR,
                    font=(self.ui_font.actual("family"), -max(8, round(size))), bg="white", fg=TEXT)
        ed = tk.Text(self.cv, wrap="word", padx=3, pady=1, **look) if many else tk.Entry(self.cv, **look)
        old = w.field_value or ""
        ed.insert("1.0" if many else 0, old)
        self.cv.create_window(x, y, anchor="nw", window=ed, width=max(20, round(box.width * self.zoom)),
                              height=max(14, round(box.height * self.zoom)), tags="filling")
        done = [False]
        def close(save, then=None):
            if done[0]: return
            done[0] = True; self.filling = None
            text = ed.get("1.0", "end-1c") if many else ed.get()
            self.cv.delete("filling"); ed.destroy(); self.cv.focus_set()
            if save and text != old: keep(text)
            if then: then()
            return "break"
        def next_field(step):                              # Tab / Shift+Tab: the next field (pages in order)
            here = [(p, k) for p in range(len(self.doc)) for k in range(len(self.page_fields(p)))]
            k = here.index((i, [f[1] for f in self.page_fields(i)].index(xref)))
            p, n = here[(k + step) % len(here)]
            self.fill_field(p, self.page_fields(p)[n])
        ed.bind("<Escape>", lambda ev: close(False)); ed.bind("<FocusOut>", lambda ev: close(True))
        ed.bind("<Tab>", lambda ev: close(True, lambda: next_field(1)))
        ed.bind("<Shift-Tab>", lambda ev: close(True, lambda: next_field(-1)))
        if not many: ed.bind("<Return>", lambda ev: close(True))
        self.filling = close                               # (a click elsewhere, a zoom: kept first)
        ed.focus_set()
        if many: ed.mark_set("insert", "end")
        else: ed.icursor("end")

    def lock_answers(self):
        """Right-click on a field: the form's answers become part of the pages (they can't be changed any more,
        and look the same everywhere). Undo takes it back."""
        self.checkpoint()
        self.doc.bake(annots=False, widgets=True)
        self.reset_keep_view(); self.hide_hint()
        self.say("Answers locked: the form is now part of the pages   (Undo to revert)")

    # ---------- Protect ----------
    def protect(self):
        """Protect (Security), two questions: who can open it (anyone, or only with a password) and what others may
        do (print, copy text, edit, fill in forms); what is unticked needs a password, its box named after it (empty:
        a secret one, which Unlock still lifts). 256-bit AES, written when the PDF is saved (Undo until then); the
        passwords can go into passwords.txt."""
        if not self.tool_ready(): return
        F, allowed = {}, (self.limits[1] if self.limits else -1)
        def field(body, pad, label=None):                  # a password box (its name above it), an eye to show it
            row = tk.Frame(body); row.columnconfigure(0, weight=1)
            if label: label.grid(in_=row, row=0, column=0, columnspan=2, sticky="w", pady=(6, 4)); label.lift(row)
            v = tk.StringVar(body); e = tk.Entry(row, show="\u2022", textvariable=v); e.var = v
            e.grid(row=1, column=0, sticky="ew", ipady=5)
            eye = tk.Label(row, image=self.icon_image("eye", TEXT), cursor="hand2"); eye.grid(row=1, column=1, padx=(8, 0))
            eye.bind("<Button-1>", lambda ev: e.config(show="" if e.cget("show") else "\u2022"))
            v.trace_add("write", lambda *a: fit())
            row.pad = pad
            return row, e
        def fit():                                         # what shows, and whether there is anything to protect
            if not F.get("main"): return
            off = [word for (_, word, _), v in zip(PERMS, F["perms"]) if not v.get()]
            words = (["print", "copy", "edit", "fill in"] if len(off) == 4 else off)
            for row, show, after in ((F["pw_row"], F["who"].get() == "pw", F["who_last"]), (F["lim_row"], bool(off), F["last_tick"])):
                if show: row.pack(fill="x", padx=(52, 24), pady=row.pad, after=after)
                else: row.pack_forget()
            F["lim_label"].config(text="Password to " + (words[0] if len(words) == 1 else ", ".join(words[:-1]) + " or " + words[-1]) + ":" if off else "")
            ready = off or (F["who"].get() == "pw" and F["pw"].get())
            F["main"].config(state="normal" if ready else "disabled")
        def build(body, changed):
            self.section(body, "Who can open it")
            F["who"] = tk.StringVar(body, "pw" if self.password else "all")
            for text, value in (("Anyone", "all"), ("Only with a password", "pw")):
                F["who_last"] = tk.Radiobutton(body, text=text, variable=F["who"], value=value, anchor="w", command=fit)
                F["who_last"].pack(fill="x", padx=24, pady=(0, 4))
            F["pw_row"], F["pw"] = field(body, (2, 0))
            self.section(body, "What others may do")
            F["perms"] = []
            for text, _, bits in PERMS:
                v = tk.BooleanVar(body, allowed & bits == bits); F["perms"].append(v)
                F["last_tick"] = tk.Checkbutton(body, text=text, variable=v, anchor="w", command=fit)
                F["last_tick"].pack(fill="x", padx=24, pady=(0, 4))
            F["lim_label"] = tk.Label(body, anchor="w")
            F["lim_row"], F["owner"] = field(body, (0, 0), F["lim_label"])
            tk.Frame(body, height=1, bg=LINE).pack(fill="x", padx=24, pady=(22, 14))
            F["keep"] = tk.BooleanVar(body, True)
            tk.Checkbutton(body, text="Remember in passwords.txt", variable=F["keep"], anchor="w").pack(fill="x", padx=24)
            return F["pw"]
        def apply(pages):                                  # (the panel is closed by now: its values from their variables)
            pw = F["pw"].var.get() if F["who"].get() == "pw" else ""
            perms = sum(bits for (_, _, bits), v in zip(PERMS, F["perms"]) if v.get()) | pymupdf.PDF_PERM_ACCESSIBILITY
            limited = not all(v.get() for v in F["perms"])
            secret = limited and not F["owner"].var.get()
            owner = F["owner"].var.get() or __import__("secrets").token_urlsafe(18)
            self.checkpoint()                              # (then a plain copy: Save writes the new protection)
            plain = self.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE, no_new_id=True)
            self.doc.close(); self.doc = pymupdf.open("pdf", plain)
            self.password, self.limits, self.file_locked = pw or None, (owner, perms) if limited else None, True
            if F["keep"].get():
                for p in [pw] + ([owner] if limited and not secret else []): remember_password(p)
            reset_cache(); self.reset_keep_view(); self.set_title(); self.show_lock()
            self.say("Protected: Save to write it" + (" (only Unlock in PdfEdit lifts what is unticked)" if secret else "")
                     + "   (Undo to revert)")
        sub = "Protected with a password" if self.password else "Restricted" if self.protected() else "Not protected"
        self.edit_panel("Protect", sub, self.current(), build, None, apply, main="Protect")
        F["main"] = self.edit.main; fit()

    # ---------- Find & Replace, in the panel ----------
    FIND_MARK, FIND_HERE = (255, 214, 0, 105), (255, 140, 0, 130)   # a match on the page / the one shown in the list

    def find(self, replace=False, query=None, at=None, note=""):
        """Find & Replace in the panel (Ctrl+F, the top bar's magnifier, a word's right-click menu): every match on every
        page as you type, marked on the pages and listed; Replace (this one, then the next) and Replace All in the text
        itself, its font, size and colour kept; Erase All; Read Text for scans without text yet. at: (page, letter) to
        go on from (after a change); note: what was just done."""
        e = self.edit
        if e and getattr(e, "find", None):                 # (open already: back to its boxes)
            if query is not None: e.find["q"].set(query)
            box = e.find["boxes"][1 if replace else 0]; box.focus_set(); box.selection_range(0, "end")
            return
        if not self.tool_ready(): return
        st = self.find_st = getattr(self, "find_st", None) or {"q": "", "r": "", "case": False, "words": False}
        if query is not None: st["q"] = query
        F = {}                                             # the panel's parts and what it found
        def build(body, changed):
            self.section(body, "Find")
            F["q"], F["r"] = tk.StringVar(body, st["q"]), tk.StringVar(body, st["r"])
            qe = tk.Entry(body, textvariable=F["q"]); qe.pack(fill="x", padx=24, ipady=4)
            row = tk.Frame(body); row.pack(fill="x", padx=24, pady=(6, 0))
            F["count"] = tk.Label(row, text="", fg=MUTED, anchor="w"); F["count"].pack(side="left")
            for k, step in (("down", 1), ("up", -1)):
                tk.Button(row, image=self.icon_image(k, TEXT), padx=8, pady=4,
                          command=lambda s=step: go(s)).pack(side="right", padx=(4, 0))
            row = tk.Frame(body); row.pack(fill="x", padx=24, pady=(6, 0))
            F["case"], F["words"] = tk.BooleanVar(body, st["case"]), tk.BooleanVar(body, st["words"])
            for key, text in (("case", "Match case"), ("words", "Whole words")):
                tk.Checkbutton(row, text=text, variable=F[key], command=later).pack(side="left", padx=(0, 18))
            self.section(body, "Replace with")
            re_ = tk.Entry(body, textvariable=F["r"]); re_.pack(fill="x", padx=24, ipady=4)
            row = tk.Frame(body); row.pack(fill="x", padx=24, pady=(6, 0))
            row.columnconfigure((0, 1), weight=1, uniform="b")
            tk.Button(row, text="Replace", command=replace_one).grid(row=0, column=0, sticky="ew", padx=(0, 4))
            tk.Button(row, text="Erase All", command=erase_all).grid(row=0, column=1, sticky="ew", padx=(4, 0))
            F["note"] = tk.Label(body, text=note, fg=SUCCESS if note else MUTED, anchor="w", justify="left")
            F["note"].pack(fill="x", padx=24, pady=(10, 0))
            F["read"] = tk.Button(body, text="Read Text", command=lambda: self.read_text(F["unread"]))
            self.section(body, "Found")
            F["list"] = tk.Listbox(body, height=12, activestyle="none", relief="flat", highlightthickness=0, bd=0,
                                   bg=PANEL_BG, fg=TEXT, selectbackground=HOVER_BG, selectforeground=DIALOG_COLOR,
                                   font=self.ui_font, exportselection=False)
            F["list"].pack(fill="both", expand=True, padx=24)
            F["list"].bind("<<ListboxSelect>>", lambda ev: F["list"].curselection() and show(F["list"].curselection()[0]))
            qe.bind("<Return>", lambda ev: (go(1), "break")[1]); qe.bind("<Shift-Return>", lambda ev: (go(-1), "break")[1])
            re_.bind("<Return>", lambda ev: (replace_one(), "break")[1])   # (not the panel's Enter: Replace All)
            F["q"].trace_add("write", lambda *a: later()); F["boxes"] = (qe, re_)
            return re_ if replace else qe
        def later():                                       # search again a moment after the last key
            if F.get("job"): self.after_cancel(F["job"])
            F["job"] = self.after(200, search)
        def search():
            st.update(q=F["q"].get(), case=F["case"].get(), words=F["words"].get())
            if F.get("more"): self.after_cancel(F["more"])
            F.update(found=[], cur=-1, page=0, unread=[], job=None, more=None, index=F.get("index", {}))
            F["list"].delete(0, "end"); more()
        def more():                                        # a few pages at a time: the window stays free
            if self.edit is not e_ or F["job"]: return
            q, n, f = st["q"].strip(), len(self.doc), self.ui_font
            col = f.measure("Page ") + len(str(n)) * max(f.measure(d) for d in "0123456789")
            hair = max(1, f.measure("\u200a"))
            for i in range(F["page"], min(n, F["page"] + 6)):
                if i not in F["index"]: F["index"][i] = find_index(self.doc[i])
                if needs_text(self.doc[i]): F["unread"].append(i)
                letters = F["index"][i][1]
                for a, b in reading_order(self.doc[i], letters, find_in(letters, q, st["case"], st["words"]) if q else []):
                    kind = letters[a][2]
                    F["found"].append((i, a, b, kind))
                    tag = FIND_KINDS.get(kind, "")
                    page = f"Page {i + 1}"                 # (hair spaces up to the widest page number: the lines start together)
                    page += "\u200a" * max(0, round((col - f.measure(page)) / hair))
                    F["list"].insert("end", f"{page}    {match_line(letters, a, b)}" + (f"    \u00b7 {tag}" if tag else ""))
                    if F["cur"] < 0 and (at is None or (i, a) >= at): show(len(F["found"]) - 1)
            F["page"] = min(n, F["page"] + 6)
            if F["page"] < n: F["count"].config(text=f"{len(F['found'])} so far, page {F['page']} / {n}\u2026"); F["more"] = self.after(1, more)
            else: told()
            self.draw_marks()
        def told():                                        # the count, and what Replace leaves
            found, k = F["found"], F["cur"]
            F["count"].config(text=(f"{k + 1} of {len(found)}" if k >= 0 else f"{len(found)} found") if st["q"].strip() else "")
            scans = sum(f[3] == "scan" for f in found); hidden = sum(f[3] == "hidden" for f in found)
            parts = [note] if note else []
            if scans: parts.append(f"{scans} on scans: found, but only Erase All changes them (the words are part of the picture).")
            if hidden: parts.append(f"{hidden} hidden (white, tiny or covered): Replace leaves {'it' if hidden == 1 else 'them'}, Erase All removes {'it' if hidden == 1 else 'them'}.")
            if F["unread"]: parts.append(f"{describe_pages([p + 1 for p in F['unread']]).capitalize()}: scanned without text, so not searched yet.")
            F["note"].config(text="\n".join(parts), fg=SUCCESS if note and len(parts) == 1 else MUTED)
            if F["unread"]: F["read"].pack(anchor="w", padx=24, pady=(8, 0), after=F["note"])
            else: F["read"].pack_forget()
        def show(k):                                       # match k: chosen in the list, scrolled into view, orange
            F["cur"] = k; i, a, b, _ = F["found"][k]
            F["list"].selection_clear(0, "end"); F["list"].selection_set(k); F["list"].see(k)
            boxes = [r * self.doc[i].rotation_matrix for r in match_boxes(F["index"][i][1], a, b)]
            if boxes and self.tops:
                r, cw, ch = boxes[0], self.cv.winfo_width(), self.cv.winfo_height()
                x, y = self.lefts[i] + r.x0 * self.zoom, self.tops[i] + r.y0 * self.zoom
                vx, vy = self.cv.canvasx(0), self.cv.canvasy(0)
                if not (vx <= x <= vx + cw - 40 and vy + 20 <= y <= vy + ch - 40): self.view_to(x - cw / 3, y - ch / 3)
            told(); self.show()
        def go(step):
            if F["found"]: show((F["cur"] + step) % len(F["found"]))
        def changed_by(do, what):                          # Replace / Erase on the document: Undo, then Find again
            was, snap = self.dirty, self.snapshot()
            here = F["found"][F["cur"]][:2] if F["cur"] >= 0 else None
            st["r"] = F["r"].get()
            try: counted = do()
            except Exception as ex:
                self.doc, self.dirty = pymupdf.open("pdf", snap[0]), was; self.reset()
                return self.error("Find & Replace", f"Could not change the text:\n{ex}")
            if not counted: self.dirty = was; return self.find(at=here)
            self.checkpoint(snap); self.reset_keep_view()
            self.find(at=here, note=what(counted))
        def pages_of(found):
            out = {}
            for i, a, b, kind in found: out.setdefault(i, []).append((a, b))
            return out
        def replace_in(found):
            got = [replace_matches(self.doc, i, *F["index"][i], m, F["r"].get()) for i, m in pages_of(found).items()]
            return sum(g[0] for g in got), any(g[1] for g in got)
        def replace_one():
            if F["cur"] < 0: return
            if F["found"][F["cur"]][3] in ("scan", "hidden"): return go(1)    # (not replaceable: on to the next)
            changed_by(lambda: replace_in([F["found"][F["cur"]]])[0], lambda n: "")
        def replace_all(pages=None):
            found = [f for f in F["found"] if f[3] not in ("scan", "hidden")]
            if not found: return self.find(note="Nothing to replace: the matches are on scans or hidden.")
            res = {}
            def do(): res["n"], res["past"] = replace_in(found); return res["n"]
            changed_by(do, lambda n: f"\u2713 Replaced {n} in the text's own font and size. Undo brings it back."
                       + ("\nA line now runs past the page's margin: please check it." if res["past"] else ""))
        def erase_all():
            found = F["found"]
            if not found: return
            if not self.ask_yes_no("Erase All", f"Remove all {len(found)} matches for good? They are taken out of the "
                                   "text (and of the picture on scans); Undo brings them back until you save."): return
            changed_by(lambda: sum(erase_matches(self.doc, i, F["index"][i][1], m) for i, m in pages_of(found).items()),
                       lambda n: f"\u2713 Erased {n}. Undo brings {'it' if n == 1 else 'them'} back.")
        self.edit_panel("Find & Replace", f"All {len(self.doc)} page{'s' if len(self.doc) != 1 else ''}", self.current(),
                        build, None, replace_all, main="Replace All", cancel="Close")
        e_ = self.edit; e_.find = F
        search()

    def draw_marks(self):
        """See-through marks over the pages in view: a form's fields light blue; the matches of Find yellow, the one
        chosen orange."""
        self.cv.delete("found")
        if not self.doc or not self.tops: return
        F = getattr(self.edit, "find", None)
        a, b = self.page_at(self.cv.canvasy(0)), self.page_at(self.cv.canvasy(self.cv.winfo_height()))
        marks = [(i, r, self.FIELD_TINT) for i in range(a, b + 1) for r, _, _ in self.page_fields(i)] if self.doc.is_form_pdf else []
        for k, (i, s, e, _) in enumerate(F.get("found", []) if F else []):
            if a <= i <= b:
                marks += [(i, r * self.doc[i].rotation_matrix, self.FIND_HERE if k == F["cur"] else self.FIND_MARK)
                          for r in match_boxes(F["index"][i][1], s, e)]
        cache = self.mark_imgs
        for i, r, colour in marks:
            w, h = max(2, round(r.width * self.zoom)), max(2, round(r.height * self.zoom))
            key = (w, h, colour)
            if key not in cache:
                cache[key] = tk.PhotoImage(data=drawn_png(w, h, lambda dr, k_, c=colour: dr.rectangle((0, 0, w * k_, h * k_), fill=c)))
            self.cv.create_image(self.lefts[i] + r.x0 * self.zoom, self.tops[i] + r.y0 * self.zoom, anchor="nw",
                                 image=cache[key], tags="found")
        if len(cache) > 400: cache.clear()

    def read_text(self, pages=None):
        """Read Text (Edit, or the Find panel for its scans without text): Windows reads the words of scanned pages
        without text, and each becomes invisible text over it. In the panel: the language (when Windows has several)
        and the pages; at once when there is nothing to choose."""
        if not self.tool_ready(): return
        if sys.platform != "win32":
            return self.info("Read Text", "Read Text uses Windows' own text reader (Windows 10 or 11), so it isn't available here.")
        langs = ocr_languages()[1]
        if not langs:
            return self.info("Read Text", "Windows has no text reader language yet. Add one (for example English, or Chinese "
                             "(Simplified)) in Windows Settings \u203a Time & language \u203a Language & region, then try again.")
        n = len(self.doc)
        unread = [i for i in range(n) if needs_text(self.doc[i])]
        if not unread: return self.say("Every page already has its text: nothing to read.")
        saved = load_settings().get("ocr_lang")
        st = {"lang": saved if saved in dict(langs) else langs[0][0]}
        def apply(chosen):
            save_setting("ocr_lang", st["lang"])
            self.run_on_pages("Read Text", "Could not read the text", lambda d, p, progress: ocr_pages(d, p, st["lang"], progress),
                              chosen, "no scan without text: nothing to read.", "text read: it can now be found, selected and copied")
        if len(langs) == 1 and (n == 1 or pages): return apply(pages or unread)
        def build(body, changed):
            self.section(body, "Language")
            row = tk.Frame(body); row.pack(fill="x", padx=24)
            chips = {}
            def pick(tag):
                st["lang"] = tag
                for t, b in chips.items(): self.paint_chip(b, t == tag)
            for tag, name in langs: chips[tag] = self.chip(row, name, lambda t=tag: pick(t), width=0)
            pick(st["lang"])
            tk.Label(body, text="The languages Windows can read. Add others in Windows Settings \u203a Time & language "
                     "\u203a Language & region.", fg=MUTED, anchor="w", justify="left").pack(fill="x", padx=24, pady=(8, 0))
            tk.Label(body, text="Each word becomes invisible text over the scan: the page looks the same, and its text can "
                     "be found, selected and copied. Read on this PC: nothing is sent anywhere.", fg=MUTED, anchor="w",
                     justify="left").pack(fill="x", padx=24, pady=(14, 0))
        i = self.current() if self.current() in unread else unread[0]
        self.edit_panel("Read Text", f"Scanned pages without text: {describe_pages([p + 1 for p in unread])}", i, build,
                        None, apply, pages=True, main="Read Text")

    def draw_zoom(self, text):
        """The zoom control, as in the design: a soft grey pill (radius 9, 3 px padding, as tall as a button) holding
        \u2212, the percentage, + and Fit, 2 px apart; the part under the mouse turns white."""
        self.zoom_shown = text
        cv, P = self.zoom_cv, self.bar_px
        key = (text, self.bar_scale)
        if getattr(self, "_zoom_text", None) and self._zoom_text[1:] == key[1:]:
            if self._zoom_text[0] != text: cv.itemconfigure("pct", text=text); self._zoom_text = key
            return
        self._zoom_text = key
        pad, g = P(3), P(2)                                # (as tall as a button; the parts a line plus 6 px)
        bh = self.btn_h - 2 * pad; bw, mid = bh + P(6), self.bar_font.measure("000%") + P(16)
        w, h = pad * 2 + bw * 3 + mid + g * 3, pad * 2 + bh
        cv.config(width=w, height=h); cv.delete("all")
        cv.create_image(0, 0, anchor="nw", image=PillButton.shape(w, h, P(9), PILL_BG))
        xs = (pad, pad + bw + g, pad + bw + g + mid + g, pad + 2 * (bw + g) + mid + g)
        for k, x0 in enumerate(xs):
            cv.create_image(x0, pad, anchor="nw", image=PillButton.shape(mid if k == 1 else bw, bh, P(7), "#FFFFFF"),
                            state="hidden", tags=(f"zh{k}", "zh"))
        n = self.icon_px - P(2)
        for x0, icon in ((xs[0], "minus"), (xs[2], "plus"), (xs[3], "Fit")):   # (whole pixels: sharp)
            cv.create_image(x0 + (bw - n) // 2, (h - n) // 2, anchor="nw", image=icon_photo(icon, n, "#555555", 1.8))
        cv.create_text(xs[1] + mid / 2, h / 2 - text_lift(self, self.bar_font), text=text, font=self.bar_font,
                       fill="#333333", tags="pct")
        self.zoom_parts = tuple(x - g // 2 for x in xs[1:])

    def build_hint(self):
        """The maroon bar over the top of the page view while a tool waits for the mouse (it floats: the page
        doesn't move): the tool's icon and name, what to do, and Cancel."""
        h = self.hint = tk.Frame(self, bg=HOVER_BG, highlightthickness=1, highlightbackground="#E6CDD1")
        self.hint_icon = tk.Label(h, bg=HOVER_BG); self.hint_icon.pack(side="left", padx=(14, 6), pady=7)
        self.hint_name = tk.Label(h, bg=HOVER_BG, fg=DIALOG_COLOR, font=self.ui_bold); self.hint_name.pack(side="left")
        self.hint_text = tk.Label(h, bg=HOVER_BG, fg="#5A2A30", font=self.ui_font); self.hint_text.pack(side="left", padx=12)
        look = dict(relief="flat", bd=0, padx=10, pady=2, cursor="hand2", font=self.ui_font, highlightthickness=1,
                    highlightbackground=DIALOG_COLOR, activebackground=PRESS_BG, activeforeground=DIALOG_COLOR)
        self.hint_cancel = tk.Button(h, command=self.cancel_mode, bg=HOVER_BG, fg=DIALOG_COLOR, **look)
        self.hint_cancel.pack(side="right", padx=10, pady=5)
        self.hint_ok = tk.Button(h, bg=DIALOG_COLOR, fg="white", **dict(look, font=self.ui_bold, activeforeground="white",
                                                                          activebackground=PRIMARY_HOVER))

    def show_hint(self, tool, text, ok=None, cancel="Cancel \u00b7 Esc"):
        """The hint bar for a tool: its name, what to do, Cancel (with this text; None: a cross that closes the bar)
        and, if given, a main button ok = (text, command) beside it."""
        self.hint_icon.config(image=self.icon_image(tool, DIALOG_COLOR)); self.hint_name.config(text=tool); self.hint_text.config(text=text)
        if cancel: self.hint_cancel.config(text=cancel, image="", command=self.cancel_mode, padx=10, highlightthickness=1)
        else:                                              # (just the cross, no frame round it)
            self.hint_cancel.config(text="", image=self.icon_image("close", DIALOG_COLOR), command=self.hide_hint, padx=4,
                                    highlightthickness=0)
        if ok: self.hint_ok.config(text=ok[0], command=ok[1]); self.hint_ok.pack(side="right", padx=(0, 10), pady=5, before=self.hint_cancel)
        else: self.hint_ok.pack_forget()
        was, self.hint_on = getattr(self, "hint_on", False), True; self.place_hint()
        if not was: self.relayout()                        # the pages move down below the bar

    def place_hint(self):
        """The hint bar over the top of the page view."""
        if not getattr(self, "hint_on", False): return
        self.hint.place(in_=self.cv, x=0, y=0, relwidth=1); self.hint.lift()

    def hide_hint(self):
        if not getattr(self, "hint_on", False): return
        self.hint_on = False; self.hint.place_forget(); self.relayout()   # (and back up)

    def pick_colour(self, d, done, preview):
        """The eyedropper of a text window d: the next click on the page picks its colour, done(rgb); preview(rgb)
        shows the colour under the mouse as it moves. The window waits meanwhile; Esc or a click off the page cancels."""
        if not self.doc: return
        d.grab_release(); self.cv.grab_set(); self.cv.focus_set(); self.cv.config(cursor="crosshair")
        self.cv.delete("hl"); self.hl_item = None
        def finish(c):
            self.picking = None; self.cv.grab_release(); self.cv.config(cursor=""); preview(None)
            d.grab_set(); d.focus_force()
            if c: done(c); self.custom_colours = [colorref(c)] + [k for k in self.custom_colours if k != colorref(c)][:15]
            self.say("Colour picked from the page (also in More\u2026's custom colours)" if c else "Colour pick cancelled")
            return True
        self.picking = dict(move=lambda e: preview(self.ink_at(e)), click=lambda e: finish(self.ink_at(e)), cancel=lambda: finish(None))
        self.say("Click the colour on the page.   (Esc to cancel)")

    def ask_colour(self, d, rgb):
        """The colour window (Windows' own) over d, starting at rgb (0..1). Returns the chosen colour or None. Its 16
        custom colours start empty for each document opened; colours picked from the page come first, and ones
        added with "Add to Custom Colors" stay until another document is opened."""
        if sys.platform != "win32":
            from tkinter import colorchooser
            got = colorchooser.askcolor(color="#%02x%02x%02x" % tuple(round(v * 255) for v in rgb), parent=d, title="Text colour")
            return tuple(v / 255 for v in got[0]) if got and got[0] else None
        import ctypes
        from ctypes import wintypes as wt
        HOOK = ctypes.WINFUNCTYPE(ctypes.c_size_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        class CHOOSECOLOR(ctypes.Structure):
            _fields_ = [("lStructSize", wt.DWORD), ("hwndOwner", wt.HWND), ("hInstance", wt.HWND), ("rgbResult", wt.DWORD),
                        ("lpCustColors", ctypes.POINTER(wt.DWORD)), ("Flags", wt.DWORD), ("lCustData", wt.LPARAM),
                        ("lpfnHook", HOOK), ("lpTemplateName", wt.LPCWSTR)]
        def hook(hwnd, msg, *_):                           # (its title, as it opens)
            if msg == 0x0110: ctypes.windll.user32.SetWindowTextW(hwnd, "Text colour")
            return 0
        keep = HOOK(hook); cust = (wt.DWORD * 16)(*getattr(self, "custom_colours", [0xFFFFFF] * 16))
        cc = CHOOSECOLOR(ctypes.sizeof(CHOOSECOLOR), ctypes.windll.user32.GetParent(d.winfo_id()), None, colorref(rgb), cust,
                         0x1 | 0x2 | 0x10 | 0x100, 0, keep, None)     # (start colour, full window, title hook, any colour)
        ok = ctypes.windll.comdlg32.ChooseColorW(ctypes.byref(cc))
        self.custom_colours = list(cust)
        return tuple((cc.rgbResult >> k & 255) / 255 for k in (0, 8, 16)) if ok else None

    def ink_at(self, e):
        """The colour on the page under the mouse (0..1 RGB), or None off the pages: of the few pixels round it,
        the one least like the lightest (on thin text: the letters' own colour, not their edge on the paper)."""
        cx, cy, i = self.mouse_page(e)
        x, y = (cx - self.lefts[i]) / self.zoom, (cy - self.tops[i]) / self.zoom
        page = self.doc[i]
        if not (0 <= x <= page.rect.width and 0 <= y <= page.rect.height): return None
        r = 2 / self.zoom                                  # (2 screen pixels round it)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(self.zoom, self.zoom), clip=pymupdf.Rect(x - r, y - r, x + r, y + r),
                              alpha=False, colorspace=pymupdf.csRGB)
        px = [tuple(pix.samples[k:k + 3]) for k in range(0, len(pix.samples), 3)] or [(255, 255, 255)]
        light = max(px, key=sum)
        ink = max(px, key=lambda c: sum((a - b) ** 2 for a, b in zip(c, light)))
        return tuple(v / 255 for v in ink)

    def cancel_mode(self):
        """Esc or Cancel: stop what is waiting for the mouse (placing a copy, erasing, moving, adding text)."""
        if not self.doc: return
        if self.organizer: return self.organizer.close(), self.say("Organize cancelled")
        if self.edit: return self.end_edit()
        if getattr(self, "picking", None): return self.picking["cancel"]()
        (getattr(self, "pasting", None) and self.paste_off("Paste cancelled")) or \
            (self.erasing and self.erase_off(f"{self.erase_kind} cancelled")) or \
            (getattr(self, "moving", None) and self.move_cancel()) or \
            (self.adding and self.add_text_off("Add Text cancelled")) or \
            (self.locked and self.unlock("Crop cancelled" if self.locked["crop"] else "Transform done"))

    def build_tools(self):
        cmds = {"Add Text": self.add_text_mode, "Add Image": self.add_image, "Copy Area": self.copy_area_mode, "Erase": self.erase,
                "Smart Erase": self.erase_content, "Remove Watermark": self.remove_watermark,
                "Organize": self.organize, "Rotate Left": lambda: self.rotate(-90), "Rotate Right": lambda: self.rotate(90),
                "Auto Rotate": self.auto_rotate, "Deskew": self.deskew, "Delete": self.delete_pages, "Export": self.export_pages,
                "Clean Background": self.clean_background, "Blend": self.blend, "Read Text": self.read_text,
                "Greyscale": lambda: self.picture_tool("Greyscale"), "Black & White": lambda: self.picture_tool("Black & White"),
                "Shrink": self.shrink, "Flatten": self.flatten, "Unlock": self.remove_security, "Sanitize": self.sanitize,
                "Protect": self.protect}
        self.print_setups = {}                             # (Windows: each printer's setup, as changed in its Settings)
        # the panel on the left: every tool by section (a tool with settings opens in it, wider)
        p = self.tools_inner = tk.Frame(self.tools, bg=PANEL_BG)          # (moves up and down with the wheel when
        p.place(x=0, y=0, relwidth=1); self.tools_scroll = 0              #  the window is too low for all tools)
        head = self.tools_head = tk.Frame(p, bg=PANEL_BG)
        tk.Label(head, text="Tools", bg=PANEL_BG, fg="#9A948D", font=self.bar_font).pack(side="left")
        self.pin_btn = PillButton(head, self.toggle_pin, font=self.bar_font, fg="#77706A", icon="pin", bg=PANEL_BG, soft=True)
        self.pin_btn.pack(side="right"); self.add_tip(self.pin_btn, "Pin: keep the tools open. Click again to let them hide.")
        self.tool_sections = []
        for name, tools in TOOL_SECTIONS:
            hdr = tk.Label(p, text=name, bg=PANEL_BG, fg=TITLE, anchor="w", bd=0, padx=0, pady=0)   # (bold maroon, as written)
            self.add_tip(hdr, TIPS.get("section " + name, ""))
            rows = []
            for t in tools:
                b = PillButton(p, lambda c=cmds[t]: self.tool_pick(c), text=t, font=self.bar_font, fg="#383838", icon=t,
                               icon_fg="#77706A", bg=PANEL_BG, align="w", soft=True)
                b.tool = t; self.add_tip(b, TIPS.get(t, "")); rows.append(b)
                self.tool_buttons.append(b)
                if t in ("Erase", "Smart Erase", "Copy Area"): self.erase_btns[t] = b
                if t == "Add Text": self.add_btn = b
            self.tool_sections.append((hdr, rows))
        def wheel(e):
            h, full = self.tools.winfo_height(), p.winfo_reqheight()
            self.tools_scroll = min(0, max(h - full - 8, self.tools_scroll + (40 if e.delta > 0 else -40)))
            p.place_configure(y=self.tools_scroll); return "break"
        def bind_wheel(w):
            w.bind("<MouseWheel>", wheel); w.bind("<Button-4>", lambda e: wheel(type("E", (), {"delta": 120})()))
            w.bind("<Button-5>", lambda e: wheel(type("E", (), {"delta": -120})()))
            for c in w.winfo_children(): bind_wheel(c)
        bind_wheel(self.tools)
        self.tools_w, self.edit, self.tools_shown, self._tools_job = 0, None, False, None
        self.tools_pinned = load_settings().get("tools_pinned", True)
        self.size_tools()

    def size_tools(self):
        """The tool panel (design "A") at the Text Size: its words the chosen size, rows a line plus 12 px with icons
        as tall as a line, section names the same size in bold maroon; 12 px at the sides; at least 248 px wide."""
        P, L, I = self.bar_px, self.line, self.icon_px
        self.list_w = max(P(224), P(10) * 2 + I + P(11) + max(self.bar_font.measure(t) for _, ts in TOOL_SECTIONS for t in ts),
                          max(self.ui_bold.measure(n) for n, _ in TOOL_SECTIONS) + P(20))
        self.tools_head.pack(fill="x", padx=P(12) + P(10), pady=(P(10), 0))
        self.pin_btn.text = "Pinned" if self.tools_pinned else "Pin"
        self.pin_btn.layout(P(6), size=(I + P(5) + self.bar_font.measure(self.pin_btn.text) + 2 * P(8), L + P(8)),
                            icon_px=I - P(2), gap=P(5))
        self.pin_btn.set_on(self.tools_pinned)
        for hdr, rows in self.tool_sections:
            hdr.config(font=self.ui_bold)
            hdr.pack(fill="x", padx=P(12) + P(10), pady=(P(12), P(5)))
            for b in rows:
                b.layout(P(7), pad=(P(10), 0), size=(self.list_w, L + P(12)), icon_px=I, gap=P(11)); b.pack(padx=P(12))
        self.place_tools()

    def tools_width(self):
        """The panel's width: a share of the window while a tool is open in it, else the tool list's."""
        if self.edit:                                      # a tool open in the panel: a share of the window
            k = self.ui_font.cget("size") / self.default_text_size
            return round(self.winfo_width() * min(EDIT_MAX, EDIT_SHARE * k))
        return self.list_w + 2 * self.bar_px(12)

    def resize_tools(self):
        """The panel takes its width again (Text Size, the window's size, a tool opened or closed in it)."""
        w = self.tools_width()
        if w != self.tools_w or int(self.tools.cget("width")) != w: self.tools_w = w; self.tools.config(width=w)

    def panel_held(self):
        """The panel stays on the left (the pages laid out beside it): pinned, or a tool is open in it."""
        return self.tools_pinned or bool(self.edit)

    def place_tools(self):
        """The panel on the left while held; else hidden, with the maroon strip there (the mouse on it slides it in)."""
        self.resize_tools()
        if self.panel_held():
            self.edge.pack_forget(); self.tools.config(highlightthickness=0)
            if self.tools.winfo_manager() == "place": self.tools.place_forget()
            if self.tools.winfo_manager() != "pack":
                self.tools.pack(side="left", fill="y", before=self.view)
                self.panel_line.pack(side="left", fill="y", before=self.view)
            self.tools_shown = False
        else:
            if self.tools.winfo_manager() == "pack": self.tools.pack_forget(); self.panel_line.pack_forget()
            if not self.edge.winfo_ismapped(): self.edge.pack(side="left", fill="y", before=self.view)

    def show_tools(self):
        """The mouse on the strip: the panel slides in over the page (the page stays where it is)."""
        if self.panel_held() or self.tools_shown: return
        self.tools.config(highlightthickness=1, highlightbackground=LINE)   # (its edge over the page)
        self.tools_shown = True; self.slide_tools(-self.tools_w, 0)
        self.watch_tools()

    def hide_tools(self, slide=True):
        if not self.tools_shown or self.panel_held(): return
        self.tools_shown = False
        if slide: self.slide_tools(0, -self.tools_w)
        else: self.tools.place_forget()

    def slide_tools(self, x0, x1):
        if self._tools_job: self.after_cancel(self._tools_job); self._tools_job = None
        start = time.time()
        def step():
            t = 1 - (1 - min(1, (time.time() - start) / TOOLS_SLIDE)) ** 3          # eases out
            if x1 < 0 and t >= 1: self.tools.place_forget()
            else: self.tools.place(in_=self.view, x=round(x0 + (x1 - x0) * t), y=0, width=self.tools_w, relheight=1); self.tools.lift()
            self._tools_job = self.after(12, step) if t < 1 else None
        step()

    def watch_tools(self):
        """While the panel is slid in: hide it once the mouse has left it (unless a window of PdfEdit is open)."""
        def check():
            if not self.tools_shown or self.panel_held(): return
            try:
                mx, my = self.winfo_pointerxy()
                x0, y0 = self.tools.winfo_rootx(), self.tools.winfo_rooty()
                inside = (self.winfo_rootx() - 2 <= mx <= x0 + self.tools.winfo_width() + 12   # (the strip too: the mouse
                          and y0 - 6 <= my <= y0 + self.tools.winfo_height() + 6)              #  there keeps it out)
                busy = self.grab_current() is not None
            except tk.TclError:
                return
            if inside or busy: self.after(150, check)
            else: self.hide_tools()
        self.after(150, check)

    def tool_pick(self, command):
        """A tool was clicked: the slid-in panel goes away (unless pinned), then the tool starts."""
        self.hide_tools(slide=False); command()

    def toggle_pin(self):
        """Pin: keep the panel on the left, or let it hide behind the strip (remembered)."""
        self.tools_pinned = not self.tools_pinned
        try: save_setting("tools_pinned", self.tools_pinned)
        except Exception: pass
        self.size_tools(); self.update_idletasks(); self.relayout()

    def relayout(self):
        """Lay the pages out again (the space for them changed): what is on screen stays where it is when the
        page is wider than the view; a narrower page is centred again."""
        if not self.doc: return
        if self.organizer: self.organizer.layout()
        x, y, before = self.cv.canvasx(0), self.cv.canvasy(0), self.lefts[0] if self.lefts else 0
        self.draw(render=False)
        self.view_to(x + (self.lefts[0] - before), y); self.show()

    def set_active(self, b, on):
        """A tool button that stays 'on' while its mode is active (Erase, Add Text...): soft maroon, as the design."""
        if b: b.set_on(on)

    def show_page_info(self, i):
        """The top bar's page number, size (its paper's name, or the size in the chosen unit) and dpi for page i."""
        if i not in self.infos:
            try: self.infos[i] = page_info(self.doc[i])
            except Exception: self.infos[i] = ("", 0, 0, 0, "")
        name, w, h, dpi = self.infos[i][:4]
        size = name or (page_size(w, h, self.size_unit) if w else "")
        self.page_lbl.config(text=f"Page {i + 1} of {len(self.doc)}" + (" \u00b7 " if size else ""))
        self.size_lbl.config(text=size, cursor="" if name else "hand2")   # (a paper's name: nothing to switch)
        self.dpi_lbl.config(text=f" \u00b7 {dpi} dpi" if dpi else "")
        self.layout_bar()

    def size_tip(self):
        """The page's size in mm, cm and inches (the one shown marked), a scan's pixels, how to switch units."""
        if not self.doc: return ""
        name, w, h, _, pixels = self.infos.get(self.current(), ("", 0, 0, 0, ""))
        if not w: return ""
        lines = [page_size(w, h, u) + ("   (shown)" if u == self.size_unit and not name else "") for u in SIZE_UNITS]
        return "\n".join(lines + [pixels] * bool(pixels) + ["", "Click to switch units"] * (not name))

    def next_unit(self):
        """Clicking the size: mm \u2192 cm \u2192 in \u2192 mm, remembered."""
        if not self.doc or not self.size_lbl.cget("cursor"): return
        units = list(SIZE_UNITS)
        self.size_unit = units[(units.index(self.size_unit) + 1) % len(units)]
        try: save_setting("size_unit", self.size_unit)
        except Exception: pass
        self.show_page_info(self.current())

    def add_tip(self, widget, text):
        """Show text (or what the function text gives then) under the mouse once it has rested on widget for
        TIP_DELAY without moving."""
        if not text: return
        def restart(e):
            if self.tip: return                            # already showing: moving inside keeps it
            self.hide_tip(); self.tip_job = self.after(TIP_DELAY, lambda: self.show_tip(text() if callable(text) else text))
        widget.bind("<Enter>", restart, add="+"); widget.bind("<Motion>", restart, add="+")
        widget.bind("<Leave>", lambda e: self.hide_tip(), add="+")
        widget.bind("<ButtonPress>", lambda e: self.hide_tip(), add="+")

    def show_tip(self, text):
        """A small note just below the mouse pointer, in the chosen text size, kept on the screen."""
        self.hide_tip()
        if not text: return
        t = self.tip = tk.Toplevel(self); t.withdraw(); t.overrideredirect(True)
        try: t.attributes("-topmost", True)
        except tk.TclError: pass
        tk.Label(t, text=text, font=self.ui_font, justify="left", bg=TEXT, fg="#F4F2F2", padx=10, pady=6,
                 wraplength=self.ui_font.measure("0") * 46, bd=0).pack()
        t.update_idletasks()
        px, py = self.winfo_pointerxy()
        sx, sy, sw, sh = screen_area(self)
        w, h = t.winfo_reqwidth(), t.winfo_reqheight()
        x = min(max(sx, px + 12), sx + sw - w - 4)
        y = py + 22 if py + 22 + h <= sy + sh else py - h - 8   # above the pointer near the bottom of the screen
        t.geometry(f"+{x}+{y}"); t.deiconify()

    def hide_tip(self):
        if self.tip_job: self.after_cancel(self.tip_job); self.tip_job = None
        if self.tip:
            try: self.tip.destroy()
            except tk.TclError: pass
            self.tip = None

    def erase_off(self, note=None):
        self.erasing, self.erase_start = False, None
        self.cv.delete("erase"); self.cv.config(cursor="")
        self.set_active(self.erase_btn, False); self.hide_hint()
        self._note_until = 0
        if note: self.say(note)

    def _clamp(self, i, e):
        """Mouse position in canvas coordinates, kept on page i."""
        p = self.doc[i].rect
        x = min(max(self.cv.canvasx(e.x), self.lefts[i]), self.lefts[i] + p.width * self.zoom)
        y = min(max(self.cv.canvasy(e.y), self.tops[i]), self.tops[i] + p.height * self.zoom)
        return x, y

    def erase_press(self, e):
        i = self.page_at(self.cv.canvasy(e.y))
        x, y = self._clamp(i, e)
        self.erase_start = (i, x, y)
        col = FRAME_BLUE if self.erase_kind == "Copy Area" else "#d32f2f"      # copying: blue, erasing: red
        self.cv.create_rectangle(x, y, x, y, outline=col, width=2, dash=(6, 3), fill=col,
                                 stipple="gray25", tags="erase")

    def erase_drag(self, e):
        i, x0, y0 = self.erase_start
        x, y = self._clamp(i, e)                           # the rectangle stays on the page it started on
        self.cv.coords("erase", x0, y0, x, y)

    def erase_release(self, e):
        i, x0, y0 = self.erase_start
        x1, y1 = self._clamp(i, e)
        if abs(x1 - x0) < 4 or abs(y1 - y0) < 4:          # a click, not a drag: keep waiting for a rectangle
            self.erase_start = None; self.cv.delete("erase"); return
        z, ox, oy = self.zoom, self.lefts[i], self.tops[i]
        rect = pymupdf.Rect((min(x0, x1) - ox) / z, (min(y0, y1) - oy) / z, (max(x0, x1) - ox) / z, (max(y0, y1) - oy) / z)
        if self.erase_kind == "Copy Area": return self.copy_area_done(i, rect)
        self.checkpoint()
        self.config(cursor="watch"); self.update_idletasks()
        try:
            kind = self.erase_kind
            what = (erase_content if kind == "Smart Erase" else erase_area)(self.doc, i, rect)
        finally:
            self.config(cursor="")
        self.erase_off()
        self.page_changed(i)
        self.say(f"{'Erased' if kind == 'Erase' else 'Smart-erased'} on page {i + 1}: {what}   (Undo to bring it back)")

    def click(self, e):
        i, s = self.span_at(e)
        if not s: return
        got = self.ask_text(s, i)
        if got is None or (not got["restyled"] and got["text"] == s["text"]): return
        self.checkpoint()
        try:
            if got["restyled"]:
                note = restyle_span(self.doc, i, s, got["lines"], got["size"], got["rgb"], got.get("family"))
            else:
                note = edit_span(self.doc, i, s, got["text"])  # only the words changed: original font as before
        except Exception as ex:
            if self.undo: self.undo.pop()
            return self.error("Edit text", f"Could not change the text:\n{ex}")
        self.page_changed(i)
        self.say("Edited using " + note)

    def ask_text(self, s, i):
        """The edit window for a text run: the text (words can be made bold, italic or underlined one by one),
        size and colour, set to how the text is now. Shows, live while typing, which font the edit will use.
        Returns None (cancelled) or dict(text, lines, size, rgb, restyled): restyled = anything other than
        the words themselves changed."""
        d = Dialog(self); d.title("Edit text"); d.transient(self); d.resizable(False, False)
        page = self.doc[i]
        orig, onote, oL, oinfo = pick_font(self.doc, page, s, s["text"])   # the font as it is now
        size0, _, _, rgb0 = text_style(s, orig) if hasattr(orig, "text_length") else (s["size"], 1, 0, (0, 0, 0))
        size0 = round(size0, 1)
        ob, oi = span_style(s)
        ul = underlined_chars(page, s)
        start_runs = []                                     # the text as it is, with its underlined letters
        for c, u in zip(s["chars"], ul):
            if start_runs and start_runs[-1][3] == u: start_runs[-1] = (start_runs[-1][0] + c["c"], ob, oi, u, rgb0)
            else: start_runs.append((c["c"], ob, oi, u, rgb0))
        self.text_window_top(d, "Edit the text")
        box = self.rich_box(d, start_runs or [(s["text"], ob, oi, False, rgb0)], height=4, width=max(46, len(s["text"]) + 5),
                            colour=rgb0)
        box.frame.pack(fill="x", padx=20)
        found = find_font(s["font"], s.get("flags", 0))[1]
        cur_name = (found.get("listname") if found else None) or re.sub(r"^[A-Z]{6}\+", "", s["font"]).split("-")[0].split(",")[0]
        current = f"{cur_name}  (current)"                 # the font the text has now: chosen at first
        top = [f for f, _ in self.document_fonts() if f != cur_name]   # then the fonts this document uses most
        families = [current] + top + [None] + [f for f in (font_families() or []) if f != cur_name and f not in top]
        fam, size, style_widgets, _ = self.text_controls(d, box, families, current, f"{size0:g}", {current: cur_name})
        info = tk.Label(d, anchor="w", justify="left", font=self.ui_bold); info.pack(fill="x", padx=20, pady=(12, 0))
        detail = tk.Label(d, anchor="w", justify="left", font=self.ui_font, wraplength=self.ui_font.measure("0") * 70)
        detail.pack(fill="x", padx=20, pady=(2, 0))
        exact_std = onote.startswith("standard") and norm(onote[18:]) in (norm(s["font"]), "times" if norm(s["font"]) == "timesroman" else "")
        def restyled():
            lines = box.lines()
            styles = {tuple(st[:2]) for line in lines for _, *st in line}
            try: n = float(size.get().replace(",", "."))
            except ValueError: n = size0
            now = [u for line in lines for t, _, _, u, _ in line for _ in t]
            recoloured = any(any(abs(a - b) > 0.01 for a, b in zip(c, rgb0)) for line in lines for *_, c in line)
            return (len(lines) > 1 or styles - {(ob, oi)} or now != ul or abs(n - size0) > 0.05 or recoloured
                    or fam.get() != current)
        def check(*_):
            t = box.tb.get("1.0", "end-1c") or " "
            if fam.get() != current:
                head, more, col = (f"\u270e  New font: the text is written again in {fam.get()}", "Bold / italic parts "
                                   "use that font's bold / italic from your computer.", DIALOG_COLOR)
            elif restyled():
                head, more, col = ("\u270e  New style: the text is written again in this style", "Plain parts keep the "
                                   "original font where it has the letters; bold / italic parts use that font's bold / "
                                   "italic from your computer.", DIALOG_COLOR)
            else:
                _, note, _, fi = pick_font(self.doc, page, s, t)
                if note.startswith("standard") and exact_std:  # a standard PDF font: the built-in copy IS the original
                    head, more, col = "\u2714  Original font found (standard PDF font " + note[18:] + ")", "", SUCCESS
                else:
                    head, more, col = describe(s, t, fi, orig, oinfo, oL)
            info.config(text=head, fg=col); detail.config(text=more, fg="#333")
        box.tb.bind("<KeyRelease>", lambda e: d.after_idle(check), add="+")
        box.tb.bind("<ButtonRelease-1>", lambda e: d.after(50, check), add="+")
        for w in style_widgets:                                # (re-check after a click on a style)
            w.bind("<ButtonRelease-1>", lambda e: d.after(80, check), add="+")
        size.trace_add("write", lambda *a: check()); fam.trace_add("write", lambda *a: check()); box.on_colour = check
        res = [None]
        def ok(e=None):
            lines = box.lines()
            text = "".join(t for line in lines for t, *_ in line)
            try: n = float(size.get().replace(",", "."))
            except ValueError: n = 0
            if not 4 <= n <= 200:
                info.config(text="Size: a number from 4 to 200.", fg=ERROR); return "break"
            res[0] = dict(text=text, lines=lines, size=n, rgb=rgb0, restyled=bool(restyled()),
                          family=None if fam.get() == current else fam.get())
            d.destroy(); return "break"
        self.text_window_buttons(d, ok, "OK")
        box.tb.bind("<Return>", ok)
        check(); center_on_screen(d, self)
        box.tb.focus_set(); box.tb.tag_add("sel", "1.0", "end-1c"); box.refresh(); d.grab_set(); self.wait_window(d)
        return res[0]

    def flatten(self):
        """Turn every page into an image (optionally no bigger than a size). Can be undone until you save."""
        if not self.doc: return
        choice = self.ask_flatten()
        if not choice: return
        mode, limit = choice
        if limit: return self.flatten_to_size(limit)
        pos = self.cv.yview()[0]
        def progress(i):
            self.say(f"Flattening page {i + 1} / {len(self.doc)} ..."); self.update_idletasks()
        self.config(cursor="watch"); self.update_idletasks()
        try:
            flat, used = flatten_doc(self.doc, mode, progress=progress, password=self.password)
        finally:
            self.config(cursor="")
        self.checkpoint()
        self.doc = pymupdf.open("pdf", flat.tobytes(garbage=3, deflate=True, no_new_id=True))
        reset_cache(); self.reset(); self.cv.yview_moveto(pos)
        dpis = sorted({d for d, _ in used})
        res = f"{dpis[0]} dpi" if len(dpis) == 1 else f"{dpis[0]}-{dpis[-1]} dpi"
        fmts = " + ".join(sorted({f.upper() for _, f in used}))
        self.say(f"Flattened {len(self.doc)} page(s): {FLATTEN_MODES[mode][0]}, {res}, {fmts}"
                                f"   (Undo to revert, Save to keep)")
        self.size_when_saved(pdf_size(self.doc, self.password))

    def ask_flatten(self):
        """Choose how to flatten: returns (mode, size limit in bytes or None), or None if cancelled.
        With a size limit the quality is chosen automatically, so the three choices are greyed out."""
        d = Dialog(self); d.title("Flatten to image"); d.transient(self); d.resizable(False, False)
        res, choice = [None], tk.StringVar(value="document")
        tk.Label(d, text=f"Turn all {len(self.doc)} page(s) into images", font=self.ui_title,
                 anchor="w").pack(fill="x", padx=24, pady=(20, 2))
        tk.Label(d, text="Text will no longer be selectable, searchable or editable; OCR is needed to read it again.\n"
                         "Links, comments and form fields become part of the picture. You can Undo until you save.\n"
                         "A PDF made from text usually gets bigger: each page becomes a picture.",
                 font=self.ui_font, fg="#555", justify="left", anchor="w").pack(fill="x", padx=24, pady=(0, 12))
        mode_widgets = []
        for key, (title, text) in FLATTEN_MODES.items():
            rb = tk.Radiobutton(d, text=title, variable=choice, value=key, font=self.ui_bold, anchor="w")
            rb.pack(fill="x", padx=24)
            mark = self.mark_images("radio")[0].width()        # descriptions line up with the choice's name
            lb = tk.Label(d, text=text, font=self.ui_font, fg="#555", justify="left", anchor="w", wraplength=520)
            lb.pack(fill="x", padx=(24 + mark + 1, 24), pady=(0, 10)); mode_widgets += [rb, lb]
        # optional size limit
        box = tk.Frame(d, bd=1, relief="groove"); box.pack(fill="x", padx=24, pady=(6, 4))
        row = tk.Frame(box); row.pack(fill="x", padx=14, pady=(10, 2))
        tk.Label(row, text="Limit file size to", font=self.ui_bold).pack(side="left")
        on_disk = os.path.getsize(self.path) if self.path and os.path.exists(self.path) else pdf_size(self.doc, self.password)
        en, limit = self.size_box(row, on_disk, lambda: on_limit(), empty=True)   # (the unit as the file's size)
        tk.Label(row, text="  (optional)", font=self.ui_font).pack(side="left")
        tk.Label(box, text="Leave empty for no limit. With a limit, PdfEdit picks the best quality that fits.",
                 font=self.ui_font, fg="#555", anchor="w").pack(fill="x", padx=14, pady=(2, 10))
        err = tk.Label(d, text="", fg=ERROR, font=self.ui_font, anchor="w"); err.pack(fill="x", padx=24)
        def on_limit():
            on = limit() is not None
            for w in mode_widgets: w.config(state="disabled" if on else "normal")
            err.config(text="" if limit() != -1 else SIZE_HINT)
        def ok(e=None):
            n = limit()
            if n == -1: return on_limit()
            res[0] = (choice.get(), n); d.destroy()
        bf = self.footer(d, gap=10)
        tk.Button(bf, text="Cancel", width=10, font=self.ui_font, command=d.destroy).pack(side="right", padx=(8, 0))
        b = tk.Button(bf, text="Flatten", width=10, font=self.ui_bold, command=ok); b.primary = True; b.pack(side="right")
        d.bind("<Return>", ok)
        d.show()
        return res[0]

    def flatten_to_size(self, limit):
        """Flatten so the file is at most limit bytes, keeping text readable (at least READABLE_DPI) unless
        the user agrees to go below that. Every page is rendered once, straight at the quality that fits."""
        pos = self.cv.yview()[0]
        progress = self.progress_to("Flatten")
        self.config(cursor="watch"); self.update_idletasks()
        try:
            doc, after, what, ok = flatten_to_size_doc(self.doc, limit, progress, min_dpi=READABLE_DPI, password=self.password)
        except Exception as e:
            self.config(cursor="")
            return self.error("Flatten", f"Could not flatten this PDF:\n{e}", parent=self)
        self.config(cursor="")
        note = ""
        if not ok:
            again = self.ask_yes_no("Flatten",
                f"{nice_size(limit)} can't be reached while keeping the text easy to read.\n\n"
                f"The smallest readable result is about {nice_size(after)}.\n\n"
                f"Make it {nice_size(limit)} anyway? (Text may be blurry and hard to read.)\n\n"
                f"Yes: go smaller        No: keep the readable {nice_size(after)} version", parent=self)
            if again:
                self.config(cursor="watch")
                try:
                    doc, after, what, ok = flatten_to_size_doc(self.doc, limit, progress, password=self.password)
                finally:
                    self.config(cursor="")
                if not ok: note = "   (the smallest possible)"
            else:
                note = "   (smallest with readable text)"
        self.checkpoint()
        self.doc = doc; self.compact = True
        reset_cache(); self.reset(); self.cv.yview_moveto(pos)
        self.say(f"Flattened {len(self.doc)} page(s) to about {nice_size(after)}{note}: {what}.   (Undo to revert, Save to keep)")
        self._note_until = time.time() + 12; self.size_when_saved(after)

    def tool_ready(self):
        """A tool starts: it needs an open PDF, and Erase mode and Transform / Crop end first."""
        if not self.doc: return False
        self.end_edit()                                    # (another tool: the one open in the panel is cancelled)
        if self.erasing: self.erase_off()
        if self.locked: self.unlock()
        return True

    def checkpoint(self, snap=None):
        """Remember the document as it is now (or snap, taken earlier) for Undo; a new change clears Redo. (Any
        change closes a tool open in the panel: what it shows would be out of date.)"""
        self.end_edit()
        self.undo = (self.undo + [snap or self.snapshot()])[-HISTORY:]; self.redo = []

    def progress_to(self, title):
        """A progress(text) function that shows "title: text" in the status bar while a long job runs. While it
        runs, clicks and keys wait: they all go to the status line, which does nothing with them (Undo, another
        tool or PDF, or closing PdfEdit in the middle would change the document under the job)."""
        def progress(text):
            self.status.config(text=f"{title}: {text}")
            if not self.busy:
                self.busy, self.held_tags, self.held_focus = True, self.status.bindtags(), self.focus_get()
                self.status.bindtags((str(self.status),)); self.status.grab_set(); self.status.focus_set()
                self.after(50, self.not_busy)
            self.inside = True
            try: self.update()
            finally: self.inside = False
        return progress

    def not_busy(self):
        """The long job is over (this runs only once nothing calls progress any more): clicks and keys as usual."""
        if self.inside: return self.after(50, self.not_busy)
        self.busy = False; self.status.grab_release(); self.status.bindtags(self.held_tags)
        held = self.held_focus
        (held if held and held.winfo_exists() else self).focus_set()

    def snapshot(self):
        """In-memory copy for Undo/Redo: (PDF bytes, password to protect it with on Save).
        A protected PDF is copied with its protection: copying it unprotected would damage the open
        document's protection data, and the next Save would be broken."""
        self.dirty = True                                  # called before every change (and by Undo / Redo)
        self.new_size = None                               # (what the title shows would be out of date)
        return self.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_KEEP, no_new_id=True), self.password, self.limits

    def do_undo(self): self.step(self.undo, self.redo, "Undo")
    def do_redo(self): self.step(self.redo, self.undo, "Redo")

    def step(self, src, dst, name):
        """Undo/Redo: swap the current document with a saved copy (up to HISTORY steps each way)."""
        if not src: return self.say(f"Nothing to {name.lower()}")
        self.end_edit()
        dst.append(self.snapshot()); del dst[:-HISTORY]
        data, self.password, self.limits = src.pop()        # each copy remembers its own protection
        self.doc = pymupdf.open("pdf", data)
        if self.doc.needs_pass: self.doc.authenticate(self.password or "")
        self.reset_keep_view(); self.set_title()          # the view stays exactly where it was
        self.say(f"{name}   ({len(self.undo)} undo / {len(self.redo)} redo left)")

    def save(self):
        """Write to a temp file, then replace the original (works after undo/redo too).
        A new PDF that was never saved asks where to save it."""
        if not self.doc: return
        if self.is_new: return self.save_as()
        tmp = self.path + ".tmp"
        try: save_pdf(self.doc, tmp, self.password, self.compact, self.limits)
        except Exception:                                  # (a full disk, a folder that can't be written: the PDF
            if os.path.exists(tmp): os.remove(tmp)         #  open stays as it is, with its edits)
            raise
        data = open(tmp, "rb").read(); self.doc.close()    # (Windows can't replace a file that is open)
        try: os.replace(tmp, self.path)
        except OSError as e:                               # (open in another program: the edits stay here, unsaved)
            self.doc = pymupdf.open("pdf", data); os.remove(tmp); reset_cache(); self.reset_keep_view()
            if self.doc.needs_pass: self.doc.authenticate(self.password or "")
            return self.error("Save", f"Could not replace {os.path.basename(self.path)}:\n{e}\n\nIt may be open in another "
                                      "program. Your edits are kept: close it there and Save again, or use Save As.")
        self.doc = pymupdf.open(self.path); reset_cache(); self.dirty = False
        self.saved_at = time.time()
        if self.doc.needs_pass: self.doc.authenticate(self.password or "")
        self.file_locked = self.protected()
        self.set_title()
        self.say("Saved" + ("   (still password protected)" if self.password else "   (restricted)" if self.protected() else ""))

    def save_as(self):
        """Returns True if the PDF was saved, False if the user cancelled."""
        if not self.doc: return False
        name = os.path.basename(self.path) if self.is_new else os.path.splitext(os.path.basename(self.path))[0] + "_edited.pdf"
        p = filedialog.asksaveasfilename(parent=self, defaultextension=".pdf", filetypes=[("PDF", "*.pdf")],
                                         initialdir=os.path.dirname(os.path.abspath(self.path)), initialfile=name)
        if not p: return False
        if same_file(p, self.path) and not self.is_new:
            self.save(); return True
        if any(same_file(p, st["path"]) and not st["is_new"] for k, st in enumerate(self.files) if k != self.cur):
            self.error("Save As", f"{os.path.basename(p)} is open in PdfEdit: close it first, or save under another name.")
            return False
        save_pdf(self.doc, p, self.password, self.compact, self.limits); self.load(p, keep_zoom=True, password=self.password)
        self.saved_at = time.time()
        self.say("Saved" + ("   (still password protected)" if self.password else "   (restricted)" if self.protected() else ""))
        return True

    def scan(self):
        """File > Scan (Windows): the scanner, glass or feeder, colour, resolution, then Deskew and Clean Background
        as chosen; the pages go into a new PDF, after the current page or at the end. The window stays open: Scan
        more, then Done. Each scan can be undone. A new PDF opens beside the PDFs open (add_document)."""
        import shutil
        self.config(cursor="watch"); self.update_idletasks()
        try: found = [l[1:] for l in run_scan(scan="list")[1] if l[0] == "SCANNER" and len(l) >= 3]
        finally: self.config(cursor="")
        can = {f[0]: ({k: [int(v) for v in vs.split(",") if v.isdigit()] for k, _, vs in        # resolutions per source,
                       (part.rpartition("=") for part in f[2].split(";"))} if len(f) > 3 else {},
                      int(f[3]) if len(f) > 3 and f[3].isdigit() else 7) for f in found}          # sources (WIA flags; 7: all)
        if not found:
            return self.info("Scan", "No scanner found. Is it switched on and connected? (Windows lists them in "
                                     "Settings > Bluetooth & devices > Printers & scanners.)")
        saved = load_settings().get("scan", {})
        names = {f[0]: f[1] for f in found}
        st = {"device": saved.get("device") if saved.get("device") in names else found[0][0],
              "source": "glass", "tone": saved.get("tone", "grey"), "dpi": saved.get("dpi", 300),
              "paper": saved.get("paper", "A4"), "pos": None, "count": 0, "busy": False}
        d = Dialog(self); d.title("Scan"); d.transient(self)
        tk.Label(d, text="Scan pages", font=self.ui_title, anchor="w").pack(fill="x", padx=24, pady=(20, 2))
        tk.Label(d, text="Put the page on the scanner (or the pages in its feeder), then Scan.", fg="#555",
                 anchor="w").pack(fill="x", padx=24)
        self.section(d, "Scanner")
        pick = tk.Label(d, anchor="w", bg="white", bd=0, highlightthickness=1, highlightbackground=BORDER, padx=8, pady=5,
                        cursor="hand2"); pick.no_theme = True; pick.pack(fill="x", padx=24)
        which = tk.StringVar(d, value=st["device"])
        menu = tk.Menu(self, tearoff=0, font=self.ui_font, bg="white", fg=TEXT, activebackground=HOVER_BG,
                       activeforeground=DIALOG_COLOR)
        d.bind("<Destroy>", lambda e: e.widget is d and menu.destroy(), add="+")
        def dpis():                                        # the resolutions of this scanner's chosen source ([]: not known)
            per = can[st["device"]][0]
            return per.get(str(SCAN_SOURCES[st["source"]]), per.get("", []))
        def off(k, v):                                     # what this scanner can't do: greyed out
            caps = can[st["device"]][1]
            return k == "dpi" and bool(dpis()) and v not in dpis() or k == "source" and caps & SCAN_SOURCES[v] != SCAN_SOURCES[v]
        def fit():                                         # a choice it can't do: the nearest one it can
            if off("source", st["source"]): st["source"] = "glass" if can[st["device"]][1] & 2 else "feeder"
            if off("dpi", st["dpi"]):
                ok = [v for v in SCAN_DPIS if not off("dpi", v)] or [SCAN_DPIS[0]]
                st["dpi"] = max([v for v in ok if v <= st["dpi"]] or ok[:1])
            if chips: self.paint_choices(chips, st, off)
            if tick: tick["compact"].config(state="disabled" if st["tone"] == "bw" else "normal")   # (bw: already smallest)
        tick = {}
        def set_device():
            st["device"] = which.get(); pick.config(text=names[st["device"]] + "   \u25be"); fit()
        for dev, name, *_ in found: menu.add_radiobutton(label=name, value=dev, variable=which, command=set_device)
        pick.bind("<Button-1>", lambda e: menu.tk_popup(pick.winfo_rootx(), pick.winfo_rooty() + pick.winfo_height()))
        chips = {}
        def choose(key, value): st[key] = value; fit()
        for key, title, opts in (("source", "Source", (("glass", "Glass"), ("feeder", "Feeder"), ("duplex", "Feeder, both sides"))),
                                 ("paper", "Paper", tuple((n, n) for n in SCAN_PAPERS)),
                                 ("tone", "Colour", (("colour", "Colour"), ("grey", "Greyscale"), ("bw", "Black & white"))),
                                 ("dpi", "Resolution", tuple((v, f"{v} dpi" if v == SCAN_DPIS[-1] else str(v)) for v in SCAN_DPIS))):
            self.section(d, title)
            row = tk.Frame(d); row.pack(fill="x", padx=24)
            for v, t in opts:
                chips[key, v] = b = self.chip(row, t, lambda k=key, v=v: choose(k, v), width=0); b.config(padx=10)
        set_device()
        self.section(d, "Then")
        straighten, clean, read, compact = (tk.BooleanVar(d, value=False) for _ in range(4))   # (each scan: glass, nothing ticked)
        for name, var, text in (("straighten", straighten, "Straighten crooked pages (Deskew)"),
                                ("clean", clean, "Clean the background (paper white, specks removed)"),
                                ("read", read, "Read the text, so it can be found and copied (Read Text)"),
                                ("compact", compact, "Make the file much smaller (sharp text, photos at 150 dpi)")):
            tick[name] = tk.Checkbutton(d, text=text, variable=var, anchor="w"); tick[name].pack(fill="x", padx=24)
        fit()
        self.section(d, "Put the pages")
        where = tk.StringVar(d, value="new")
        here = self.current() if self.doc else 0
        places = (("new", "In a new PDF"),) + ((("after", f"In this PDF, after page {here + 1} (of {len(self.doc)})"),
                                                ("end", "At the end of this PDF")) if self.doc else ())
        for value, text in places:
            tk.Radiobutton(d, text=text, variable=where, value=value, anchor="w").pack(fill="x", padx=24)
        def place(got):                                    # the scanned pages into a PDF (Undo for each scan)
            n = len(got)
            if st["pos"] is None:                          # the first scan decides where they all go
                if where.get() != "new": st["pos"] = here + 1 if where.get() == "after" else len(self.doc)
                else:                                      # (beside the PDFs open; the next scans go into it)
                    self.add_document(time.strftime("Scan %Y-%m-%d %H%M.pdf"), data=got.tobytes(garbage=3, deflate=True))
                    st["pos"] = n; return self.goto(0)
            self.checkpoint(); self.doc.insert_pdf(got, start_at=st["pos"])
            reset_cache(); self.reset(); self.goto(st["pos"]); st["pos"] += n
        def in_background(label, job):                     # a long job, the window still answering: "label: Page 3 / 11..."
            out = {}
            def run():
                try: out["r"] = job(lambda text: out.update(text=text))
                except Exception as ex: out["err"] = ex
            t = threading.Thread(target=run, daemon=True); t.start(); st["busy"] = True
            while t.is_alive():
                note.config(text=label + (f": {out['text']}" if "text" in out else "\u2026"))
                self.update(); time.sleep(0.05)
            st["busy"] = False
            if "err" in out: raise out["err"]
            return out["r"]
        def go():
            save_setting("scan", {k: st[k] for k in ("device", "paper", "tone", "dpi")})
            for w in (go_b, close_b): w.config(state="disabled")
            note.config(text="Scanning\u2026", fg="#777"); d.config(cursor="watch")
            work, lines = in_background("Scanning", lambda progress: run_scan(device=st["device"], intent=1 if st["tone"] == "colour" else 2,
                                        source=SCAN_SOURCES[st["source"]], dpi=st["dpi"], **SCAN_PAPERS[st["paper"]]))
            files = [l[1] for l in lines if l[0] == "PAGE"]
            problem = next((l[1] for l in lines if l[0] == "ERROR"), None if files else "The scanner sent no page.")
            try:
                if files:
                    used = next((int(l[1]) for l in lines if l[0] == "DPI" and l[1].isdigit()), st["dpi"])
                    lang = read.get() and (load_settings().get("ocr_lang") or next(iter(ocr_languages()[1]), [None])[0])
                    steps = straighten.get(), clean.get(), compact.get(), lang   # (read here: the job doesn't touch the window)
                    place(in_background("Making the pages", lambda progress: scan_pages(files, used, st["tone"], *steps, progress)))
                    st["count"] += len(files)
            except Exception as ex:
                problem = f"The scanned pages could not be added: {ex}"
            finally:
                shutil.rmtree(work, ignore_errors=True)
                d.config(cursor="")
                for w in (go_b, close_b): w.config(state="normal")
            if st["count"]:
                go_b.config(text="Scan more"); close_b.config(text="Done")
                note.config(text=f"{st['count']} page{'s' if st['count'] != 1 else ''} scanned", fg="#777")
            else: note.config(text="")
            if problem: self.error("Scan", problem, parent=d)
        def done():
            if st["busy"]: return                          # (closing waits until the scan or the pages are done)
            d.destroy()
            if st["count"]: self.say(f"Scanned {st['count']} page{'s' if st['count'] != 1 else ''}")
        ft = self.footer(d)
        go_b = tk.Button(ft, text="Scan", width=10, command=go); go_b.primary = True; go_b.pack(side="right", padx=(8, 0))
        close_b = tk.Button(ft, text="Close", width=10, command=done); close_b.pack(side="right")
        note = tk.Label(ft, text="After each scan: Scan more or Done", fg="#777", bg=SOFT_BG); note.pack(side="left")
        d.protocol("WM_DELETE_WINDOW", done); d.bind("<Escape>", lambda e: done())
        d.show(go_b)

    def print_pdf(self):
        """File > Print (Ctrl+P): the settings on the left, on the right each page as it comes out on the paper
        (print_pages prints it)."""
        if not self.doc: return
        self.config(cursor="watch"); self.update_idletasks()
        try: names, default = printers()
        finally: self.config(cursor="")
        if not names: return self.info("Print", "No printer is set up on this computer.")
        doc, n, here, F, B = self.doc, len(self.doc), self.current(), self.ui_font, self.ui_bold
        saved, setups = load_settings().get("print", {}), self.print_setups
        st = {"printer": saved.get("printer") if saved.get("printer") in names else default or names[0], "at": 0, "info": None,
              "size": saved.get("size", "fit"), "orient": saved.get("orient", "auto"),
              "tone": saved.get("tone", "colour"), "duplex": saved.get("duplex", False), "bw": {}}
        d = Dialog(self); d.title("Print"); d.transient(self)
        body = tk.Frame(d); body.pack(fill="both")
        left = tk.Frame(body); left.pack(side="left", fill="y", pady=(4, 0))
        chosen, entry = (self.pages_choice(left, n, here, lambda: show(), first="all", verb="print") if n > 1
                         else ((lambda: [0]), None))
        # the printer: picked from a list; on Windows its own settings too
        self.section(left, "Printer")
        row = tk.Frame(left); row.pack(fill="x", padx=24)
        pick = tk.Label(row, anchor="w", bg="white", bd=0, highlightthickness=1, highlightbackground=BORDER, padx=8, pady=5,
                        cursor="hand2"); pick.no_theme = True; pick.pack(side="left", fill="x", expand=True)
        which = tk.StringVar(d, value=st["printer"])
        plain = lambda name: name if sys.platform == "win32" else name.replace("_", " ")   # (Mac: "Office_LaserJet")
        shown = lambda name: plain(name) + ("  (default)" if name == default else "")
        menu = tk.Menu(self, tearoff=0, font=F, bg="white", fg=TEXT, activebackground=HOVER_BG, activeforeground=DIALOG_COLOR)
        d.bind("<Destroy>", lambda e: e.widget is d and menu.destroy(), add="+")
        for name in names:
            menu.add_radiobutton(label=shown(name), value=name, variable=which,
                                 command=lambda: set_printer(which.get()))
        pick.bind("<Button-1>", lambda e: menu.tk_popup(pick.winfo_rootx(), pick.winfo_rooty() + pick.winfo_height()))
        if sys.platform == "win32":
            link = tk.Label(row, text="Settings\u2026", fg=DIALOG_COLOR, cursor="hand2"); link.pack(side="left", padx=(12, 0))
            link.bind("<Button-1>", lambda e: printer_window())
        about = tk.Label(left, text="", fg="#777", anchor="w"); about.pack(fill="x", padx=24, pady=(6, 0))
        self.section(left, "Copies")
        row = tk.Frame(left); row.pack(fill="x", padx=24)
        many = tk.StringVar(d, value="1")
        copies = tk.Spinbox(row, from_=1, to=999, width=4, justify="center", textvariable=many); copies.pack(side="left", ipady=2)
        collate = tk.BooleanVar(d, value=saved.get("collate", True))
        tk.Checkbutton(row, text="Collate (1, 2, 3 \u2026 1, 2, 3)", variable=collate).pack(side="left", padx=(14, 0))
        chips = {}
        def choose(key, value): st[key] = value; paint(); show()
        for key, title, opts in (("size", "Size", (("fit", "Fit"), ("actual", "Actual size"), ("shrink", "Shrink large pages"))),
                                 ("orient", "Orientation", (("auto", "Auto"), ("portrait", "Portrait"), ("landscape", "Landscape"))),
                                 ("tone", "Colour", (("colour", "Colour"), ("grey", "Greyscale"), ("bw", "Black & white"))),
                                 ("duplex", "Sides", ((False, "One side"), (True, "Both sides")))):
            self.section(left, title)
            row = tk.Frame(left); row.pack(fill="x", padx=24)
            for v, t in opts:
                chips[key, v] = b = self.chip(row, t, lambda k=key, v=v: choose(k, v), width=0); b.config(padx=10)
        def paint():                                       # (what the printer can't do: greyed out)
            self.paint_choices(chips, st, lambda k, v: (k, v) == ("tone", "colour") and not st["info"]["colour"] or
                                                       (k, v) == ("duplex", True) and not st["info"]["duplex"])
        # the page as it comes out on the paper
        right = tk.Frame(body, bg=SOFT_BG); right.no_theme = True
        right.pack(side="left", fill="both", expand=True, padx=(8, 24), pady=(22, 0))
        side = F.metrics("linespace") * 22
        cv = tk.Canvas(right, width=round(side * 0.78), height=side, bg=SOFT_BG, highlightthickness=0); cv.pack(padx=20, pady=(18, 4))
        nav = tk.Frame(right, bg=SOFT_BG); nav.no_theme = True; nav.pack(pady=(4, 6))
        arrows = []
        for t, step in (("\u2039", -1), (None, 0), ("\u203a", 1)):
            lb = tk.Label(nav, text=t or "", font=B if t else F, bg=SOFT_BG, fg=TEXT, padx=8, cursor="hand2" if t else "")
            lb.pack(side="left"); arrows.append(lb)
            if t: lb.bind("<Button-1>", lambda e, step=step: (st.update(at=st["at"] + step), show()))
        caption = tk.Label(right, text="", bg=SOFT_BG, fg="#777"); caption.pack(pady=(0, 14))
        def pages_now():
            got = chosen()
            return got if isinstance(got, list) else [here]
        def show():
            pages = pages_now()
            st["at"] = max(0, min(st["at"], len(pages) - 1)); k = pages[st["at"]]; page = doc[k]
            paper = turned(st["info"]) if print_landscape(page, st["orient"]) else st["info"]
            (w, h), W, H = paper["paper"], int(cv["width"]), int(cv["height"])
            sc = min((W - 8) / w, (H - 8) / h); ox, oy = (W - w * sc) / 2, (H - h * sc) / 2
            cv.delete("all")
            cv.create_rectangle(ox + 3, oy + 3, ox + w * sc + 3, oy + h * sc + 3, fill="#D8D4CF", outline="")
            cv.create_rectangle(ox, oy, ox + w * sc, oy + h * sc, fill="white", outline="#BBB")
            pw, ph = page.rect.width, page.rect.height
            x0, y0, x1, y1 = print_place(pw, ph, paper, st["size"]); s = (x1 - x0) / pw
            seen = max(x0, 0), max(y0, 0), min(x1, w), min(y1, h)          # (actual size: what is on the paper)
            if st["tone"] == "bw":                         # (black and white: as the Black & White tool makes it)
                if k not in st["bw"]:
                    st["bw"][k] = pymupdf.open("pdf", preview_copy(doc, k, None, s * sc * 2)[0])
                    convert_colours(st["bw"][k], [0], "bw")
                page = st["bw"][k][0]
            pix = page.get_pixmap(matrix=pymupdf.Matrix(s * sc, s * sc), alpha=False,
                                  colorspace=pymupdf.csRGB if st["tone"] == "colour" else pymupdf.csGRAY,
                                  clip=pymupdf.Rect((seen[0] - x0) / s, (seen[1] - y0) / s, (seen[2] - x0) / s, (seen[3] - y0) / s))
            cv.img = tk.PhotoImage(data=pix.tobytes("ppm"))
            cv.create_image(ox + seen[0] * sc, oy + seen[1] * sc, image=cv.img, anchor="nw")
            arrows[1].config(text=f"Page {k + 1} of {n}" if len(pages) == n else f"Page {k + 1}  ({st['at'] + 1} of {len(pages)})")
            arrows[0].config(fg=TEXT if st["at"] > 0 else "#CCC"); arrows[2].config(fg=TEXT if st["at"] < len(pages) - 1 else "#CCC")
            cut = seen != (x0, y0, x1, y1)
            caption.config(text=f"{paper_name(*paper['paper']) or 'This'} paper  \u00b7  " + (
                "fits the paper" if st["size"] == "fit" or st["size"] == "shrink" and s < 1 else
                "real size: part is cut off" if cut else "real size"))
            count()
        def count():                                       # the pages and copies, by the buttons
            got = chosen()
            try: c = int(copies.get())
            except ValueError: c = 0
            note.config(text="" if isinstance(got, str) else "Copies: 1 to 999" if not 1 <= c <= 999 else
                        f"{len(got)} page{'s' if len(got) != 1 else ''}  \u00b7  {c} cop{'ies' if c != 1 else 'y'}",
                        fg="#777" if 1 <= c <= 999 else ERROR)                # (wrong pages: said by the box)
        def set_printer(name):
            st["printer"], ok = name, True
            try:
                if sys.platform == "win32" and name not in setups: setups[name] = printer_setup(name)
                st["info"] = printer_info(name, setups.get(name))
            except OSError:
                ok, st["info"] = False, {"paper": (595, 842), "area": (18, 18, 577, 824), "colour": True, "duplex": True}
            info = st["info"]
            if st["tone"] == "colour" and not info["colour"]: st["tone"] = "grey"
            st["duplex"] &= info["duplex"]
            pick.config(text=shown(name) + "   \u25be")
            paper = paper_name(*info["paper"]) or "{:.0f} \u00d7 {:.0f} mm".format(*(v / 72 * 25.4 for v in info["paper"]))
            about.config(fg=ERROR if not ok else "#777", text="This printer can't be reached." if not ok else
                         f"{paper} paper" if sys.platform != "win32" else f"{paper} paper  \u00b7  " +
                         ("colour" if info["colour"] else "black & white only") + "  \u00b7  " +
                         ("prints both sides" if info["duplex"] else "one side only"))
            go_b.config(state="normal" if ok else "disabled"); paint(); show()
        def printer_window():                              # (Windows) the printer's own settings: tray, quality...
            name = st["printer"]
            try: got = printer_setup(name, setups.get(name), window=int(d.wm_frame(), 16))
            except OSError as ex: return self.error("Print", f"Could not open the printer's settings:\n{ex}", parent=d)
            if got:
                colour, st["duplex"] = setup_choices(got)
                if colour != (st["tone"] == "colour"): st["tone"] = "colour" if colour else "grey"
                setups[name] = got; set_printer(name)
        def go():
            got = chosen()
            try: c = int(copies.get())
            except ValueError: c = 0
            if isinstance(got, str): return entry.focus_set()
            if not 1 <= c <= 999 or str(go_b.cget("state")) == "disabled": return copies.focus_set()
            keep = {k: st[k] for k in ("size", "orient", "tone", "duplex")}
            save_setting("print", {"printer": st["printer"], "collate": collate.get(), **keep})
            d.destroy()
            self.config(cursor="watch")
            try:
                print_pages(doc, got, st["printer"], {**keep, "copies": c, "collate": collate.get(), "setup": setups.get(st["printer"])},
                            os.path.basename(self.path) if self.path else "PdfEdit", self.progress_to("Print"))
            except Exception as ex:
                self.config(cursor=""); self.status.config(text="Ready")
                return self.error("Print", f"Could not print:\n{ex}")
            self.config(cursor="")
            self.say(f"Sent {len(got)} page{'s' if len(got) != 1 else ''} to {plain(st['printer'])}")
        ft = self.footer(d)
        go_b = tk.Button(ft, text="Print", width=10, command=go); go_b.primary = True; go_b.pack(side="right", padx=(8, 0))
        tk.Button(ft, text="Cancel", width=10, command=d.destroy).pack(side="right")
        note = tk.Label(ft, text="", fg="#777", bg=SOFT_BG); note.pack(side="left")
        set_printer(st["printer"]); many.trace_add("write", lambda *a: count())
        d.bind("<Return>", lambda e: go())
        d.show(go_b)

    def size_when_saved(self, size):
        """Flatten, Shrink: show in the title the size the file will have once saved."""
        self.new_size = size; self.set_title()

    def show_info(self):
        """File > Document Properties: everything about the open PDF in a window that can be copied."""
        if not self.doc: return self.say("Open a PDF first")
        self.config(cursor="watch"); self.update_idletasks()
        try:
            info = pdf_info(self.doc, self.path, self.password, self.dirty, self.is_new)
        finally:
            self.config(cursor="")
        d = Dialog(self); d.title("Document Properties - " + os.path.basename(self.path)); d.transient(self)
        d.withdraw()                                       # fill it first, then show it in the middle of the screen
        bf = self.footer(d, side="bottom")
        sb = ttk.Scrollbar(d); sb.pack(side="right", fill="y")
        col = min(max((self.ui_font.measure(l) for _, rows in info for l, _ in rows if l), default=150) + 24,
                  self.ui_font.measure("0") * 34)          # label column: as wide as the longest label
        t = tk.Text(d, wrap="word", font=self.ui_font, padx=14, pady=10, relief="flat",
                    yscrollcommand=sb.set, tabs=(col,), spacing1=1, spacing3=1)
        t.pack(fill="both", expand=True); sb.config(command=t.yview)
        t.tag_config("head", font=self.ui_bold, spacing1=12, spacing3=4, foreground=DIALOG_COLOR)
        t.tag_config("label", foreground=MUTED); t.tag_config("row", lmargin2=col)
        t.tag_config("raw", font=self.ui_mono, lmargin1=0)
        plain = []
        for section, rows in info:
            t.insert("end", section + "\n", "head"); plain.append("\n" + section.upper())
            for label, value in rows:
                if section.endswith("(raw)"):
                    t.insert("end", value + "\n", "raw"); plain.append(value); continue
                t.insert("end", (label + "\t") if label else "\t", ("label", "row")); t.insert("end", str(value) + "\n", "row")
                plain.append(f"{label}: {value}" if label else str(value))
        t.config(state="disabled")
        def copy():
            self.clipboard_clear(); self.clipboard_append("\n".join(plain).strip()); self.say("Info copied to the clipboard")
        tk.Button(bf, text="Copy all", width=10, font=self.ui_font, command=copy).pack(side="left")
        b = tk.Button(bf, text="Close", width=10, font=self.ui_font, command=d.destroy); b.primary = True; b.pack(side="right")
        t.bind("<MouseWheel>", lambda e: t.yview_scroll(-3 * e.delta * WHEEL // 120, "units"))
        sh = screen_area(self)[3]
        center_on_screen(d, self, width=min(self.ui_font.measure("0") * 95, screen_area(self)[2] - 80),
                         height=min(round(900 * self.winfo_fpixels("1i") / 96), sh - 80))
        d.deiconify(); d.focus_set()

    def set_default(self):
        """File > Set As Default: register PdfEdit for PDF files, then open Windows Settings on PdfEdit's page,
        where Windows 11 asks the user to confirm with "Set default" (apps can't change the default themselves)."""
        if sys.platform != "win32":
            return self.info("Set As Default", "This works on Windows only.", parent=self)
        if is_default_pdf_app():
            refresh_registration()
            return self.info("Set As Default", "PdfEdit is already your default app for PDF files.", parent=self)
        try:
            register_pdf_app()
        except OSError as e:
            return self.error("Set As Default", f"Could not register PdfEdit with Windows:\n{e}", parent=self)
        self.info("Set As Default",
            "PdfEdit is now registered as a PDF app.\n\n"
            "Windows 11 only lets you choose the default app yourself, so Settings opens next on PdfEdit's page:\n\n"
            "    click  \u201cSet default\u201d  at the top (or click .pdf and choose PdfEdit).\n\n"
            "If you move the PdfEdit folder later, just start PdfEdit once from the new place.", parent=self)
        for uri in ("ms-settings:defaultapps?registeredAppUser=PdfEdit", "ms-settings:defaultapps"):
            try:
                os.startfile(uri); break
            except OSError:
                continue

    def shrink(self):
        """Shrink, one click (shrink_smart): as small as it can be while every page looks the same."""
        if not self.tool_ready(): return
        disk = os.path.getsize(self.path) if os.path.exists(self.path) else None
        self.checkpoint()
        self.config(cursor="watch")
        try: before, after, what = shrink_smart(self.doc, self.progress_to("Shrink"), self.password)
        except Exception as e:
            self.config(cursor=""); self.step(self.undo, self.redo, "Undo")
            return self.error("Shrink", f"Could not shrink this PDF:\n{e}", parent=self)
        self.config(cursor="")
        self.compact = True; reset_cache(); self.reset()
        self.say(f"Shrunk: {nice_size(disk or before)} \u2192 about {nice_size(after)}   ({what}).   Save to keep it, or Undo.")
        self._note_until = time.time() + 12; self.size_when_saved(after)

    def edit_panel(self, title, sub, i, build, run, apply, pic=None, pages=False, main="Apply", cancel="Cancel"):
        """Open a tool in the panel (wider while it is open), for one picture (pic, on page i) or for pages (pages:
        a Pages choice; the page in the middle of the view shows the change). build(body, changed) adds the tool's
        settings to body, calls changed() after each change and returns the widget for the keyboard. run(doc, k, x)
        makes the change on doc's page k (x: the picture's xref there); the page shown is a one-page copy with its
        pictures at screen size, so it is quick. apply(pages) makes it for real (pages: 0-based; [i] for one picture).
        Cancel, Esc, another tool, Undo or another document close it unchanged. run None: nothing to show (Find).
        cancel: the other button's text."""
        self.end_edit()
        n = len(self.doc)
        e = self.edit = types.SimpleNamespace(i=i, pic=pic, run=run, follow=pages, base=None, shown=None, compare=False,
                                              job=None, frame=tk.Frame(self.tools), on_pages=None, click=None)
        f = e.frame
        back = tk.Label(f, text="\u2039  Tools", fg=MUTED, cursor="hand2", anchor="w")
        back.pack(fill="x", padx=24, pady=(14, 0)); back.bind("<Button-1>", lambda ev: self.end_edit())
        tk.Label(f, text=title, font=self.ui_title, anchor="w").pack(fill="x", padx=24, pady=(10, 0))
        e.sub = tk.Label(f, text=sub, fg=MUTED, anchor="w", justify="left"); e.sub.pack(fill="x", padx=24, pady=(2, 0))
        def changed():                                     # the page again, a moment after the last change
            if e.job: self.after_cancel(e.job)
            e.job = self.after(120, self.edit_preview)
        body = tk.Frame(f); body.pack(fill="x")
        e.pages, entry = (lambda: [e.i]), None             # the pages chosen (0-based), or what is wrong with them
        if pages and n > 1:                                # Pages: this page, all, or the pages typed
            pg = tk.Frame(f); pg.pack(fill="x")
            e.pages, entry = self.pages_choice(pg, n, e.i, lambda: e.on_pages and e.on_pages())
        if run:
            hold = tk.Label(f, text="  Hold to compare with the original", fg=MUTED, anchor="w", compound="left",
                            cursor="hand2", image=self.icon_image("original", MUTED))
            hold.pack(fill="x", padx=24, pady=(18, 0))
            def compare(on): e.compare = on; self.imgs.pop(e.i, None); self.show()
            hold.bind("<ButtonPress-1>", lambda ev: compare(True)); hold.bind("<ButtonRelease-1>", lambda ev: compare(False))
        def ok():                                          # (also Enter)
            chosen_pages = e.pages()
            if isinstance(chosen_pages, str): return entry.focus_set()
            if str(b.cget("state")) != "disabled": self.end_edit(); apply(chosen_pages)
        e.ok = ok
        bf = tk.Frame(f); bf.pack(side="bottom", fill="x", padx=24, pady=20)      # Cancel, then the main button
        bf.columnconfigure((0, 1), weight=1, uniform="b")                          # (beside the page: nearest the mouse)
        tk.Button(bf, text=cancel, command=self.end_edit).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        b = e.main = tk.Button(bf, text=main, command=ok); b.primary = True; b.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        focus = build(body, changed)
        self.tools_inner.place_forget(); f.place(x=0, y=0, relwidth=1, relheight=1)
        self.place_tools(); self.update_idletasks()
        self.place_hint()
        wrap = self.tools_w - 48
        for w in (f, *self.descendants(f)):                # notes wrap to the panel's width (beside a tick box: less)
            if w.winfo_class() in ("Label", "Checkbutton") and w.cget("justify") == "left":
                w.config(wraplength=wrap - (self.ui_font.metrics("linespace") * 2 if w.winfo_class() == "Checkbutton" else 0))
        self._theme(f, PANEL_BG)
        self.relayout(); self.edit_preview()
        (focus or b).focus_set()

    def pages_choice(self, parent, n, i, changed=None, first="this", verb="change"):
        """The Pages section in parent: this page (i), all pages, or the pages typed (first: the one chosen at first).
        changed() hears each change. Returns chosen() (the pages, 0-based, or what is wrong with them; chosen.ranges():
        each part typed as its own list of pages) and the box the pages are typed in."""
        self.section(parent, "Pages")
        which, typed = tk.StringVar(parent, value=first), tk.StringVar(parent)
        def pages_changed(*a):
            got = chosen()
            hint.config(text=got[0].upper() + got[1:] if isinstance(got, str) else "e.g. 1-3, 7",
                        fg=ERROR if isinstance(got, str) else "#777")
            if changed: changed()
        choices = (("this", "This page"), ("all", f"All pages ({n})"))
        for value, text in choices if first == "this" else choices[::-1]:
            tk.Radiobutton(parent, text=text, variable=which, value=value, anchor="w",
                           command=pages_changed).pack(fill="x", padx=24, pady=(0, 4))
        row = tk.Frame(parent); row.pack(fill="x", padx=24)
        tk.Radiobutton(row, text="Pages", variable=which, value="some",
                       command=lambda: (entry.focus_set(), pages_changed())).pack(side="left")
        entry = tk.Entry(row, textvariable=typed, width=12); entry.pack(side="left", padx=(8, 0), ipady=1)
        hint = tk.Label(row, text="e.g. 1-3, 7", fg="#777"); hint.pack(side="left", padx=(8, 0))
        typed.trace_add("write", lambda *a: (which.set("some"), pages_changed()))
        def chosen():
            if which.get() == "this": return [i]
            if which.get() == "all": return list(range(n))
            try: return [p - 1 for p in parse_pages(typed.get(), n, allow_all=True, verb=verb)]
            except ValueError as ex: return str(ex)
        def ranges():                                      # (Export) each part typed on its own: [[0, 1, 2], [4]]
            got = chosen()
            if isinstance(got, str) or which.get() != "some": return got if isinstance(got, str) else [got]
            return [[p - 1 for p in parse_pages(part, n, allow_all=True, verb=verb)]
                    for part in re.split(r"[,;]", typed.get()) if part.strip()]
        chosen.ranges = ranges
        return chosen, entry

    def descendants(self, w):
        for c in w.winfo_children(): yield c; yield from self.descendants(c)

    def icon_image(self, name, colour):
        """A tool icon (text height) as a Tk image, kept."""
        return icon_photo(name, max(16, round(self.ui_font.metrics("linespace") * 0.95)), colour)

    def edit_slider(self, parent, value, marks, command, **kw):
        """A Slider as wide as the open panel allows."""
        F, B = self.ui_font, self.ui_bold
        room = B.measure(kw.get("wide") or "+180" + kw.get("unit", "")) + round(8 * max(1.0, F.metrics("linespace") / 17)) + 4
        s = Slider(parent, F, B, value, marks, command, chars=(self.tools_width() - 48 - room) / F.measure("0"), **kw)
        s.pack(anchor="w", padx=24); return s

    def end_edit(self):
        """Close the tool open in the panel (nothing changes): the tool list again, the page as it is."""
        if self.organizer: self.organizer.close()         # (Organize too: a tool, Undo or another document)
        e = getattr(self, "edit", None)
        if not e: return
        self.edit = None
        if e.job: self.after_cancel(e.job)
        e.frame.destroy(); self.cv.delete("editframe"); self.cv.delete("found")
        self.tools_inner.place(x=0, y=self.tools_scroll, relwidth=1)
        self.place_tools(); self.update_idletasks()
        self.place_hint()
        self.imgs.pop(e.i, None); self.relayout()

    def page_shown(self, i):
        """Page i as it shows: with the change of the tool open in the panel (unless Hold to compare is held)."""
        e = self.edit
        return e.shown[0] if e and e.shown and e.i == i and not e.compare else self.doc[i]

    def edit_follow(self):
        """(After each redraw) a page tool follows the page in the middle of the view; a sharper copy of the page
        once zoomed in further; one picture keeps its dashed frame."""
        e = self.edit
        if e.follow and self.current() != e.i:
            self.imgs.pop(e.i, None); e.i, e.base = self.current(), None
            self.after_idle(self.edit_preview)
            if e.on_pages: e.on_pages()
        elif e.base and self.zoom > e.base[2] * 1.01 and not e.job:
            e.base = None; e.job = self.after(120, self.edit_preview)
        self.cv.delete("editframe")
        if e.pic:
            q = self.item_quad(e.i, e.pic)
            self.cv.create_polygon(*[v for pt in q for v in pt], outline=FRAME_BLUE, fill="", width=2, dash=(6, 3),
                                   tags="editframe")

    def edit_preview(self):
        """Show the open tool's change on its page: made on a one-page copy (its pictures at screen size)."""
        e = self.edit
        if not e or not e.run: return
        e.job = None
        if e.follow: e.sub.config(text=f"Page {e.i + 1}")
        if not e.base: e.base = preview_copy(self.doc, e.i, e.pic and e.pic["xref"], self.zoom)
        self.config(cursor="watch"); self.update_idletasks()
        try:
            doc = pymupdf.open("pdf", e.base[0])
            e.run(doc, 0, e.base[1])
            e.shown = doc
        except Exception:
            e.shown = None                                 # (the page as it is)
        finally:
            self.config(cursor="")
        self.imgs.pop(e.i, None); self.show()

    PICTURE_DONE = {"Auto Enhance": "Picture enhanced.", "Greyscale": "Picture changed to shades of grey.",
                    "Black & White": "Picture changed to black and white."}

    def picture_tool(self, kind, i=None, pic=None):
        """Auto Enhance, Contrast, Brightness, Greyscale or Black & White: on one picture (pic on page i, from its
        right-click menu), on the scans of the pages chosen (a scan right-clicked) or on whole pages (Greyscale,
        Black & White in the tool panel: text and drawings too). Contrast and Brightness, and the pages choice of a
        longer document, open in the panel with the change shown on the page; with nothing to set, done at once."""
        if not self.tool_ready(): return
        doc, tones = self.doc, kind in ("Contrast", "Brightness")
        scans = bool(pic) and covers_page(doc[i], pic)
        if scans: pic = None                               # (a scan: this page, all or the pages typed, scans only)
        def only(d, pages): return [p for p in pages if image_dpi(d[p])[1]] if scans else pages
        if pic:
            if not picture_pixels(doc, pic["xref"]): return self.info(kind, "This picture can't be changed (it is a mask).")
            sub = self.picture_sub(i, pic)
        else:
            i = i if scans else self.current(); sub = f"Page {i + 1}"
        ctl = {}
        def setting(): return (ctl["amount"].value, ctl["auto"].get()) if tones else None
        def run(d, k, x):
            if pic: self.picture_change(kind, setting())(d, k, x)
            else: self.pages_change(kind, setting())(d, only(d, [k]), lambda text: None)
        def build(body, changed):
            what = "the picture" if pic else "the scans"
            text = {"Auto Enhance": f"PdfEdit improves {what} by itself, like Photoshop's Auto: uneven light is evened "
                                    "out, a colour cast is taken out, then the contrast and brightness are set.",
                    "Greyscale": "The picture's colours become shades of grey." if pic else
                                 "The scans' colours become shades of grey." if scans else
                                 "Colours turn into shades of grey: text, drawings and pictures.",
                    "Black & White": "Dark parts become black and the paper white: best for scanned text, stamps and "
                                     "signatures." if pic or scans else "Text and lines turn pure black, pictures black and white, "
                                     "like a crisp photocopy."}
            if not tones:
                tk.Label(body, text=text[kind], anchor="w", justify="left").pack(fill="x", padx=24, pady=(16, 0))
                tk.Label(body, text="The page shows the result. Hold the button below to see it as it was.", fg="#777",
                         anchor="w", justify="left").pack(fill="x", padx=24, pady=(8, 0))
                return None
            auto = ctl["auto"] = tk.BooleanVar(body, value=True)
            def auto_changed():                            # Auto: the app decides, the slider is greyed out
                amount.on = not auto.get(); amount.draw(); changed()
            self.section(body, kind)
            amount = ctl["amount"] = self.edit_slider(body, 0, self.TONE_MARKS[kind], changed, lo=-100, hi=100, origin=0)
            amount.bind("<Button-1>", lambda ev: auto.get() and (auto.set(False), auto_changed(), amount.drag(ev)), add="+")
            tk.Checkbutton(body, text={"Contrast": "Auto: the full range, from black ink to white paper",
                                       "Brightness": "Auto: white paper, and a dark picture lifted"}[kind],
                           variable=auto, anchor="w", justify="left", command=auto_changed).pack(fill="x", padx=24, pady=(10, 0))
            tk.Label(body, text="With Auto ticked the app decides; move the slider to set it yourself.", fg="#777",
                     anchor="w", justify="left").pack(fill="x", padx=24, pady=(4, 0))
            def reset(): amount.value = 0; auto.set(True); auto_changed()
            self.reset_link(body, reset)
            amount.on = False; amount.draw()
            return amount
        def apply(pages):
            change = self.picture_change(kind, setting()) if pic else self.pages_change(kind, setting())
            if pic:
                return self.change_one_picture(i, kind, self.PICTURE_DONE.get(kind, f"{kind} of the picture changed."),
                                               lambda: change(self.doc, i, pic["xref"]))
            def job(doc, pages, progress):                 # (-> the pages left alone: also those without a scan)
                got = only(doc, pages)
                return sorted(set(pages) - set(got) | set(change(doc, got, progress)))
            self.run_on_pages(kind, "Could not convert" if kind in ("Greyscale", "Black & White") else
                              "Could not enhance the pictures" if kind == "Auto Enhance" else f"Could not change the {kind.lower()}",
                              job, pages, "no scan.",
                              {"Greyscale": "converted to greyscale", "Black & White": "converted to black and white",
                               "Auto Enhance": "enhanced"}.get(kind, f"{kind.lower()} changed"))
        if not tones and (pic or len(doc) == 1): return apply([i])   # (nothing to set or choose: done at once, Undo)
        self.edit_panel(kind, sub, i, build, run, apply, pic=pic, pages=not pic)

    def run_on_pages(self, title, fail, job, pages, nothing, what):
        """A page tool on the open document: job(doc, pages, progress) -> the pages it left alone; then Undo, the
        view kept, and a message: where and what was done, or that nothing could be (these pages have ... nothing)."""
        got = self.page_job(title, fail, lambda progress: job(self.doc, pages, progress))
        if not got: return
        skipped, snap, was_dirty = got
        done = [p for p in pages if p not in skipped]
        if not done:
            self.dirty = was_dirty
            return self.say(("This page has " if len(pages) == 1 else "These pages have ") + nothing)
        self.checkpoint(snap); self.reset_keep_view()
        n = len(self.doc)
        where = f"all {n} pages" if len(done) == n and n > 1 else describe_pages([p + 1 for p in done])
        msg = f"{where[0].upper() + where[1:]}: {what}."
        if skipped: msg += (f"  ({describe_pages([p + 1 for p in skipped]).capitalize()} left as "
                            + ("it was.)" if len(skipped) == 1 else "they were.)"))
        self.say(msg + "   (Undo to bring it back)"); self._note_until = time.time() + 10

    def picture_change(self, kind, setting):
        """change(doc, k, xref) for one picture on page k of doc: True if it changed."""
        if kind == "Black & White":
            def bw(doc, k, xref):
                plan = picture_plan(doc, doc[k], xref)
                if plan: _bw_image(doc, *plan)
                return True
            return bw
        change, quality = ((lambda p, dpi: p.convert("L")), 92) if kind == "Greyscale" else (self.tone_change(kind, setting), 88)
        return lambda doc, k, xref: change_picture(doc, doc[k], xref, change, quality)

    def pages_change(self, kind, setting):
        """change(doc, pages, progress) for pages of doc (0-based): the pages without a picture to change."""
        if kind in ("Greyscale", "Black & White"):
            return lambda doc, pages, progress: convert_colours(doc, pages, "gray" if kind == "Greyscale" else "bw", progress) or []
        return lambda doc, pages, progress: change_page_pictures(doc, pages, CONTRAST_MIN, self.tone_change(kind, setting),
                                                                 88, progress)

    def remove_background(self, i, pic):
        """Remove Background (right-click on a picture), in the panel: the see-through parts show the page behind
        them; the strength, soft edges and inside closed shapes; a click on the picture picks the background colour."""
        if not self.tool_ready(): return
        if not picture_pixels(self.doc, pic["xref"]):
            return self.info("Remove Background", "This picture can't be changed (it is a mask).")
        PICK_NOTE = "Click the background of the picture on the page to choose what to remove."
        ctl = {"pick": None}
        def setting(): return ctl["strength"].value, ctl["soft"].get(), ctl["inside"].get(), ctl["pick"]
        def build(body, changed):
            hint = tk.Label(body, text=PICK_NOTE, fg="#857F80", anchor="w", justify="left")
            hint.pack(fill="x", padx=24, pady=(12, 0))
            self.section(body, "Strength")
            strength = ctl["strength"] = self.edit_slider(body, 45, ((0, "Gentle"), (50, "Medium"), (100, "Strong")),
                                                          changed, lo=0)
            tk.Label(body, text="Stronger removes more: paper shadows and faint marks first, then lighter parts of the "
                     "picture itself.", fg="#777", anchor="w", justify="left").pack(fill="x", padx=24, pady=(2, 0))
            soft, inside = ctl["soft"], ctl["inside"] = tk.BooleanVar(body, value=True), tk.BooleanVar(body, value=True)
            for k, (var, text) in enumerate(((soft, "Soft edges (smooth, like the original ink)"),
                                             (inside, "Also inside closed shapes (the middle of letters like o, a, e)"))):
                tk.Checkbutton(body, text=text, variable=var, anchor="w", justify="left",
                               command=changed).pack(fill="x", padx=24, pady=(14 if k == 0 else 4, 0))
            tk.Label(body, text="See-through parts show the page behind them.", fg="#777", anchor="w",
                     justify="left").pack(fill="x", padx=24, pady=(10, 0))
            def click(cx, cy):                             # on the picture: its colour there is the background
                if not point_in(self.item_quad(i, pic), cx, cy): return False
                x, y = (cx - self.lefts[i]) / self.zoom, (cy - self.tops[i]) / self.zoom
                pix = self.doc[i].get_pixmap(clip=pymupdf.Rect(x, y, x + 1, y + 1), alpha=False)
                ctl["pick"] = tuple(pix.pixel(0, 0)); hint.config(text="Background colour picked \u2014 Reset goes back to the paper")
                changed(); return True
            self.edit.click = click
            def reset():
                ctl["pick"] = None; hint.config(text=PICK_NOTE); soft.set(True); inside.set(True)
                strength.value = 45; strength.draw(); changed()
            self.reset_link(body, reset)
            return strength
        self.edit_panel("Remove Background", self.picture_sub(i, pic), i, build,
                        lambda d, k, x: remove_picture_background(d, k, dict(pic, xref=x), *setting()),
                        lambda pages: self.change_one_picture(i, "Remove Background", "Background removed: those parts of "
                                                              "the picture are now see-through.", lambda: remove_picture_background(
                                                                  self.doc, i, pic, *setting())),
                        pic=pic, main="Remove Background")

    COLOUR_MARKS = ((-180, "Cyan"), (-120, "Blue"), (-60, "Purple"), (0, "Red"), (60, "Yellow"), (120, "Green"), (180, "Cyan"))

    def hue(self, i, pic):
        """Hue (right-click on a picture), in the panel: turn its colours round the colour wheel, or (Colorize, always
        for black-and-white and grey pictures) give it one colour: its lines red, blue, green..."""
        if not self.tool_ready(): return
        got = picture_pixels(self.doc, pic["xref"])
        if not got: return self.info("Hue", "This picture can't be changed (it is a mask).")
        im = got[0]; grey = im.mode in ("1", "L") or not im.convert("HSV").split()[1].getextrema()[1] > 12
        ctl = {}
        def change(d, k, x):
            turn, tint = ctl["turn"].value, ctl["tint"].get()
            return change_picture(d, d[k], x, lambda p, dpi: colorize(p, turn) if tint else hue_shift(p.convert("RGB"), turn), 92)
        def build(body, changed):
            tint = ctl["tint"] = tk.BooleanVar(body, value=grey)
            self.section(body, "Hue")
            turn = ctl["turn"] = self.edit_slider(body, 0, self.COLOUR_MARKS, changed, lo=-180, hi=180, origin=0, unit="\u00b0")
            if not grey:                                   # (black and white / grey: colouring is the only way)
                tk.Checkbutton(body, text="Colorize: the whole picture in one colour",
                               variable=tint, anchor="w", justify="left", command=changed).pack(fill="x", padx=24, pady=(10, 0))
            tk.Label(body, text="Black-and-white and grey pictures have no colours to turn: Colorize gives their lines a "
                     "colour, the paper stays white." if grey else "The colours turn round the colour wheel; the name is "
                     "what red becomes (Green: red turns green, green blue, blue red). Greys, black and white stay as they are.",
                     fg="#777", anchor="w", justify="left").pack(fill="x", padx=24, pady=(4, 0))
            def reset(): turn.value = 0; turn.draw(); tint.set(grey); changed()
            self.reset_link(body, reset)
            return turn
        self.edit_panel("Hue", self.picture_sub(i, pic), i, build, change,
                        lambda pages: self.change_one_picture(i, "Hue", "Colours of the picture changed.",
                                                              lambda: change(self.doc, i, pic["xref"])), pic=pic)

    def picture_sub(self, i, pic):
        """The line under a tool's name in the panel for one picture: where it is and its size."""
        return f"Picture on page {i + 1}  \u00b7  {self.doc.xref_get_key(pic['xref'], 'Width')[1]} \u00d7 " \
               f"{self.doc.xref_get_key(pic['xref'], 'Height')[1]} px"

    def reset_link(self, parent, reset):
        r = tk.Label(parent, text="Reset", fg=DIALOG_COLOR, cursor="hand2", anchor="w")
        r.pack(fill="x", padx=24, pady=(10, 0)); r.bind("<Button-1>", lambda ev: reset())

    def change_one_picture(self, i, title, done, change):
        """Run change() on page i (for Undo), redraw it and say done; on failure undo it and say why."""
        self.checkpoint()
        self.config(cursor="watch"); self.update_idletasks()
        try:
            if change() is False: raise ValueError("this picture can't be changed (it is a mask)")
        except Exception as ex:
            if self.undo: self.undo.pop()
            self.config(cursor="")
            return self.error(title, f"Could not change the picture:\n{ex}")
        self.config(cursor=""); self.page_changed(i)
        self.say(done + "   (Undo to bring it back)"); self._note_until = time.time() + 10

    def ask_pages(self, title, question, action, note, allow_all=False, verb="delete", plain="OK"):
        """The pages window (style B), used by Delete, Greyscale / Black & White, Remove Watermark and others:
        a plain question, one box (current page filled in and selected), an "All pages" button where every page
        may be chosen, one line on what to type, one line on what happens, and a button that says exactly
        what it will do ("Convert 5 pages"). action(count, every, pages) -> the button text.
        Returns the chosen page numbers (1-based) or None."""
        n, cur = len(self.doc), self.current() + 1
        d = Dialog(self); d.title(title); d.transient(self); d.resizable(False, False)
        tk.Label(d, text=question, font=self.ui_title, anchor="w").pack(fill="x", padx=20, pady=(16, 10))
        row = tk.Frame(d); row.pack(fill="x", padx=20)
        v = tk.StringVar(d, value=str(cur))
        en = tk.Entry(row, textvariable=v, width=20, font=self.ui_title); en.pack(side="left", ipady=2)
        if allow_all:
            tk.Button(row, text="All pages", font=self.ui_font, relief="groove", padx=8,
                      command=lambda: (v.set(f"1-{n}"), en.focus_set(), en.icursor("end"))).pack(side="left", padx=8)
        wrap = self.ui_font.measure("0") * 56
        HINT = "Type a page (3), a range (3-7) or a list (1, 4, 7-9)."
        hint = tk.Label(d, text=HINT, font=self.ui_font, fg="#777", anchor="w", justify="left", wraplength=wrap)
        hint.pack(fill="x", padx=20, pady=(6, 0))                       # (a wrong entry is explained here, in red)
        tk.Label(d, text=note, font=self.ui_font, fg="#555", anchor="w", justify="left",
                 wraplength=wrap).pack(fill="x", padx=20, pady=(8, 0))
        bf = self.footer(d, gap=14)
        res = [None]
        def check(*_):
            try:
                pages = parse_pages(v.get(), n, allow_all, verb)
            except ValueError as e:
                hint.config(text=str(e)[0].upper() + str(e)[1:] + ".", fg=ERROR)
                ok_btn.config(state="disabled", text=plain); return None
            hint.config(text=HINT, fg="#777")
            ok_btn.config(state="normal", text=action(len(pages), len(pages) == n, pages)); return pages
        def ok(e=None):
            pages = check()
            if pages: res[0] = pages; d.destroy()
        tk.Button(bf, text="Cancel", width=10, font=self.ui_font, command=d.destroy).pack(side="right", padx=(8, 0))
        ok_btn = tk.Button(bf, font=self.ui_bold, padx=12, command=ok); ok_btn.primary = True; ok_btn.pack(side="right")
        v.trace_add("write", check); check()
        d.bind("<Return>", ok)
        d.show(en)
        return res[0]

    def export_pages(self):
        """Export: pages to new PDF files (this one stays as it is; unsaved changes included): all in one PDF, one PDF
        for each range typed, or one PDF for each page; protection and metadata as this PDF has them."""
        if not self.tool_ready(): return
        n, base = len(self.doc), os.path.splitext(os.path.basename(self.path))[0]
        d = Dialog(self); d.title("Export pages"); d.transient(self)
        tk.Label(d, text="Export pages to new PDF files", font=self.ui_title, anchor="w").pack(fill="x", padx=24, pady=(20, 2))
        tk.Label(d, text="This PDF stays as it is. Unsaved changes are included.", fg="#555", anchor="w").pack(fill="x", padx=24)
        chosen, entry = self.pages_choice(d, n, self.current(), lambda: show(), first="all" if n > 1 else "this", verb="export")
        self.section(d, "Save as")
        how, notes = tk.StringVar(d, value=load_settings().get("export", "one")), {}
        for value, text in (("one", "One PDF"), ("range", "One PDF per range"), ("page", "One PDF per page")):
            tk.Radiobutton(d, text=text, variable=how, value=value, anchor="w", command=lambda: show()).pack(fill="x", padx=24)
            notes[value] = tk.Label(d, text="", fg="#777", anchor="w"); notes[value].pack(fill="x", padx=(52, 24), pady=(0, 8))
        name = lambda pages: f"{base} p{page_runs([p + 1 for p in pages], '-')}.pdf"
        def files():                                       # [(file name, pages)] for the choice, or what is wrong
            got = chosen.ranges()
            if isinstance(got, str): return got
            pages = [p for part in got for p in part]
            groups = {"one": [sorted(set(pages))], "range": got, "page": [[p] for p in sorted(set(pages))]}
            return {k: [(name(g), g) for g in v] for k, v in groups.items()}
        def show():
            got = files()
            for k, lb in notes.items():
                if isinstance(got, str): lb.config(text=""); continue
                f = got[k]
                lb.config(text=f[0][0] if len(f) == 1 else f"{len(f)} files: {f[0][0]}, " +
                          ("" if len(f) == 2 else "\u2026 ") + f[-1][0][len(base) + 1:])
            if isinstance(got, str): return count.config(text="")
            f = got[how.get()]
            k = len({p for _, g in f for p in g})
            count.config(text=f"{k} page{'s' if k != 1 else ''}  \u00b7  " +
                              ("1 file" if len(f) == 1 else f"{len(f)} files, in a folder you choose next"))
        def ok(e=None):
            got = files()
            if isinstance(got, str): return entry.focus_set()
            save_setting("export", how.get()); res[0] = got[how.get()]; d.destroy()
        res = [None]
        ft = self.footer(d)
        b = tk.Button(ft, text="Export\u2026", width=10, command=ok); b.primary = True; b.pack(side="right", padx=(8, 0))
        tk.Button(ft, text="Cancel", width=10, command=d.destroy).pack(side="right")
        count = tk.Label(ft, text="", fg="#777", bg=SOFT_BG); count.pack(side="left")
        show(); d.bind("<Return>", ok); d.show(b)
        if not res[0]: return
        folder = os.path.dirname(os.path.abspath(self.path))
        if len(res[0]) == 1:                               # one file: its name (Windows asks before replacing one)
            p = filedialog.asksaveasfilename(parent=self, defaultextension=".pdf", filetypes=[("PDF", "*.pdf")],
                                             initialdir=folder, initialfile=res[0][0][0], title="Export pages")
            if not p: return
            jobs = [(p, res[0][0][1])]
        else:                                              # several: a folder
            folder = filedialog.askdirectory(parent=self, initialdir=folder, title="Export pages: choose a folder")
            if not folder: return
            jobs = [(os.path.join(folder, f), g) for f, g in res[0]]
            there = [os.path.basename(p) for p, _ in jobs if os.path.exists(p)]
            if there and not self.ask_yes_no("Export pages", f"{len(there)} of these files {'is' if len(there) == 1 else 'are'} already in this folder "
                                             f"({there[0]}{', \u2026' if len(there) > 1 else ''}).\n\nReplace them?"):
                return
        self.config(cursor="watch"); progress = self.progress_to("Export")
        try:
            data = self.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_KEEP, no_new_id=True)
            for k, (p, pages) in enumerate(jobs, 1):
                progress(f"file {k} of {len(jobs)}\u2026")
                part = pymupdf.open("pdf", data)
                if part.needs_pass: part.authenticate(self.password or "")
                part.select(pages); save_pdf(part, p, self.password, self.compact, self.limits)
        except Exception as ex:
            self.config(cursor=""); self.status.config(text="Ready")
            return self.error("Export pages", f"Could not export the pages:\n{ex}")
        self.config(cursor="")
        self.say(f"Exported {describe_pages(sorted({q + 1 for _, g in jobs for q in g}))} to " +
                 (os.path.basename(jobs[0][0]) if len(jobs) == 1 else f"{len(jobs)} files in {os.path.basename(folder) or folder}"))

    def organize(self):
        """Organize: the pages in a grid over the page view (Organizer); Done changes the PDF, in one Undo step."""
        if not self.tool_ready(): return
        self.show_hint("Organize", "Drag a page to move it \u00b7 " + keys("Ctrl") + " + mouse wheel to zoom",
                       ok=("Done", self.organize_done))
        self.organizer = Organizer(self)

    def organize_done(self):
        """Done in Organize: the pages in their new order and turns, the deleted ones gone (only how each page is
        shown turns: no quality is lost)."""
        order = self.organizer.order; self.organizer.close()
        if order == [[i, 0] for i in range(len(self.doc))]: return self.say("Organize: nothing changed")
        gone = len(self.doc) - len(order)
        self.checkpoint()
        self.doc.select([i for i, _ in order])
        for k, (_, turn) in enumerate(order):
            if turn: page = self.doc[k]; page.set_rotation((page.rotation + 90 * turn) % 360)
        reset_cache(); self.reset(); self.after_idle(lambda: self.goto(0))
        self.say("Pages organized" + (f", {gone} deleted" if gone else "") + ".   (Undo to go back)")

    def delete_pages(self):
        """Delete: one box for the pages (current page filled in), a live summary, Delete or Cancel."""
        if not self.tool_ready(): return
        n = len(self.doc)
        if n == 1: return self.info("Delete pages", "This PDF has only one page: a PDF needs at least one page.")
        def action(k, every, pages):
            return f"Delete page {pages[0]}" if k == 1 else f"Delete {k} pages"
        pages = self.ask_pages("Delete pages", "Which pages do you want to delete?", action,
                               "The pages are removed from the PDF. You can Undo until you save.", plain="Delete")
        if not pages: return
        self.checkpoint()
        self.doc.delete_pages([p - 1 for p in pages])
        reset_cache(); self.reset()
        self.after_idle(lambda: self.goto(min(pages[0] - 1, len(self.doc) - 1)))
        self.say(f"Deleted {describe_pages(pages)}. {len(self.doc)} pages left.   (Undo to bring them back)")

    def clean_background(self, i=None):
        """Clean Background (from the tool panel, or a scan's right-click menu on page i): scanned pages get pure
        white paper without specks; in the panel (the page shows it first; this page, all pages or the pages typed),
        or at once for a one-page PDF."""
        if not self.tool_ready(): return
        def build(body, changed):
            tk.Label(body, text="For scanned pages: yellowish or grey paper becomes pure white and dots and specks go. "
                     "Text, lines, stamps and colours stay.", anchor="w", justify="left").pack(fill="x", padx=24, pady=(16, 0))
            tk.Label(body, text="The page shows the result. Hold the button below to see it as it was.", fg="#777",
                     anchor="w", justify="left").pack(fill="x", padx=24, pady=(8, 0))
        i = self.current() if i is None else i
        def apply(pages): self.run_on_pages("Clean Background", "Could not clean the background", clean_background, pages,
                                            "no scanned background: nothing to clean.", "cleaned: white background, specks removed")
        if len(self.doc) == 1: return apply([i])              # (no pages to choose: done at once, Undo)
        self.edit_panel("Clean Background", f"Page {i + 1}", i, build,
                        lambda d, k, x: clean_background(d, [k], lambda text: None), apply, pages=True, main="Clean")

    BLEND_NOTES = {"High": "Each page becomes one picture as sharp as its stamps and signatures, barely softened, "
                           "so they look part of the page. Text can no longer be selected (as Flatten).",
                   "Medium": "As High, a little softer, like a good scan.",
                   "Low": "Coarser and softer, like a photocopy.",
                   "Very low": "Rough and grainy, like a fax or a copy of a copy."}

    def blend(self):
        """Blend, in the panel: each page one picture matched to its stamps and signatures, at the level chosen; the
        page shows it first; this page, all or those typed."""
        if not self.tool_ready(): return
        st = {"level": "High"}
        def build(body, changed):
            row = tk.Frame(body); row.pack(fill="x", padx=24, pady=(16, 0))
            chips = {}
            def pick(level): st["level"] = level; paint(); changed()
            def paint():
                for level, b in chips.items(): self.paint_chip(b, st["level"] == level)
                note.config(text=self.BLEND_NOTES[st["level"]])
            for level in BLEND_LEVELS: chips[level] = self.chip(row, level, lambda level=level: pick(level), width=0)
            note = tk.Label(body, anchor="w", justify="left"); note.pack(fill="x", padx=24, pady=(14, 0))
            paint()
        i = self.current()
        self.edit_panel("Blend", f"Page {i + 1}", i, build,
                        lambda d, k, x: blend_pages(d, [k], st["level"], picture_dpi(self.doc, [self.edit.i])),
                        lambda pages: self.run_on_pages("Blend", "Could not blend",
                                                        lambda doc, pg, progress: blend_pages(doc, pg, st["level"], progress=progress),
                                                        pages, "", f"blended ({st['level']})"),
                        pages=True, main="Blend")

    TONE_MARKS = {"Contrast": ((-100, "Less"), (0, "As it is"), (100, "More")),
                  "Brightness": ((-100, "Darker"), (0, "As it is"), (100, "Lighter"))}

    def tone_change(self, kind, res):
        """change(picture, dpi) for Auto Enhance, or Contrast / Brightness as set in the panel (res: amount, Auto)."""
        if kind == "Auto Enhance": return lambda p, dpi: auto_enhance(p)
        return lambda p, dpi: adjust_tones(p, kind, res[0], res[1] and tone_levels(p))

    def page_job(self, title, fail, job):
        """Run job(progress) on the open document (a page tool). Returns (its result, the copy before it for
        Undo, whether there were unsaved changes before), or None after an error: the document is put back as it
        was and fail is shown with the error."""
        was_dirty, snap = self.dirty, self.snapshot()
        self.config(cursor="watch")
        try:
            result = job(self.progress_to(title))
        except Exception as e:
            self.config(cursor=""); self.dirty = was_dirty
            try: self.doc = pymupdf.open("pdf", snap[0])  # put the document back as it was
            except Exception: pass
            reset_cache(); self.reset()
            self.error(title, f"{fail}:\n{e}"); return None
        self.config(cursor="")
        return result, snap, was_dirty

    def remove_watermark(self):
        """Remove Watermark: pages chosen like in Delete (one page, ranges, several, or all)."""
        if not self.tool_ready(): return
        n = len(self.doc)
        if n == 1:
            chosen = [1]
        else:
            def action(k, every, pages):
                return (f"Remove from all {k} pages" if every else f"Remove from page {pages[0]}" if k == 1
                        else f"Remove from {k} pages")
            chosen = self.ask_pages("Remove Watermark", "Which pages should lose their watermark?", action,
                                    "Removes watermarks that PDF programs add. For a watermark inside a scan, "
                                    "use Smart Erase. You can Undo until you save.",
                                    allow_all=True, verb="remove watermarks from", plain="Remove")
            if not chosen: return
        pages = [p - 1 for p in chosen]
        got = self.page_job("Remove Watermark", "Could not remove the watermark",
                            lambda progress: remove_watermarks(self.doc, pages, progress))
        if not got: return
        (hit, total), snap, was_dirty = got
        if not hit:
            self.dirty = was_dirty
            where = "this page" if len(pages) == 1 else "these pages"
            self.say(f"No watermark found on {where}. (A watermark that is part of a scanned picture: try Smart Erase)")
            self._note_until = time.time() + 10; return
        self.checkpoint(snap)
        self.reset_keep_view()                              # same page sizes: the view stays put
        self.say(f"Watermark removed from {hit} page{'s' if hit != 1 else ''}"
                 + (f" (no watermark on the other {len(pages) - hit})" if len(pages) > hit else "")
                 + ".   (Undo to bring it back)")
        self._note_until = time.time() + 10

    # --- Add Text: click the button, click on the page, type ---

    def add_text_mode(self):
        if not self.tool_ready(): return
        if self.adding: return self.add_text_off("Add Text cancelled")
        self.adding = True; self.cv.delete("hl"); self.hl_item = None; self.cv.config(cursor="crosshair")
        self.set_active(self.add_btn, True)
        self.show_hint("Add Text", "Click where the text should sit \u2014 the lines snap to nearby text")

    def add_text_off(self, note=None):
        self.adding = False; self.cv.config(cursor=""); self.cv.delete("guide")
        self.set_active(self.add_btn, False); self.hide_hint()
        self._note_until = 0
        if note: self.say(note)

    def add_text_at(self, e):
        i, x, y, gx, gy = self.add_point(e)                 # (lined up with a nearby item, as the lines show)
        self.draw_guides(i, gx, gy, cross=(x, y))
        at = ((x - self.lefts[i]) / self.zoom, (y - self.tops[i]) / self.zoom)   # (where the letters will sit)
        self.cv.create_line(x, y - 14 * self.zoom, x, y, fill=FRAME_BLUE, width=2, tags="addmark")
        choice = self.ask_add_text()
        self.cv.delete("addmark"); self.cv.delete("guide"); self.add_text_off()
        if not choice: return self.say("Add Text cancelled")
        lines, family, size, rgb = choice
        self.checkpoint()
        try:
            name = add_text(self.doc, i, at, lines, family, size, rgb, baseline=True)
        except Exception as ex:
            if self.undo: self.undo.pop()
            return self.error("Add Text", f"Could not add the text:\n{ex}")
        self.page_changed(i)
        self.say(f"Text added ({name}, {size:g} pt). Click it to edit, drag its frame border to move it.   (Undo to remove it)")
        self._note_until = time.time() + 10

    ADD_COLOURS = (("Black", (0, 0, 0)), ("Grey", (0.4, 0.4, 0.4)), ("Red", (0.8, 0.1, 0.1)),
                   ("Blue", (0.1, 0.25, 0.75)), ("Green", (0.1, 0.5, 0.2)))

    def rich_box(self, d, runs=None, height=4, width=46, colour=(0, 0, 0)):
        """A text box where single words can be made bold, italic, underlined or coloured (B / I / U buttons,
        Ctrl+B / I / U and the colour row act on the selected words; with nothing selected, on what is typed
        next). runs: starting text [(text, bold, italic, underline, colour)]. Returns an object with .tb (the
        box), .buttons(parent) (B, I, U), .colours(parent) (the colour row) and .lines() (the text as styled
        pieces (text, bold, italic, underline, colour), line by line)."""
        app = self
        frame = tk.Frame(d, width=self.ui_font.measure("0") * width + 12,     # a fixed size: big letters scroll in it
                         height=self.ui_font.metrics("linespace") * height + 12)
        frame.pack_propagate(False)
        tb = tk.Text(frame, font=self.ui_font, wrap="word", relief="solid", bd=1, undo=True); tb.pack(fill="both", expand=True)
        base = self.ui_font.actual(); fam_, size_ = base["family"], base["size"]   # (Font(font=..) ignores weight / slant)
        f_b = tkfont.Font(family=fam_, size=size_, weight="bold"); f_i = tkfont.Font(family=fam_, size=size_, slant="italic")
        f_u = tkfont.Font(family=fam_, size=size_, underline=True)
        t_n, t_b, t_i, t_bi = (tkfont.Font(family=fam_, size=size_, weight=w, slant=sl) for w, sl in
                               (("normal", "roman"), ("bold", "roman"), ("normal", "italic"), ("bold", "italic")))
        tb.config(font=t_n)                                # the text box shows the chosen font (set_look)
        tb.tag_config("show_b", font=t_b); tb.tag_config("show_i", font=t_i); tb.tag_config("show_bi", font=t_bi)
        def hexof(c): return "#%02x%02x%02x" % tuple(round(v * 255) for v in c)
        def same(a, b): return all(abs(x - y) < 0.01 for x, y in zip(a, b))
        def ctag(c):                                       # one tag per colour, showing it in the box
            name = "col_" + hexof(c)[1:]
            if name not in tb.tag_names(): tb.tag_config(name, foreground=hexof(c))
            tb.tag_raise(name); return name
        def colour_at(i):
            for t in tb.tag_names(i):
                if t.startswith("col_"): return tuple(int(t[4 + k:6 + k], 16) / 255 for k in (0, 2, 4))
            return tuple(colour)
        for piece in runs or []:
            t, bo, it, un = piece[:4]; col = piece[4] if len(piece) > 4 else colour
            start = tb.index("end-1c"); tb.insert("end", t)
            for k, on in (("b", bo), ("i", it), ("u", un)):
                if on: tb.tag_add(k, start, "end-1c")
            tb.tag_add(ctag(col), start, "end-1c")
        class Box: pass
        box = Box(); box.tb = tb; box.frame = frame; box.on_colour = None           # on_colour: called after a colour is chosen
        typing = {"b": False, "i": False, "u": False, "colour": tuple(colour)}; btns = {}; paints = []
        def sel_chars():
            a_, b_ = tb.index("sel.first"), tb.index("sel.last"); out = []
            while tb.compare(a_, "<", b_): out.append(a_); a_ = tb.index(f"{a_}+1c")
            return out
        def current_colour():
            if tb.tag_ranges("sel"):
                cols = {tuple(round(v, 3) for v in colour_at(i)) for i in sel_chars()}
                return next(iter(cols)) if len(cols) == 1 else None
            return typing["colour"]
        def refresh(*_):
            for t in ("show_b", "show_i", "show_bi") + tuple(t for t in tb.tag_names() if t.startswith("show_u")):
                tb.tag_remove(t, "1.0", "end")
            idx = "1.0"
            while tb.compare(idx, "<", "end-1c"):
                tags = tb.tag_names(idx); bo, it = "b" in tags, "i" in tags
                if bo or it: tb.tag_add("show_bi" if bo and it else "show_b" if bo else "show_i", idx)
                if "u" in tags:                            # underlined in the letters' own colour
                    hx = hexof(colour_at(idx)); tb.tag_config("show_u" + hx, underline=True, underlinefg=hx); tb.tag_add("show_u" + hx, idx)
                idx = tb.index(f"{idx}+1c")
            for k, w in btns.items():                      # a button looks pressed while its style is on
                on = all(k in tb.tag_names(i) for i in sel_chars()) if tb.tag_ranges("sel") else typing[k]
                w.config(bg=HOVER_BG if on else "white", fg=DIALOG_COLOR if on else TEXT,
                         highlightbackground=DIALOG_COLOR if on else BORDER)
            for p_ in paints: p_(current_colour())
        def toggle(k):
            if tb.tag_ranges("sel"):
                if all(k in tb.tag_names(i) for i in sel_chars()): tb.tag_remove(k, "sel.first", "sel.last")
                else: tb.tag_add(k, "sel.first", "sel.last")
            else:
                typing[k] = not typing[k]
            refresh(); tb.focus_set(); return "break"
        def set_colour(c):
            c = tuple(c)
            if tb.tag_ranges("sel"):
                for t in [t for t in tb.tag_names() if t.startswith("col_")]: tb.tag_remove(t, "sel.first", "sel.last")
                tb.tag_add(ctag(c), "sel.first", "sel.last")
            else:
                typing["colour"] = c
            refresh(); tb.focus_set()
            if box.on_colour: box.on_colour()
        def typed(e):
            if (e.char and e.char.isprintable()) or e.keysym in ("Return", "space"):
                def style_new():
                    i = tb.index("insert-1c")
                    for k in "biu": (tb.tag_add if typing[k] else tb.tag_remove)(k, i)
                    for t in [t for t in tb.tag_names(i) if t.startswith("col_")]: tb.tag_remove(t, i)
                    tb.tag_add(ctag(typing["colour"]), i)
                    refresh()
                d.after_idle(style_new)
        def follow(*_):                                    # what is typed next: as the letter before the cursor, or the
            i = "sel.first" if tb.tag_ranges("sel") else "insert-1c" if tb.compare("insert", ">", "1.0") else "insert"
            if tb.compare(i, "<", "end-1c"):               # first one selected (typed over), as in Word
                tags = tb.tag_names(i)
                for k in "biu": typing[k] = k in tags
                typing["colour"] = colour_at(i)
            refresh()
        tb.bind("<KeyPress>", typed, add="+")
        tb.bind("<<Selection>>", lambda e: follow() if tb.tag_ranges("sel") else refresh(), add="+")   # (gone: typed over)
        tb.bind("<ButtonRelease-1>", follow, add="+")
        tb.bind("<KeyRelease>", lambda e: follow() if e.keysym in ("Left", "Right", "Up", "Down", "Home", "End", "BackSpace", "Delete") else None, add="+")
        d.after_idle(follow)
        for k in "biu":
            tb.bind(f"<{MOD}-{k}>", lambda e, k=k: toggle(k)); tb.bind(f"<{MOD}-{k.upper()}>", lambda e, k=k: toggle(k))
        def buttons(parent):
            for k, label, fnt, tip in (("b", "B", f_b, keys("Bold (Ctrl+B)")), ("i", "I", f_i, keys("Italic (Ctrl+I)")),
                                       ("u", "U", f_u, keys("Underline (Ctrl+U)"))):
                w = tk.Button(parent, text=label, font=fnt, width=2, relief="flat", bd=0, overrelief="flat", bg="white",
                              fg=TEXT, highlightthickness=1, highlightbackground=BORDER, highlightcolor=DIALOG_COLOR,
                              activebackground=PRESS_BG, activeforeground=DIALOG_COLOR, cursor="hand2", pady=2,
                              command=lambda k=k: toggle(k))
                w.no_style = True; w.pack(side="left", padx=(0, 4)); btns[k] = w
                app.add_tip(w, tip + ": the selected words, or what you type next")
            refresh()
        def colours(parent):
            """Colour: five swatches, the selected words' own colour (when it isn't one of them) and More..."""
            crow = tk.Frame(parent)
            tk.Label(crow, text="Colour:", font=app.ui_font).pack(side="left", padx=(0, 6))
            swatches = []
            def paint(cur):
                custom = cur is not None and not any(same(c, cur) for _, c in app.ADD_COLOURS)
                if custom:
                    extra.config(bg=hexof(cur)); extra.pack(side="left", padx=3, before=more); extra.colour = cur
                for sw, c in swatches:
                    on = cur is not None and same(c, cur)
                    sw.config(highlightbackground=DIALOG_COLOR if on else BORDER, highlightthickness=2 if on else 1)
                extra.config(highlightbackground=DIALOG_COLOR if custom else BORDER, highlightthickness=2 if custom else 1)
            for name, c in app.ADD_COLOURS:
                sw = tk.Frame(crow, width=22, height=22, bg=hexof(c), cursor="hand2"); sw.pack(side="left", padx=3)
                sw.bind("<Button-1>", lambda e, c=c: set_colour(c)); swatches.append((sw, c))
                app.add_tip(sw, name + ": the selected words, or what you type next")
            extra = tk.Frame(crow, width=22, height=22, cursor="hand2"); extra.colour = None
            extra.bind("<Button-1>", lambda e: extra.colour and set_colour(extra.colour)); app.add_tip(extra, "This colour")
            def other():
                got = app.ask_colour(d, current_colour() or typing["colour"])
                if got: set_colour(got)
            more = tk.Button(crow, text="More\u2026", font=app.ui_font, relief="groove", command=other); more.pack(side="left", padx=8)
            px = round(app.ui_font.metrics("linespace") * 0.95)          # the eyedropper: a colour from the page
            drop = tk.Button(crow, command=lambda: app.pick_colour(d, set_colour, lambda c: drop.config(bg=hexof(c) if c else BUTTON_BG)))
            drop.icon = tk.PhotoImage(data=tool_icon("pick", px, TEXT)); drop.pack(side="left")
            drop.config(image=drop.icon, width=px + 20, height=app.ui_font.metrics("linespace") + 10)   # (as tall as More)
            app.add_tip(drop, "Pick a colour from the page: click here, then click the colour in the PDF")
            paints.append(paint); paint(current_colour())
            return crow
        def lines():
            out, line, idx = [], [], "1.0"
            while tb.compare(idx, "<", "end-1c"):
                ch = tb.get(idx); tags = tb.tag_names(idx)
                if ch == "\n": out.append(line); line = []
                else:
                    st = ("b" in tags, "i" in tags, "u" in tags, tuple(round(v, 4) for v in colour_at(idx)))
                    if line and line[-1][1:] == st: line[-1] = (line[-1][0] + ch,) + st
                    else: line.append((ch,) + st)
                idx = tb.index(f"{idx}+1c")
            out.append(line)
            while out and not any(t.strip() for t, *_ in out[-1]): out.pop()       # no empty lines at the end
            return out
        look = {"family": None, "pt": None}
        def set_look(**k):
            """Show the text in this font (family: one Tk knows; None = the normal window font) and at this size
            (pt: as big as it will be on the page at the current zoom)."""
            look.update(k); px = -max(5, round(look["pt"] * app.zoom)) if look["pt"] else size_ + 2
            for f in (t_n, t_b, t_i, t_bi): f.config(family=look["family"] or fam_, size=px)
        box.buttons, box.colours, box.lines, box.refresh, box.set_look = buttons, colours, lines, refresh, set_look
        box.typing_colour = lambda: typing["colour"]
        return box

    def text_controls(self, d, box, families, family, size_value, first=None):
        """The part both text windows share, under the text box: Font, Size, B / I / U, then the colour row.
        Returns (font variable, size variable, the widgets whose clicks change the style)."""
        row = tk.Frame(d); row.pack(fill="x", padx=20, pady=(12, 0))
        tk.Label(row, text="Font:", font=self.ui_font).pack(side="left")
        fam = tk.StringVar(d, value=family)
        cb = FontPicker(row, fam, families, self.ui_font, first or {}, width=min(32, max(22, len(family) + 1)))
        cb.pack(side="left", padx=(6, 14))
        show = lambda *a: box.set_look(family=cb.tk_family(fam.get()))   # the text box shows the chosen font
        fam.trace_add("write", show); show()
        tk.Label(row, text="Size:", font=self.ui_font).pack(side="left")
        size = tk.StringVar(d, value=size_value)
        def show_size(*_):                                 # ... and its size, as on the page at this zoom
            try: n = float(size.get().replace(",", "."))
            except ValueError: return
            if 4 <= n <= 200: box.set_look(pt=n)
        size.trace_add("write", show_size); show_size()
        tk.Spinbox(row, from_=4, to=200, increment=0.5, textvariable=size, width=6, font=self.ui_font).pack(side="left", padx=(6, 14))
        sty = tk.Frame(row); sty.pack(side="left"); box.buttons(sty)
        crow = box.colours(d); crow.pack(fill="x", padx=20, pady=(12, 0))
        return fam, size, list(row.winfo_children()) + list(sty.winfo_children()) + list(crow.winfo_children()), cb

    def document_fonts(self):
        """The 3 fonts this document uses most (worked out once per version of the document)."""
        key = (id(self.doc), len(self.undo), len(self.redo), self.dirty)
        if getattr(self, "_doc_fonts", (None,))[0] != key:
            try: got = doc_fonts(self.doc)
            except Exception: got = []
            self._doc_fonts = (key, got)
        return self._doc_fonts[1]

    def text_window_top(self, d, title):
        tk.Label(d, text=title, font=self.ui_title, anchor="w").pack(fill="x", padx=20, pady=(20, 2))
        tk.Label(d, text="To style some words: select them, then click B, I, U or a colour.",
                 font=self.ui_font, fg="#777", anchor="w").pack(fill="x", padx=20, pady=(0, 6))

    def text_window_buttons(self, d, ok, label):
        bf = self.footer(d, gap=14)
        tk.Button(bf, text="Cancel", width=10, font=self.ui_font, command=d.destroy).pack(side="right", padx=(8, 0))
        b = tk.Button(bf, text=label, width=10, font=self.ui_bold, command=ok); b.primary = True; b.pack(side="right")

    def ask_add_text(self):
        """The Add Text window: the text (words can be made bold, italic or underlined one by one), font,
        size and colour. Remembers the last font, size and colour. Returns (lines, family, size, rgb) or None."""
        prev = getattr(self, "add_prefs", None) or {}
        d = Dialog(self); d.title("Add Text"); d.transient(self); d.resizable(False, False)
        self.text_window_top(d, "What should the text say?")
        box = self.rich_box(d, colour=prev.get("rgb", (0, 0, 0))); box.frame.pack(fill="x", padx=20)
        everything = font_families() or ["Helvetica", "Times", "Courier"]
        top = [f for f, _ in self.document_fonts()]           # the fonts this document uses most, then a line
        families = top + [None] + [f for f in everything if f not in top] if top else everything
        default = next((f for f in (prev.get("family"), "Arial", "Calibri", "Times New Roman", "Liberation Sans", "DejaVu Sans")
                        if f and f in families), everything[0])   # (never the separator: None)
        fam, size, _, _ = self.text_controls(d, box, families, default, str(prev.get("size", 12)))
        err = tk.Label(d, text="Afterwards, click the text to edit it, or drag its frame border to move it.",
                       font=self.ui_font, fg="#555", anchor="w")              # (a mistake is explained here, in red)
        err.pack(fill="x", padx=20, pady=(12, 0))
        res = [None]
        def ok(e=None):
            lines = box.lines()
            if not any(t.strip() for line in lines for t, *_ in line):
                err.config(text="Type the text to add first.", fg=ERROR); return "break"
            try: n = float(size.get().replace(",", "."))
            except ValueError: n = 0
            if not 4 <= n <= 200: err.config(text="Size: a number from 4 to 200.", fg=ERROR); return "break"
            res[0] = (lines, fam.get(), n, box.typing_colour())
            self.add_prefs = dict(family=fam.get(), size=n if n != int(n) else int(n), rgb=box.typing_colour())
            d.destroy(); return "break"
        self.text_window_buttons(d, ok, "Add text")
        box.tb.bind(f"<{MOD}-Return>", ok)
        d.show(box.tb)
        return res[0]

    def rotate(self, angle):
        """Rotate Left / Right: turn the current page a quarter turn (only how it is shown: no quality lost)."""
        if not self.tool_ready(): return
        i = self.current()
        self.checkpoint()
        page = self.doc[i]; page.set_rotation((page.rotation + angle) % 360)
        reset_cache(); self.reset(); self.after_idle(lambda: self.goto(i))
        self.say(f"Page {i + 1} turned {'left' if angle < 0 else 'right'}.   (Undo to turn it back)")
        self._note_until = time.time() + 6

    def this_or_all(self, title, verb, note):
        """Ask "verb only this page, or all pages?" (not asked for a one-page PDF). Returns the pages (0-based),
        or None when cancelled."""
        cur, n = self.current(), len(self.doc)
        which = "this" if n == 1 else self.message(
            title, f"{verb} only this page (page {cur + 1}), or all {n} pages?\n\n{note}",
            "question", (("This page", "this"), ("All pages", "all"), ("Cancel", None)))
        return None if not which else [cur] if which == "this" else list(range(n))

    def auto_rotate(self):
        """Auto Rotate: turn this page or all pages the right way up."""
        if not self.tool_ready(): return
        pages = self.this_or_all("Auto Rotate", "Auto rotate",
            "Pages that are sideways or upside down are turned the right way up. Pages that are already "
            "upright, or that can't be judged (no text, pictures), stay as they are. No quality is lost.")
        if not pages: return
        cur = self.current()
        was_dirty, snap = self.dirty, self.snapshot()
        self.config(cursor="watch")
        progress = self.progress_to("Auto Rotate")
        try:
            turned, _, unsure = auto_rotate_pages(self.doc, pages, progress, self.password)
        except Exception as e:
            self.config(cursor=""); self.dirty = was_dirty
            return self.error("Auto Rotate", f"Could not rotate:\n{e}")
        self.config(cursor="")
        if not turned:
            self.dirty = was_dirty
            if len(pages) == 1:
                return self.say("Couldn't tell which way up this page goes: left as it is" if unsure else
                                "This page is already the right way up")
            return self.say("All pages are already the right way up" + (f" ({unsure} couldn't be judged)" if unsure else ""))
        self.checkpoint(snap)
        reset_cache(); self.reset(); self.after_idle(lambda: self.goto(cur))
        self.say(("Page turned the right way up" if len(pages) == 1 else
                  f"Turned {turned} page{'s' if turned != 1 else ''} the right way up"
                  + (f"; {unsure} couldn't be judged and stay as they are" if unsure else ""))
                 + ".   (Undo to revert)")
        self._note_until = time.time() + 10

    def deskew(self):
        """Deskew: straighten this page or all pages (scanned pages only; nothing is re-compressed)."""
        if not self.tool_ready(): return
        pages = self.this_or_all("Deskew", "Straighten",
            "Scanned pages that are slightly tilted are turned straight. Pages that are already "
            "straight, or aren't scans, stay as they are. No quality is lost.")
        if not pages: return
        was_dirty = self.dirty
        snap = self.snapshot()
        self.config(cursor="watch")
        progress = self.progress_to("Deskew")
        try:
            done, scans = deskew_pages(self.doc, pages, progress, self.password)
        except Exception as e:
            self.config(cursor=""); return self.error("Deskew", f"Could not straighten:\n{e}")
        self.config(cursor="")
        if not done:
            self.dirty = was_dirty                         # nothing changed
            return self.say("No tilted scanned page found: nothing changed" if scans else
                            "This page isn't a scan (or is blank): nothing to straighten")
        self.checkpoint(snap)
        reset_cache(); self.reset()
        self.say(f"Straightened {done} page{'s' if done != 1 else ''}"
                 + (f" (of {scans} scanned)" if len(pages) > 1 else "") + ".   (Undo to revert)")
        self._note_until = time.time() + 10

    def toggle_context_menu(self):
        """File > Right-click Menu: add or remove "Convert to PDF" and "Combine PDF files" in Explorer."""
        on = self.ctx_var.get()
        if sys.platform != "win32":
            self.ctx_var.set(False); return self.info("PdfEdit", "This works on Windows only.", parent=self)
        try:
            set_context_menu(on)
        except OSError as e:
            self.ctx_var.set(not on)
            return self.error("PdfEdit", f"Could not change the right-click menu:\n{e}", parent=self)
        if on:
            self.info("Right-click Menu",
                "Added to the right-click menu in File Explorer:\n\n"
                "\u2022  Convert to PDF  \u2013 Word documents (.doc, .docx, .rtf, .odt), text files and images\n"
                "\u2022  Combine PDF files  \u2013 select several PDFs first (up to 100)\n\n"
                "In Windows 11 they are under \u201cShow more options\u201d (or Shift + right-click).\n\n"
                "Word documents are converted by Microsoft Word (or LibreOffice) in the background, "
                "so one of them needs to be installed.", parent=self)
        else:
            self.say("Removed from the right-click menu")

    # --- right-click Convert to PDF ---
    def show_maximized(self):
        """Show the PdfEdit window maximized and in front (after Convert / Combine kept it hidden)."""
        self.deiconify()
        try: self.state("zoomed")
        except tk.TclError: pass
        self.lift(); self.focus_force()

    def run_convert(self, queue):
        """Convert the gathered files, showing progress. One file: open the PDF in PdfEdit afterwards."""
        self.withdraw()
        w = Dialog(self); w.title("Convert to PDF - PdfEdit"); w.resizable(True, True)
        tk.Label(w, text="Converting to PDF", font=self.ui_title, anchor="w").pack(fill="x", padx=16, pady=(14, 6))
        bf = self.footer(w, side="bottom")                 # (the buttons first: the list gets the room that is left)
        info = tk.Label(w, text="", font=self.ui_font, fg="#555", anchor="w"); info.pack(fill="x", padx=16, side="bottom")
        tv = ttk.Treeview(w, columns=("file", "result"), show="headings", height=8, selectmode="browse")
        tv.heading("file", text="File"); tv.heading("result", text="Result")
        tv.column("file", width=280); tv.column("result", width=360)
        ttk.Style(w).configure("Treeview", font=self.ui_font, rowheight=self.ui_font.metrics("linespace") + 8)
        ttk.Style(w).configure("Treeview.Heading", font=self.ui_bold)
        tv.pack(fill="both", expand=True, padx=16, side="top")
        import tempfile, shutil
        tmp = tempfile.mkdtemp(prefix="pdfedit_convert_")  # PDFs are made here first
        rows, results, events, state = {}, {}, [], {"busy": True, "seen": 0}
        cancel = threading.Event()
        def report(src, status, detail): events.append((src, status, detail))
        def do_cancel():                                   # stop: closes the hidden Word too, then PdfEdit
            cancel.set(); cancel_btn.config(state="disabled", text="Cancelling\u2026")
            if not state["busy"]: self.destroy()
        cancel_btn = tk.Button(bf, text="Cancel", font=self.ui_font, width=10, command=do_cancel)
        self.style_button(cancel_btn); cancel_btn.pack(side="right")
        def worker():
            while True:
                time.sleep(0.6)                            # let the other selected files arrive
                files = queue.take()
                if not files:
                    if time.time() - queue.last > 1.5: break
                    continue
                files = sorted((f for f in files if f not in results), key=natural_key)
                for f in files: results[f] = None; events.append((f, "wait", None))
                if cancel.is_set(): break
                convert_files(sorted(files, key=natural_key), report, tmp, cancel)
            queue.close(); events.append((None, "end", None))
        def pump():
            while events:
                src, status, detail = events.pop(0)
                if status == "end":
                    state["busy"] = False
                    if cancel.is_set():
                        shutil.rmtree(tmp, ignore_errors=True); return self.destroy()
                    cancel_btn.destroy(); return finish()
                if src not in rows: rows[src] = tv.insert("", "end", values=(os.path.basename(src), "Waiting"))
                text = {"wait": "Waiting", "busy": detail or "Converting\u2026"}.get(status)
                if status == "done": results[src] = detail; text = "\u2714  " + os.path.basename(detail)
                if status == "error": results[src] = False; text = "\u2716  " + detail
                tv.item(rows[src], values=(os.path.basename(src), text))
            w.after(150, pump)
        def finish():
            ok = [s for s in sorted(results, key=natural_key) if results[s]]
            failed = [(s, tv.item(rows[s], "values")[1]) for s in sorted(results, key=natural_key) if not results[s]]
            if ok:                                         # open every PDF unsaved and maximized; nothing is saved
                taken = set()
                names = {}
                for src in ok:                             # suggested name for Save: next to the original
                    names[src] = unique_pdf_path(src, taken); taken.add(names[src].lower())
                datas = {src: open(results[src], "rb").read() for src in ok}
                shutil.rmtree(tmp, ignore_errors=True)
                w.destroy(); self.show_maximized()
                for src in ok: self.add_document(names[src], data=datas[src])   # (all open, in the file list)
                self.switch_to(len(self.files) - len(ok))  # (the first one shown)
                self.say("Converted. Not saved yet: Save to keep it." if len(ok) == 1 else
                         f"Converted {len(ok)} files, all open: click the file's name to pick one. Not saved yet: Save to keep them.")
                self._note_until = time.time() + 12
                if failed:
                    self.warn("Convert to PDF", f"{len(failed)} file(s) could not be converted:\n\n"
                        + "\n".join(f"\u2022 {os.path.basename(s)}: {why.lstrip(chr(0x2716)).strip()}" for s, why in failed),
                        parent=self)
                return
            shutil.rmtree(tmp, ignore_errors=True)       # nothing could be converted: show why
            info.config(text="None of the files could be converted. The reasons are listed above.")
            b = tk.Button(bf, text="Close", font=self.ui_font, width=10, command=self.destroy); b.primary = True
            self.style_button(b); b.pack(side="right")
        w.protocol("WM_DELETE_WINDOW", lambda: do_cancel() if state["busy"] else self.destroy())
        sc = self.winfo_fpixels("1i") / 96
        place = lambda: w.winfo_exists() and center_on_screen(w, self, width=round(720 * sc), height=round(380 * sc))
        place(); w.after(120, place)                       # again once shown: the first try can be ignored at startup
        threading.Thread(target=worker, daemon=True).start(); pump()

    # --- right-click Combine PDF files ---
    def run_combine(self, queue):
        """Show the gathered PDFs in order; move them up and down (buttons, Alt+arrows or drag), then combine."""
        self.withdraw()
        w = Dialog(self); w.title("Combine PDF files - PdfEdit")
        tk.Label(w, text="Combine PDF files", font=self.ui_title, anchor="w").pack(fill="x", padx=16, pady=(14, 2))
        tk.Label(w, text="Put the files in the order you want, then click Combine. Drag a file, or use Move Up / Move Down.",
                 font=self.ui_font, fg="#555", anchor="w").pack(fill="x", padx=16, pady=(0, 8))
        mid = tk.Frame(w); mid.pack(fill="both", expand=True, padx=16)
        tv = ttk.Treeview(mid, columns=("n", "file", "pages", "folder"), show="headings", selectmode="extended")
        for col, text, width, anchor in (("n", "#", 40, "center"), ("file", "File", 300, "w"),
                                         ("pages", "Pages", 80, "center"), ("folder", "Folder", 300, "w")):
            tv.heading(col, text=text); tv.column(col, width=width, anchor=anchor, stretch=col in ("file", "folder"))
        st = ttk.Style(w); st.configure("Treeview", font=self.ui_font, rowheight=self.ui_font.metrics("linespace") + 8)
        st.configure("Treeview.Heading", font=self.ui_bold)
        sb = ttk.Scrollbar(mid, command=tv.yview); tv.config(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True); sb.pack(side="left", fill="y")
        side = tk.Frame(mid); side.pack(side="left", fill="y", padx=(12, 0))
        paths, info = {}, {}                               # row id -> path; path -> (doc or None, pages text)
        def describe(p):
            try:
                d = pymupdf.open(p)
                if d.needs_pass:                           # try passwords.txt now; ask only when combining
                    pw, _ = unlock(d)
                    return d, (f"{len(d)}  \U0001F513" if pw else "\U0001F512 password")
                return d, str(len(d))
            except Exception:
                return None, "can't open"
        def renumber():
            for k, iid in enumerate(tv.get_children(), 1):
                v = list(tv.item(iid, "values")); v[0] = k; tv.item(iid, values=v)
            combine_btn.config(state="normal" if len(tv.get_children()) >= 1 else "disabled")
            count.config(text=f"{len(tv.get_children())} files")
        def add(files):
            have = set(paths.values())
            for p in sorted(files, key=natural_key):
                if p in have or not p.lower().endswith(".pdf"): continue
                d, pages = describe(p); info[p] = d
                iid = tv.insert("", "end", values=(0, os.path.basename(p), pages, os.path.dirname(p)))
                paths[iid] = p; have.add(p)
            renumber()
            if sort_dir.get("file") and files: sort_by(sort_dir["file"])     # keep the chosen sort order
        def move(delta):
            sel = list(tv.selection())
            if not sel: return
            kids = list(tv.get_children())
            order = sorted(sel, key=kids.index, reverse=delta > 0)
            for iid in order:
                i = kids.index(iid); j = max(0, min(len(kids) - 1, i + delta))
                if (j in [kids.index(x) for x in sel] and j != i): continue
                tv.move(iid, "", j); kids = list(tv.get_children())
            tv.see(sel[0]); renumber(); show_sort(None)
        def remove():
            for iid in tv.selection():
                p = paths.pop(iid); d = info.pop(p, None)
                if d: d.close()
                tv.delete(iid)
            renumber()
        def add_files():
            fs = filedialog.askopenfilenames(parent=w, title="Add PDF files", filetypes=[("PDF", "*.pdf")])
            if fs: add([os.path.abspath(f) for f in fs])
        sort_dir = {"file": None}                          # None, "asc" or "desc" (shown as an arrow in the heading)
        def show_sort(direction):
            sort_dir["file"] = direction
            tv.heading("file", text="File" + {"asc": "  \u25B2", "desc": "  \u25BC"}.get(direction, ""))
        def sort_by(direction):
            order = sorted(tv.get_children(), key=lambda i: natural_key(paths[i]), reverse=direction == "desc")
            for k, iid in enumerate(order): tv.move(iid, "", k)
            renumber(); show_sort(direction)
        tv.heading("file", command=lambda: sort_by("desc" if sort_dir["file"] == "asc" else "asc"))
        drag = {}
        def press(e): drag["iid"] = tv.identify_row(e.y)
        def motion(e):
            iid, target = drag.get("iid"), tv.identify_row(e.y)
            if iid and target and target != iid:
                tv.move(iid, "", tv.index(target)); renumber(); show_sort(None)
        tv.bind("<ButtonPress-1>", press, add="+"); tv.bind("<B1-Motion>", motion)
        w.bind("<Alt-Up>", lambda e: move(-1)); w.bind("<Alt-Down>", lambda e: move(1)); w.bind("<Delete>", lambda e: remove())
        for text, cmd in (("Move Up", lambda: move(-1)), ("Move Down", lambda: move(1)), ("Remove", remove),
                          ("Add Files...", add_files)):
            tk.Button(side, text=text, font=self.ui_font, width=13, command=cmd).pack(fill="x", pady=(0, 8))
        bf = self.footer(w, gap=14)
        count = tk.Label(bf, text="", font=self.ui_font, fg="#555"); count.pack(side="left")
        def cancel():
            queue.close(); self.destroy()
        def combine():
            order = [paths[i] for i in tv.get_children()]
            if not order: return
            entries = []
            for p in order:
                d = info.get(p)
                if d is None: return self.error("Combine PDF files", f"Can't open {os.path.basename(p)}.\nRemove it from the list.", parent=w)
                if d.is_encrypted:                         # still locked: no password from passwords.txt worked
                    if self.ask_password(os.path.basename(p), d, owner=w) is None: return
                    tv.set(next(i for i, q in paths.items() if q == p), "pages", f"{len(d)}  \U0001F513")
                entries.append((p, d))
            first = order[0]
            out = unique_pdf_path(os.path.join(os.path.dirname(first), "Combined.pdf"))   # suggested for Save
            w.config(cursor="watch"); w.update_idletasks()
            try:
                data = combine_pdfs(entries)
            except Exception as e:
                w.config(cursor=""); return self.error("Combine PDF files", f"Could not combine:\n{e}", parent=w)
            queue.close()
            for d in info.values():
                if d: d.close()
            w.destroy(); self.show_maximized(); self.load(out, data=data)
            self.say(f"Combined {len(entries)} files ({len(self.doc)} pages). Not saved yet: Save to keep it.")
            self._note_until = time.time() + 12
        combine_btn = tk.Button(bf, text="Combine", font=self.ui_bold, width=10, command=combine); combine_btn.primary = True
        tk.Button(bf, text="Cancel", font=self.ui_font, width=10, command=cancel).pack(side="right", padx=(8, 0))
        combine_btn.pack(side="right")
        w.protocol("WM_DELETE_WINDOW", cancel); w.bind("<Escape>", lambda e: cancel())
        def poll():                                        # files from the other selected items keep arriving
            new = queue.take()
            if new: add(new)
            if w.winfo_exists() and queue.srv: w.after(200, poll)
        add(queue.take())
        sc = self.winfo_fpixels("1i") / 96
        place = lambda: w.winfo_exists() and center_on_screen(w, self, width=round(940 * sc), height=round(520 * sc))
        place(); w.after(120, place)                       # again once shown: the first try can be ignored at startup
        w.lift(); w.attributes("-topmost", True); w.after(400, lambda: w.winfo_exists() and w.attributes("-topmost", False))
        w.focus_force(); poll()

    def open_documents(self, *paths):
        """A Mac's Finder opens PDFs in PdfEdit: each beside those open."""
        for p in paths: self.add_document(p)

    def on_close(self):
        """Closing PdfEdit: each open PDF with unsaved edits is shown and asked about (keep_or_drop); with none,
        PdfEdit just closes."""
        if self.busy: return self.bell()                   # (a long job is running: it finishes first)
        if self.doc: self.leave(); self.stash()
        for k, st in enumerate(self.files):
            if st["dirty"]:
                self.switch_to(k)
                if not self.keep_or_drop(): return
        self.destroy()

    def keep_or_drop(self):
        """The shown PDF has edits that aren't saved: offer Save (same file), Save As (a copy) or Don't Save. True
        when it may be closed (saved, or the edits dropped), False to keep working. Uses the File > Text Size size."""
        if self.erasing: self.erase_off()
        name = os.path.basename(self.path)
        d = Dialog(self); d.title("PdfEdit"); d.transient(self); d.resizable(False, False)
        choice = ["cancel"]                                # the dialog's own X or Esc: back to editing
        tk.Label(d, text=f"{name} has not been saved yet" if self.is_new else f"You have unsaved edits in {name}", font=self.ui_title,
                 anchor="w").pack(fill="x", padx=24, pady=(22, 14))
        rows = tk.Frame(d); rows.pack(fill="x", padx=24, pady=(0, 20))
        choices = ((("Save", "Choose a folder and name, then save it"),
                    ("Don't Save", "Close without saving (this PDF is lost)")) if self.is_new else
                   (("Save", "Save the changes to this file"),
                    ("Save As", "Save the changes as a copy, with a new name"),
                    ("Don't Save", "Close without saving (your edits are lost)")))
        for r, (btn, what) in enumerate(choices):
            tk.Label(rows, text=btn, font=self.ui_bold, anchor="w").grid(row=r, column=0, sticky="w", pady=3)
            tk.Label(rows, text=what, font=self.ui_font, fg="#555", anchor="w").grid(row=r, column=1, sticky="w", padx=(18, 0), pady=3)
        bf = self.footer(d, gap=0)
        def pick(c): choice[0] = c; d.destroy()
        for text, c in (("Don't Save", "close"), ("Save As", "save_as"), ("Save", "save")):   # (from the right)
            if self.is_new and c == "save_as": continue        # never saved: Save already asks where
            b = tk.Button(bf, text=text, width=10, font=self.ui_font, command=lambda c=c: pick(c))
            b.primary = c == "save"; b.pack(side="right", padx=(8, 0))
            if c == "save": b.focus_set()
        d.bind("<Return>", lambda e: pick("save")); d.bind("<Escape>", lambda e: pick("cancel"))
        d.show()
        c = choice[0]
        if c == "cancel": return False
        try:
            if c == "save": self.save()
            elif c == "save_as" and not self.save_as(): return False   # Save As dialog cancelled: keep working
        except Exception as e:
            return self.error("PdfEdit", f"Could not save:\n{e}\n\nThe PDF stays open, your edits are kept.", parent=self) or False
        return not (c == "save" and self.dirty)            # (a new PDF whose Save was cancelled stays open)

    def report_callback_exception(self, exc, val, tb):
        self.error("PdfEdit error", f"{exc.__name__}: {val}", parent=self)

if __name__ == "__main__":
    app = App()
    try: refresh_registration()                            # keep the PDF association working if the folder moved
    except Exception: pass
    threading.Thread(target=font_index, daemon=True).start()   # index fonts while the user opens a file
    threading.Thread(target=check_for_update, daemon=True).start()   # once a day: a newer version on GitHub?
    update_installed_note()                                # (updates are silent: only tidies up)
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode in HANDOFF_PORTS:                              # right-click Convert to PDF / Combine PDF files
        queue = HandoffQueue(HANDOFF, [p for p in sys.argv[2:] if os.path.isfile(p)])
        (app.run_convert if mode == "--convert" else app.run_combine)(queue)
    elif mode:
        try: app.load(mode)
        except Exception as e: app.error("PdfEdit", f"Could not open file:\n{e}")
    app.mainloop()
    install_update_when_closed()                           # a downloaded update goes in once PdfEdit has closed
