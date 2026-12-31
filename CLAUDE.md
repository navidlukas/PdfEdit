# PdfEdit: notes for Claude

## Rules from the owner
- **Push to GitHub only when the owner says so.** Keep changes local until then; he often combines
  several updates into one release. When he says push, push straight away: no list of changes and
  no question first.
- Raise `APP_VERSION` (top of `pdfedit.py`) only as part of an approved release push.
- Keep the owner signed in to GitHub in the built-in browser; never sign out.
- **Keep the code lean, clean and accurate.** No duplicate loops or functions, no dead code, unused
  imports or variables, and no leftovers (old names, stale comments). Reuse an existing helper before
  writing new code; when two places do the same thing, merge them into one. After every change:
  `pyflakes pdfedit.py` and `vulture pdfedit.py --min-confidence 60` must be clean (apart from fontTools /
  ctypes attributes and Tk's `report_callback_exception`), and no block of code may be repeated.
- **Every fine detail matters; no sloppy work.** Keep the whole app consistent in style, sizes, shapes, spacing and
  behaviour: menus, panels, bars and windows share the same row heights, insets and gaps, all following Text Size.
  The tool panel is the reference (rows a button tall, icon 10 px in, 11 px before the words, 12 px margins). Check
  alignment to the pixel in the running app's screenshots, at the normal and a larger Text Size, before handing over.
- **Stable, small and fast first.** Don't add code for differences nobody can see (e.g. a 1-2 px margin
  difference on a page a fraction of a point narrower than the others): explain it instead.

## How releases work
- `.github/workflows/release.yml` runs on every push to `main`. When `APP_VERSION` has no
  release yet, it takes the latest release's `PdfEdit-*.zip`, swaps in `pdfedit.py`,
  `README.txt`, `LICENSE`, `PdfEdit.ico` and `fonts/README.txt`, and publishes
  `PdfEdit-<version>.zip` plus a `.sha256` file. Pushes without a version change publish nothing.
- Claude's sessions cannot create releases through the API; the workflow does it.
- Update the version line at the top of `README.txt` together with `APP_VERSION`.

## Never commit
- `passwords.txt`, `settings.json` (the owner's private data)
- `runtime/` (bundled Python; it ships only inside the release zip)
- Fonts in `fonts/` other than `README.txt` (the owner's Suisse Int'l fonts are commercial)

## The app
- Single file `pdfedit.py` (Tkinter + PyMuPDF), run by `PdfEdit.exe` as
  `runtime\pythonw -I pdfedit.py`. Windows only; licence AGPL-3.0 (MuPDF).
- Normal saves must never add, remove or change metadata; only Sanitize does. `save` writes a temp copy, then puts
  it in place: if that fails (the file open in another program, a full disk) the PDF stays open with its edits,
  unsaved, and no temp file is left. Settings are written whole, then put in place (`save_setting`).
- Shared helpers (use them, don't repeat their code): a tool starts with `if not self.tool_ready(): return`;
  `self.checkpoint()` before a change (for Undo); `self.progress_to(title)` for progress text (while a job runs, clicks
  and keys wait: `busy`, a grab on the status line with its bindings off, `not_busy` once nothing calls it; `on_close` waits too);
  `self.page_changed(i)` after editing page i; `d.show(focus)` opens a pop-up; `self.footer(d)` holds its buttons;
  `self.this_or_all(...)` asks this page / all pages; `self.page_job(title, fail, job)` runs a page tool (puts the document back on an error); `drawn_png` / `draw_path` draw icons and shapes;
  `change_page_pictures` / `change_picture` edit page pictures / one picture; `transform_picture` moves / resizes / rotates one drawing of a picture and `crop_picture` crops one (both through `wrap_drawing`)
  (`item_quad`: its outline on the view, turned with it);
  `picture_pixels` / `set_soft_mask` read a picture's pixels / store its see-through mask; Remove Background
  (`background_alpha`) also removes pale smudges: faint tint in patches broader than 1/`BG_SMUDGE` of the picture,
  away from strong ink (`BG_STRONG`); `paper_tone` / `even_light` even out uneven light; `colorize` (Hue); `hist_at` (a tone from a histogram); `tone_levels` / `adjust_tones` (Contrast, Brightness), `auto_enhance`;
  fonts: the font list's names are `list_name` (a family, or family + weight for weights other than Regular / Bold: `weight_step`), kept as each index entry's `listname`; `font_for(listname, bold, italic)`;
  Add Image's size (`place_picture`, `file=True` for a chosen file): `real_paper` (an odd page of an office paper's shape
  counts as that paper, scaled), `ink_box` (the ink, not the margin), remembered by `picture_key` in "stamp_sizes"
  (`REMEMBERED`), else a scanner's dpi (`read_picture`'s `scanned`), else a stamp / signature file (`STAMP_PAPER`) at
  `STAMP_MM`; the hint shows the ink's mm (`ink_size`).
  `read_picture` / `picture_stream` read and store an added picture (at most `ADD_IMAGE_DPI` where placed, then `smart_level` at `ADD_LEVELS`, never more than its own file); `set_page_stream` / `stream_use` change a page's drawing;
  `redact(page)` removes covered lines. Every redaction goes through `apply_redactions(page, ...)`: MuPDF's rewrite drops
  "w", so text made bold by outlining its letters (`Tr` 1/2/5/6, Chinese forms) turned bolder page-wide; on such pages
  each "w" first becomes an ExtGState (`_line_width_state`), which survives. `edit_span` lays new text with the run's
  real tightness (`_spacing_of`: kerning / justification shared out). `underline_marks` skips box tops (upright sides).
  Fonts: `same_family` (cut-off names match; a CJK font's ...ExtB is not the font). The edit box (`rich_box`): typed
  letters take the style of the letter before the cursor, or of the selection typed over (`follow`).
  Smart Erase on pictures (`_clean_image`): `_ink_mask` finds the words (strokes darker or lighter than the background
  round them, stronger than its patterns), `_rebuild` fills the hole: `_pattern_shifts` finds where the background
  repeats (one copy for the whole hole if one fits, else close-matching pieces only, `COPY_MATCH`), else a smooth fill
  from a narrow band round the hole; then a smooth colour correction. Tested against pages without the text: text on
  patterns, bars, bands, tabs, gradients, stripes, shading, paper, a photo, and a word between words (PNG and JPEG).
  The owner keeps Smart Erase tests out of the project: nothing about them, or from the documents he shares, goes to GitHub. `near_outline` / `point_in`: the mouse on / in a (turned) frame. `picture_corners(page, pic)`: a picture's corners as shown
  (`item_quad` on the view); Save as PNG (`save_png`, right-click) writes `shown_picture` (turned / mirrored / stretched as
  shown: quarter turns exactly, other angles smoothly), see-through kept. Transform / Crop lock one picture (`self.locked`, `lock_picture` / `unlock`,
  handles from `grip_at` / `knob_at`); hovering shows only the frame and bin. `show_hint(tool, text, ok, cancel)`: hint bar; `say(text, ms)`: the status bar (`self.status`, "Ready" when empty).
  Tools in the panel: `edit_panel(title, sub, i, build, run, apply, pic, pages)` opens a tool in the panel (30% wide,
  `EDIT_SHARE`, grows with Text Size; Cancel then Apply at the bottom); the page shows the change via `preview_copy`
  (a one-page copy, pictures at screen size) and `page_shown(i)`; `end_edit()` closes it (also any `checkpoint`,
  another tool, Undo, a new document; `e.click` gets clicks on the page, `e.on_pages` hears the Pages choice, `e.main` is
  the main button). `picture_tool(kind, i, pic)`: Auto Enhance, Contrast, Brightness, Greyscale, Black & White
  (`picture_change` / `pages_change`); also `hue`, `remove_background`, `clean_background`.
  `change_page_pictures` plans each picture (`picture_plan`) and changes it (`changed_pixels`) on several cores (`Workers`,
  `_w_change`) when the change is a module function and there are `HEAVY_JOBS` pictures (or 2 of `HEAVY_PIXELS` together) (closures, e.g. Contrast, stay here);
  `detect_skew` searches roughly on a half-size copy, finely at full size.
  `run_on_pages(...)` applies a page tool (Undo, message); `picture_sub`, `reset_link`, `edit_slider`, `icon_image`.
  Windows: `Slider` (marked slider, any range; `.on = False` greys it out; `text=` shows words in place of the number), `self.chip` / `self.paint_chip` (choice buttons), `self.section(d, name)`,
  `self.change_one_picture` (apply + Undo).
  Zoom: `set_zoom(f)` (a factor, None 1:1, "fit": `fit_zoom(i)` in `view_space()`; limits 0.3-5 widened to Fit); a document opens at Fit and `fit_again`
  keeps it fitted when the app window's size changes (`fitted`, `fit_size`; also as the page view settles just after, `fit_view`, `fit_at`; not before it is on screen) until `set_zoom`; a page over
  `RENDER_MAX` pixels at the zoom is drawn only round the view (`self.imgs[i][3]`: the drawn part's offset, used by
  `draw`, `show`, the smooth zoom and the moved copy). A page over `PAPER_MAX` (larger than A0), or a scan over `SCAN_PAPER_MAX` (larger than A3: a phone photo kept
  at its own size), stands for the office paper within 2 % of its shape, else A4 (`real_paper`, `paper_scale`): pictures' dpi in `picture_plan`, `image_items`, Shrink's scans and page
  check, and the top bar's dpi are on that paper.
  Page layout: `_layout` (used by `draw` and the smooth zoom): `PAGE_MARGIN` (15 px) of grey on every side of a page
  where it reaches the edge of the page view (`self.cv`, right of the tool panel); centred when narrower.
  The scroll area is at least the window (a short page stays put); while the hint bar shows, the pages start below it. `relayout()` when that space changes (a tool opened in the panel, Text Size);
  scrollbars float over the view's edges only while there is more to see (`scrolled`); `draw_shadows`: the pages' soft shadow.
  `view_to(x, y)` scrolls to a point; `reset_keep_view()` redraws (also Undo / Redo) with the view kept to the pixel.
  `pdf_size(doc, password)` measures on a copy: never save the open document with garbage collection to
  measure it (that renumbers its objects, and found pictures keep the old numbers).
- Every pop-up uses the `Dialog` class (maroon frame, centred, follows File > Text Size).
  Its look comes from `theme_window` as it opens (white body, warm greys, thin-outlined boxes, maroon ticks):
  put buttons in `self.footer(d)` (right-aligned, main button first) and mark the main one `b.primary = True`;
  the others are filled `BUTTON_BG` (Windows draws no outline round a Tk button).
  Colours live in one place (`TEXT`, `MUTED`, `BORDER`, `SOFT_BG`, `LINE`, `DIALOG_COLOR`, `HOVER_BG`, `BUTTON_BG`, `BG`, `PILL_BG`).
- The look is the owner's design "A" (quiet, light), slim: a white top bar (`layout_bar`, `size_bar`): its words are
  the chosen Text Size, heights come from a line of it (`line`, `icon_px`, `btn_h`: a line + 12 px; the bar 10 px more;
  the status bar a line + 6 px), spaces are screen pixels (`bar_px`): the PDF mark `brand` (File menu with icons, spaced as the tool panel by `size_menu`: Tk on Windows sizes a row by its picture, so the icon's picture carries the row height and insets, trailing spaces the keys' margin), Open / Save / Print
  (words drop when narrow), Undo / Redo, the file's name and size `name_cv` (`fit_text`); on the right `page_lbl`,
  `size_lbl`, `dpi_lbl`, the zoom pill (`draw_zoom`), Find, the protection (`lock`, `show_lock`). The status bar
  (`sbar`: `status`, `saved_lbl` by `show_saved`). Buttons there and in the panel are `PillButton`s (rounded, icon and /
  or words centred by their capitals with `text_lift`; `set_on` marks a tool in use, soft maroon in the panel);
  `icon_photo` keeps icons. The owner found the floating design (bars and cards over the page) clunky: don't bring it back.
- Tools: the panel on the left (`build_tools`, `size_tools`, `TOOL_SECTIONS`; no search box: the owner removed it).
  Pin (`toggle_pin`, "tools_pinned" in Settings) keeps it packed beside the pages (`place_tools`; also while a tool is
  open in it: `panel_held`); unpinned it hides behind the maroon `edge` strip (`TOOLS_EDGE`) and slides in over the page
  (`show_tools`, `slide_tools`, `watch_tools`: the mouse on the strip counts as inside, else it slid in and out over
  and over; `hide_tools`; `tool_pick` hides it before a tool starts). Section names: plain bold maroon (`TITLE`) at the Text Size (the owner chose it: cleaner than capitals or a line). Sections: Edit (Add Text, Add Image, Copy Area, Erase, Smart Erase, Remove Watermark, Blend), Whole
  document (Greyscale, Black & White, Clean Background, Read Text, Shrink), Page (Organize, Rotate Left, Rotate Right, Auto Rotate,
  Deskew, Delete, Export), Security (Flatten, Protect, Unlock, Sanitize). Picture-only tools (Remove Background, Auto Enhance, Contrast, Brightness,
  Hue; Greyscale / Black & White for one picture) are only in a picture's right-click menu; on a scan (`covers_page`)
  they offer the pages choice (scans only) and Clean Background is added. Icons: `TOOL_ICONS`. Tooltips live in `TIPS` (section tips under "section <name>").
- Several PDFs open (`self.files`: a dict of `DOC_STATE` each, `self.cur` the one shown; `add_document` opens one
  beside the others: Open (several), Finder, Convert's results, a new PDF from Scan; `switch_to` / `next_document`
  (Ctrl+Tab), `leave` (a field being typed kept, Erase / a panel tool / Organize end) and `stash` before,
  `show_document` after; `close_document`; `same_file` compares paths (Windows: case); Save As refuses a PDF open beside; `on_close` asks about each with unsaved edits through `keep_or_drop`).
  The top bar's name is `name_cv` (`paint_name`: name, with several open their number and a triangle, then the size;
  the size goes when there is no room); a click lists them (`file_list`: rows a button tall as the File menu, tick,
  size, a dot for unsaved, a cross to close, Open another PDF). With one PDF open the bar is as before, to the pixel.
- Organize (`organize`, `Organizer`): a canvas of its own over the page view, under the hint bar (Cancel, Done:
  `organize_done`, one Undo; `doc.select` keeps fields, links and bookmarks), the panel not used. `order`: [page,
  quarter turns]; cards fit each page in `box` (`BOX`, Ctrl + wheel / the zoom buttons via `set_zoom`); the page under
  the mouse shows Rotate Right and Delete (`ACTIONS`, `buttons`); drag with a see-through `ghost`, the maroon line,
  scrolling at the edges. Pictures are drawn as they come into view (`show`: only the rows near the view, the others'
  pictures dropped; `page_sizes` read once; `at` works out the cell under the mouse): an 800-page PDF stays quick. `end_edit` and `cancel_mode` close it.
- A tool opens the panel (or asks) only when there is something to set or choose; otherwise it is done at once and
  Undo takes it back (Greyscale / Black & White / Auto Enhance on a picture, page tools on a one-page PDF, Unlock, Sanitize).
- The owner often asks for a mock-up first: show it before changing the app.
- Print (File > Print, `print_pdf`): settings on the left, the page on its paper on the right (`print_place` places a page
  in the printable area for Fit / Actual / Shrink, `turned` for landscape, `print_landscape` for Auto). `printers`,
  `printer_info`; Windows: `printer_setup` (DEVMODE, also the printer's own Settings window), `setup_with`,
  `print_pages` draws each page to the printer DC in bands (`PRINT_DPI`, `PRINT_BAND`), copies sent by PdfEdit;
  Mac / Linux: a PDF of the pages to `lp`. `pages_choice` is the Pages section of the panel, Print and Export (`chosen.ranges()`: each part typed).
  Export (`export_pages`): one PDF / one per range / one per page, named with `page_runs`, saved with `save_pdf`.
  Find & Replace (`find`, panel via `edit_panel` with run None and cancel "Close"; Ctrl+F / Ctrl+H, top-bar magnifier,
  right-click `word_at`): `find_index(page)` (letters with boxes and kinds: text / hidden / scan / field / comment;
  hidden: invisible, white on white, under `FIND_TINY`, or under a later opaque shape by `seqno`), `find_in` (in `reading_order`: top to bottom, left to right as shown; folded by
  `_folded`; with a digit, `FIND_SEPARATORS` ignored; hyphenated words joined), `match_boxes`, `match_line`,
  `replace_matches` (only the matched letters rewritten, others in place, the rest of the words on the line moved
  along with `laid_out`, a far column kept), `erase_matches`; `draw_marks` puts see-through marks over the pages.
  The panel searches a few pages at a time (`more`); a change reopens it (`at`, `note`), Undo in one step.
  Fill in forms: `page_fields(i)` (cached in `self.fields`, fillable kinds), `field_at`, `widget(page, xref)` (keep the
  page while using a field), `fill_field` (an Entry / Text over the field, `self.filling` keeps it on a click or a
  redraw; tick boxes, radios with their group, lists as a menu), `lock_answers` (`doc.bake` widgets only); the
  fields' tint in `draw_marks`; the hint bar on opening (`show_hint(..., cancel=None)`: a cross that closes it).
  Protect (`protect`, `PERMS`): who can open it (anyone / a password) and what others may do; the unticked get a
  password box named after them (empty: a secret one); a plain copy, the protection kept as `self.password` and
  `self.limits` (owner password, permissions; `limits_of` on opening a restricted PDF) and written by `save_pdf`, so
  Flatten / Shrink / Blend / Undo (fresh copies) keep it; each Undo copy carries its own; `remember_password`.
  Read Text (`read_text`, `ocr_pages`): `OCR_SCRIPT` (Windows.Media.Ocr through PowerShell, `run_ocr` / `run_powershell`,
  lines as they come), `ocr_languages` (asked once), `needs_text`, `add_text_layer` (invisible "china-s" text sized to
  each word, turned with the page). Windows only; tests replace `run_ocr`. `unturned(page)`: the page box pictures'
  boxes are in (a turned scan is a scan).
  Scan (File > Scan, Windows only, `scan`): `run_scan` runs `SCAN_SCRIPT` (PowerShell + WIA, `POWERSHELL` as for Word)
  for the scanner list (its sources and each source's resolutions: greyed out with `paint_choices`, as in Print) and the
  pictures (the scanner's own format, BMP if it names none; feeder one page per transfer, as some refuse 'all';
  only the `SCAN_PAPERS` area, placed by the scanner's registration; pages sized from the resolution it reports using); `scan_pages` makes the pages (Deskew, Clean Background, Black & White as chosen). The window
  always opens on Glass with Straighten and Clean unticked (only scanner, paper, colour and resolution are remembered).
  Scanning and making the pages run in the background (`in_background` in `scan`: progress in the window, closing waits;
  the job never touches Tk).
  The scanner itself can't be tested here: tests replace `run_scan` with invented pictures.
  The top bar's `page_lbl`, `size_lbl`, `dpi_lbl` come from `page_info` (paper
  name, size, dpi, a scan's pixels) via `show_page_info`: a size without a paper name shows in `size_unit` (`SIZE_UNITS`,
  `page_size`; a click goes mm, cm, in, saved as "size_unit"; `size_tip` lists all three), kept per page in `self.infos` (cleared with the other per-page finds). `add_tip` also takes a function. `set_title`: name and size on disk (`nice_size(n)`: KB up to 1 MB, as every size in the app);
  after Flatten / Shrink `size_when_saved(size)` adds the size once saved (`new_size`, cleared by `snapshot`).
- Shrink (`shrink`): one click, no window (`shrink_smart`): fonts subset, scans compacted (`compact_scans`), then each
  other picture packed by `smart_level` (in `Workers`, `_w_smart`): the strongest of `SHRINK_LEVELS` that `looks_same`
  as the original, else left as it is; then each changed picture's areas on its pages (`image_items`' places) are
  rendered before / after: one that doesn't look the same goes one level gentler, or back (`restore_picture`). `looks_same(orig, new, size)`: SSIM of the worst 1% of 8 x 8 squares
  (`SAME_SSIM`) at the shown size (`SAME_DPI`); calm squares' colour (`SAME_COLOUR`); smooth artwork without bands
  (`SAME_STEP`, judged at the new picture's own size). Flatten's limit uses `size_box` (KB / MB, the unit as
  `nice_size` would show the file; `SIZE_HINT`).
- Blend (`blend`, panel): `blend_pages(doc, pages, level)`: `draw_as_ink` first (each stamp / signature, ink on light
  paper by `_ink_on_paper`, not scans: its picture moved with `xref_copy` to a new object, its own a Form drawing it with
  /BM /Multiply, as real ink crosses print), then each page one picture at a share of `picture_dpi` (the real
  document's, also for the preview copy), blurred, grain, JPEG (`BLEND_LEVELS`: High, Medium, Low, Very low). It never
  touches backgrounds: the owner removes them with Remove Background, whose strength he chooses.
- Compact scans (`compact_scans`; Shrink, Scan's "Make the file much smaller"): MRC. `mrc_layers` splits a scan into
  ink (`_ink_cut`: half the local contrast; light ink on dark grounds over `MRC_DARK`), background (`_mean_of` fills under
  the ink; `MRC_BG_DPI`) and ink colours (`MRC_CELL`); a scan over `MRC_MAX_DPI` is reduced to it first; photos (`_photo_boxes`) stay in the background. `mrc_parts` packs
  them (in `Workers`), `_store_mrc` turns the scan picture into a Form drawing them in its square (drawing order, OCR
  text, notes kept), only if smaller; `mrc_parts` keeps a scan whose rebuilt layers don't look the same
  (`looks_same` at `MRC_BG_DPI`, `MRC_SAME`). A scan: one picture covering `SCAN_COVER` of the page (`image_dpi` too).
  `jpeg_bytes` and `image_object` are shared with Shrink and Flatten.
- Clean Background (`_clean_scan`): ink is darker than `CLEAN_INK`, or up to `CLEAN_LIGHT` when crisp (`CLEAN_CRISP`:
  light grey print, where shadows and smudges are soft); faint streaks must be nearly unbroken (`CLEAN_STREAK`), so a
  row of light letters is no streak; grey with no ink core near it (paper grain, a photo's noise, a curled page's soft
  shadow) is paper; at 250 dpi and more a crisp mark must be a stroke (`_strokes`: 8 of 25 dots round it), as must B&W's
  `_faint_ink`. Coloured pixels stay, except a scanner line of colour noise (light speckles of mixed colours filling
  `CLEAN_NOISE` of 1.5 cm of a row or column, 2 mm from real ink; `_spread` = how coloured). Masks are widened with `_grow` (separable box blur, as MaxFilter but fast at any size). Photos in scans can still
  lose light areas (a light shirt): not handled yet. Black & White cleans a picture of ink and paper this way before
  its cut (`_bw_image`), so grain and specks don't turn black and light stamps stay whole.
- Fonts from the internet (`fetch_fonts` on opening, in the background; Google Fonts only, `FONT_WEB`: its CSS API gives
  TrueType files to an unknown program): `missing_font_names` (not embedded, not the standard 14), `web_families` (the
  name split as Google names it, then its stand-in from `SUBSTITUTES`: Arimo, Tinos, Carlito, Noto CJK...),
  `fetch_web_font` (closest weight, checked to be that family) into `FONT_DIRS[0]`; "font_lookups" in Settings (a name
  not found is tried again after `FONT_RETRY_DAYS`); `reindex_fonts`; `toast` shows what was added. Only the name is sent.
- `drop_key` falls back to null where deleting doesn't hold (the trailer of a file with an XRef stream): Sanitize
  relies on it to remove the Info dictionary.
- Black-and-white pictures (Flatten's `flatten_page_jpeg`, Shrink's `encode_image`): `g4_pack` (CCITT Group 4)
  or Flate, whichever is smaller. Black & White on a picture of ink and paper (`_bw_image`): one cut for the whole
  picture, plus `_faint_ink` for light text judged against the paper next to it (`BW_FAINT`, `BW_NEAR`, `BW_TOWARDS`);
  a photo (`_mid_tones` above `BW_PHOTO`, also with its light evened out) gets `_photo_bw`: fine dots at `BW_DPI`, text
  in it (`BW_BLOCK` squares of plain dark and light) cut cleanly. Flatten to a size searches the levels from `BW_FROM_DPI` first (below it text pages
  are 16 greys, which can be larger).
- Mac (Apple silicon) uses the same `pdfedit.py`; Windows behaviour must stay exactly as it is. `MAC` flag;
  `DATA_DIR` (Mac: ~/Library/Application Support/PdfEdit; Windows: `APP_DIR`) holds passwords.txt, settings.json,
  fonts\ and update\; `MOD` (Command / Control) for key bindings, `keys(text)` turns "Ctrl+S" into "⌘S" in shown
  texts, `WHEEL` evens out wheel steps; right-click is `<Button-2>` / `<Control-Button-1>` there.
  `MacButton` stands in for `tk.Button` on a Mac (Tk there ignores button colours); `_theme` leaves ticks to macOS.
  `mac_pasteboard` (clipboard), `use_font_file` (private fonts, also Windows), Finder opens PDFs via `open_documents`.
  `mac/pdfedit_mac.py` starts the app and runs the newest pdfedit.py (the app's own, or an update in `DATA_DIR`);
  `mac/build.sh` builds PdfEdit.app with PyInstaller (same package versions as Windows) and signs it ad hoc;
  `mac/test_mac.py` tests on GitHub's Mac runner (`.github/workflows/mac.yml`, branch `mac`: screenshots as
  artifacts, invented test PDF only); `release.yml` adds `PdfEdit-<version>-mac.zip` to each release. GitHub's
  Apple-silicon runners are often full: a run may wait or fail with "not acquired"; just run it again.
