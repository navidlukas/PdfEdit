"""Smart Erase test pages: words on many kinds of background (patterns, bars, bands, tabs, gradients, stripes,
shading, scanned paper, a photo) and a word between words that stay. with.pdf has the words, without.pdf the same
pages without them (the right answer); rects.json the box drawn round each. All content is made up here."""
import io, math, os, random, pymupdf
from PIL import Image, ImageFilter, ImageDraw, ImageOps, ImageEnhance

def landscape():
    """A made-up photo: sky, sun, hills, bushes."""
    W, H = 1600, 1100; im = Image.new("RGB", (W, H)); d = ImageDraw.Draw(im)
    for y in range(H):
        t = y / H; d.line([(0, y), (W, y)], fill=(int(120 + 100 * t), int(170 + 60 * t), int(225 - 40 * t)))
    d.ellipse((1150, 140, 1330, 320), fill=(255, 226, 150))
    random.seed(3)
    for k, (base, col) in enumerate(((620, (96, 128, 92)), (720, (72, 108, 70)), (840, (52, 86, 58)))):
        pts = [(0, H)] + [(x, base + 60 * math.sin(x / (180 + 60 * k) + k) + 25 * math.sin(x / 53 + k * 2))
                          for x in range(0, W + 20, 20)] + [(W, H)]
        d.polygon(pts, fill=col)
    d.rectangle((0, 960, W, H), fill=(120, 96, 64))
    for _ in range(40):
        x = random.randint(0, W); y = random.randint(840, 960); d.ellipse((x, y - 60, x + 50, y), fill=(40, 70, 40))
    im = Image.blend(im.filter(ImageFilter.GaussianBlur(1.2)), Image.new("RGB", (W, H), (150, 145, 140)), 0.35)
    return ImageEnhance.Color(ImageOps.autocontrast(im, cutoff=0.2)).enhance(1.1)
def hexc(h): return tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
def scenes(with_text):
    doc = pymupdf.open(); rects = []
    def page(): return doc.new_page(width=595, height=842)
    def text(p, x, y, s, size, color, bold=True, keep=False):
        if not with_text and not keep: return
        f = "hebo" if bold else "helv"
        p.insert_text((x, y), s, fontsize=size, fontname=f, color=hexc(color))
    def box(x, y, s, size, bold=True):                     # the box the user would draw round the words
        w = pymupdf.get_text_length(s, "hebo" if bold else "helv", size)
        return pymupdf.Rect(x - 4, y - size * 0.85, x + w + 4, y + size * 0.3)
    # 1 hexagon line pattern on teal, white "Story"
    p = page(); R = pymupdf.Rect(60, 100, 460, 260)
    p.draw_rect(R, fill=hexc("#1E6F6A"), color=None)
    sh = p.new_shape()
    s = 26
    for row in range(-1, 9):
        for col in range(-1, 12):
            cx = R.x0 + col * s * 1.5; cy = R.y0 + row * s * math.sqrt(3) + (col % 2) * s * math.sqrt(3) / 2
            pts = [pymupdf.Point(cx + s * math.cos(math.radians(60 * k)), cy + s * math.sin(math.radians(60 * k))) for k in range(7)]
            sh.draw_polyline(pts)
    sh.finish(color=hexc("#3C8E89"), width=1.1, closePath=False); sh.commit()
    p.draw_rect(pymupdf.Rect(0, 0, 595, R.y0), fill=(1, 1, 1), color=None); p.draw_rect(pymupdf.Rect(0, R.y1, 595, 842), fill=(1, 1, 1), color=None)
    p.draw_rect(pymupdf.Rect(0, 0, R.x0, 842), fill=(1, 1, 1), color=None); p.draw_rect(pymupdf.Rect(R.x1, 0, 595, 842), fill=(1, 1, 1), color=None)
    text(p, 200, 190, "Story", 28, "#FFFFFF"); rects.append(box(200, 190, "Story", 28))
    # 2 teal header bar with white text
    p = page(); p.draw_rect(pymupdf.Rect(60, 100, 540, 128), fill=hexc("#1E6F6A"), color=None)
    text(p, 300, 119, "No. / Name", 13, "#FFFFFF"); rects.append(box(300, 119, "No. / Name", 13))
    # 3 light cyan slanted band, grey rule, black number
    p = page(); p.draw_polyline([(150, 60), (215, 60), (205, 160), (140, 160), (150, 60)], fill=hexc("#E3F4F8"), color=None, closePath=True)
    p.draw_line((60, 128), (400, 128), color=hexc("#C8C8C8"), width=1)
    text(p, 100, 118, "1234567.89", 18, "#1A1A1A", False); rects.append(box(100, 118, "1234567.89", 18, False))
    # 4 pale green area with a curved top edge, rule, dark name
    p = page(); pts = [(40, 160)] + [(40 + x, 95 - 25 * math.sin(x / 400 * math.pi / 2)) for x in range(0, 401, 10)] + [(440, 160)]
    p.draw_polyline(pts + [(40, 160)], fill=hexc("#F1F6EA"), color=None, closePath=True)
    p.draw_line((70, 132), (440, 132), color=hexc("#DDE5D2"), width=1)
    text(p, 80, 120, "Alex Morgan Smith", 17, "#202020", False); rects.append(box(80, 120, "Alex Morgan Smith", 17, False))
    # 5 gold tab with a rounded corner, white words, on light grey
    p = page(); p.draw_rect(pymupdf.Rect(0, 0, 595, 842), fill=hexc("#F3F3F3"), color=None)
    sh = p.new_shape(); sh.draw_rect(pymupdf.Rect(60, 100, 300, 136), radius=None)
    sh.finish(fill=hexc("#9A7428"), color=None); sh.commit()
    p.draw_rect(pymupdf.Rect(280, 100, 330, 136), fill=hexc("#F3F3F3"), color=None)
    p.draw_sector((290, 136), (290, 100), 90, fill=hexc("#9A7428"), color=None, fullSector=True)
    p.draw_rect(pymupdf.Rect(270, 100, 291, 136), fill=hexc("#9A7428"), color=None)
    text(p, 72, 126, "Important Remarks", 20, "#FFFFFF", False); rects.append(box(72, 126, "Important Remarks", 20, False))
    # 6 horizontal colour gradient with white words
    p = page()
    for k in range(100):
        t = k / 99; c = (0.15 + 0.45 * t, 0.3 - 0.1 * t, 0.7 - 0.2 * t)
        p.draw_rect(pymupdf.Rect(60 + k * 4.4, 100, 60 + (k + 1) * 4.4 + 0.5, 170), fill=c, color=None)
    text(p, 150, 142, "Gradient Title", 22, "#FFFFFF"); rects.append(box(150, 142, "Gradient Title", 22))
    # 7 diagonal stripes with black words
    p = page(); sh = p.new_shape()
    for k in range(-40, 80):
        sh.draw_line((60 + k * 6, 100), (60 + k * 6 + 70, 170))
    sh.finish(color=hexc("#D6DCE4"), width=2); sh.commit()
    p.draw_rect(pymupdf.Rect(0, 0, 60, 842), fill=(1, 1, 1), color=None); p.draw_rect(pymupdf.Rect(460, 0, 595, 842), fill=(1, 1, 1), color=None)
    text(p, 120, 142, "Striped Background", 18, "#111111"); rects.append(box(120, 142, "Striped Background", 18))
    # 8 plain white, black words
    p = page(); text(p, 100, 120, "Plain text to remove", 14, "#000000", False); rects.append(box(100, 120, "Plain text to remove", 14, False))
    # 9 vertical gradient, dark words
    p = page()
    for k in range(70):
        g = 0.97 - k * 0.004; p.draw_rect(pymupdf.Rect(60, 100 + k, 460, 101.5 + k), fill=(g, g, 0.99), color=None)
    text(p, 120, 145, "Soft Shading", 20, "#2A2A60"); rects.append(box(120, 145, "Soft Shading", 20))
    # 10 grainy scanned paper with black words
    p = page()
    random.seed(4); W, H = 1200, 300
    im = Image.effect_noise((W, H), 18).filter(ImageFilter.GaussianBlur(0.7)).point(lambda v: 200 + (v - 128) // 4)
    im = Image.merge("RGB", (im, im.point(lambda v: v - 4), im.point(lambda v: v - 14)))
    b = io.BytesIO(); im.save(b, "JPEG", quality=90); p.insert_image(pymupdf.Rect(60, 100, 460, 200), stream=b.getvalue())
    text(p, 110, 150, "Scanned words", 18, "#1C1C24", False); rects.append(box(110, 150, "Scanned words", 18, False))
    # 11 a word between two words that stay
    p = page()
    text(p, 100, 120, "Keep", 14, "#000000", False, keep=True)
    text(p, 140, 120, "REMOVE", 14, "#000000", False)
    text(p, 210, 120, "Keep", 14, "#000000", False, keep=True)
    rects.append(box(140, 120, "REMOVE", 14, False))
    # 12 white words over a photo
    p = page(); b = io.BytesIO(); landscape().save(b, "JPEG", quality=90)
    p.insert_image(pymupdf.Rect(60, 100, 460, 375), stream=b.getvalue())
    text(p, 150, 300, "Over a photo", 24, "#FFFFFF"); rects.append(box(150, 300, "Over a photo", 24))
    return doc, rects
if __name__ == "__main__":
    import sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    import pdfedit as P
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    for w, name in ((True, "with"), (False, "without")):
        d, rects = scenes(w); flat, used = P.flatten_doc(d, "document"); flat.save(f"{name}.pdf")
    import json; json.dump([list(r) for r in rects], open("rects.json", "w"))
    print(f"{len(rects)} test pages made: with.pdf, without.pdf, rects.json")
