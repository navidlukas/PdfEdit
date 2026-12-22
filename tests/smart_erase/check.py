"""Score Smart Erase: erase the box on every test page (as made by make_pages.py, flattened: PNG pages, and the same
as JPEG pictures like a scan) and compare with the page without the words. Lower is better; pictures of each case
(before, after, right answer) go to the results folder. Run: python check.py [results folder]"""
import io, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..")); import pdfedit as P, pymupdf
from PIL import Image, ImageChops, ImageStat, ImageFilter
NAMES = ["hex", "bar", "band", "curve", "tab", "gradient", "stripes", "plain", "shading", "paper", "neighbours", "photo"]
def jpeg_copy(path):                                        # the same pages as JPEG pictures (200 dpi)
    d, out = pymupdf.open(path), pymupdf.open()
    for p in d:
        pix = p.get_pixmap(dpi=200); b = io.BytesIO()
        Image.frombytes("RGB", (pix.width, pix.height), pix.samples).save(b, "JPEG", quality=85)
        out.new_page(width=p.rect.width, height=p.rect.height).insert_image(p.rect, stream=b.getvalue())
    return out
def shot(page, clip):
    pix = page.get_pixmap(dpi=200, clip=clip); return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
if __name__ == "__main__":
    os.chdir(HERE)
    outdir = sys.argv[1] if len(sys.argv) > 1 else "results"; os.makedirs(outdir, exist_ok=True)
    rects = [pymupdf.Rect(r) for r in json.load(open("rects.json"))]
    total = 0
    for kind in ("png", "jpeg"):
        load = (lambda f: pymupdf.open(f)) if kind == "png" else jpeg_copy
        w, wo, orig = load("with.pdf"), load("without.pdf"), load("with.pdf")
        for i, (name, r) in enumerate(zip(NAMES, rects)):
            t = time.time(); P.erase_content(w, i, r); t = time.time() - t
            clip = r + (-20, -20, 20, 20)
            a, b, o = shot(w[i], clip), shot(wo[i], clip), shot(orig[i], clip)
            diff = ImageChops.difference(a, b).convert("L")
            mean = ImageStat.Stat(diff).mean[0]
            worst = ImageStat.Stat(diff.filter(ImageFilter.BoxBlur(4))).extrema[0][1]   # the worst visible spot
            total += mean + worst / 10
            print("%-5s %-10s mean %5.2f  worst %5.1f  %.2fs" % (kind, name, mean, worst, t), flush=True)
            sheet = Image.new("RGB", (a.width, a.height * 3 + 8), "red")
            for k, im in enumerate((o, a, b)): sheet.paste(im, (0, k * (a.height + 4)))
            sheet.save(os.path.join(outdir, f"{kind}_{name}.png"))
    print("SCORE %.1f" % total)
