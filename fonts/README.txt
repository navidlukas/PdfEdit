PdfEdit fonts folder
====================

Put font files here (.ttf, .otf, .ttc, .otc). Subfolders are fine, e.g. fonts\Inter\Inter-Regular.ttf.

When you edit text, PdfEdit looks for a font in this order:
  1. The font stored inside the PDF (only if it really contains every letter you typed)
  2. This fonts folder, then C:\Windows\Fonts and your per-user Windows fonts folder
     (same font family, closest weight: Regular, Medium, Bold ... and italic)
  3. A similar free font from this folder (see SUBSTITUTES at the top of pdfedit.py),
     e.g. Inter for Suisse Int'l, Liberation Sans for Arial, Carlito for Calibri
  4. The built-in standard PDF font (Helvetica, Times or Courier)

Tips
  - Download the separate weight files (Inter-Regular.ttf, Inter-Bold.ttf ...), not the
    single "variable" file: a variable file only gives the default (usually Regular) weight.
  - Only add fonts you are allowed to share if you pass PdfEdit on to others.
    Fonts under the SIL Open Font License (OFL) or Apache license are fine.
  - Restart PdfEdit after adding fonts.

Good free fonts to start with
  Liberation Sans / Serif / Mono   same letter widths as Arial / Times New Roman / Courier New
  Carlito, Caladea                 same letter widths as Calibri, Cambria
  Inter                            close to Suisse Int'l, SF Pro
  Montserrat, Jost, Nunito Sans    close to Gotham / Proxima Nova, Futura, Avenir
  Noto Sans, Noto Sans Arabic      for other languages
