PDFEDIT  v1.6.4  (portable PDF editor for Windows and Mac)
==========================================================

A small, portable PDF editor: click any text to edit it in its original font, erase
areas, shrink, flatten and sanitize files, straighten scans and delete pages. Right-click
in Explorer to convert documents to PDF or combine several PDFs into one.

INSTALL (easiest)
  Download PdfEdit-<version>.zip from the Releases page, unzip it anywhere and
  double-click PdfEdit.exe. Nothing to install, no admin rights needed.
  Windows SmartScreen shows one "unrecognized app" warning the first time
  (the app is not code-signed): click "More info" then "Run anyway".
  After that it opens with no warning.

MAC (Apple silicon: M1 and later)
  Download PdfEdit-<version>-mac.zip from the Releases page, open it and drag PdfEdit
  to Applications. The first time, macOS says it can't check the app (it is not from the
  App Store): open System Settings > Privacy & Security and click "Open Anyway".
  After that it opens with no warning. PDFs can be opened from Finder too (right-click a
  PDF > Open With > PdfEdit).
  On a Mac: Command (⌘) in place of Ctrl, Control-click or a two-finger click for right-click.
  passwords.txt, settings.json, the fonts folder and updates are kept in
  ~/Library/Application Support/PdfEdit. Set As Default and the right-click menu are
  Windows only (on a Mac: Finder > Get Info > Open with > Change All).

RUN FROM SOURCE (optional)
  1. Install Python 3.12 (with Tk) from https://www.python.org
  2. pip install pymupdf pillow fonttools
  3. python pdfedit.py  [file.pdf]

USING IT
  Top bar: the PDF mark (click it for the File menu), Open, Save, Print, Undo, Redo, then the file's name and
  its size on disk (a long name loses its middle). Several PDFs can be open at once (Open lets you pick
  several): the name then shows how many and a small triangle; click it for the list of open PDFs, each
  with its size and a dot for unsaved edits; click one to show it, the cross on a row to close it, or
  Open another PDF. Ctrl+Tab and Ctrl+Shift+Tab go to the next and previous one. Each PDF keeps its own
  Undo, zoom, place and protection. Closing PdfEdit asks about each PDF with unsaved edits. On the right: the page number with the page's paper size
  (A4, Letter landscape, or its size) and, for scans and other pictures, their dpi. Click a size to switch
  between mm, cm and inches (remembered); point at it to see all three, and a scan's pixels. Then the zoom (- 100% + Fit; click the percentage for actual size, Ctrl+0; Fit shows the whole page, Ctrl+9. A PDF opens at Fit and stays fitted when you resize the window, until you zoom. A page larger than any paper, such as a scan saved at 72 dpi that is 1.9 m tall, or a scan larger than any scanner takes (a phone photo of a page kept at the photo's size, 38 x 51 cm), shows as the paper it is, e.g. "A4, enlarged 9.2 x", with its real dpi; it zooms quickly, as only the part in view is drawn, and Shrink and the picture tools treat it as that paper), Find (the magnifier, Ctrl+F) and the protection (click it for Document Properties).
  In a narrow window Open, Save and Print show their icons only, and the page number goes before the name does.
  The status bar at the bottom shows messages ("Ready" when there are none) and, on the right, unsaved changes
  or when the PDF was last saved.
  While a tool waits for the mouse (Add Text, Add Image, Erase, Smart Erase, Copy Area), a maroon bar over the top of
  the page says what to do, with Cancel (or Esc).
  The tools are in the panel on the left, by section (Edit, Whole document, Page, Security); the tool in use is
  marked. Pin (at the top of the panel) keeps it there; unpinned, it hides behind a thin maroon strip on the left
  edge: move the mouse to the strip and it slides in over the page, move away and it slides back (remembered).
  With a small window the mouse wheel scrolls the panel. Every page has 15 px of grey on each side (top,
  bottom, left, right) when zoomed in, and is centred when it is narrower than the window.
  File > Text Size changes the size of every text in PdfEdit: the bars, the panel, the notes, menus and windows.
  The top and status bars are only as tall as their text needs.

  - Move text or pictures: point at the border of the blue box around a text or picture (the
    pointer becomes a four-way arrow), press and drag it to the new place, let go. Pink lines show
    when it lines up with nearby text or pictures. Pictures keep their full quality. Esc cancels;
    Undo moves it back. (Scans and page backgrounds can't be grabbed.)
  - Transform pictures: right-click a picture > Transform. That picture is locked: its frame stays
    whatever the mouse passes over (other pictures are ignored) and shows handles. Drag any of the
    four corner handles to resize (the opposite corner stays, the proportions are kept), the round handle above
    it to rotate (the angle is shown; it settles on 0, 90, 180 and 270 degrees when close, Shift
    turns in steps of 15 degrees), or the picture itself to move it, as often as needed. Done, Esc
    or a click outside the picture finishes. The picture is not compressed again; each change is
    its own Undo step.
  - Crop pictures: right-click a picture > Crop, drag the handles on its edges and corners to the
    part that should stay (the rest is dimmed), then Crop or Enter; Esc cancels. Good for cutting
    off a date stamp on a photo. The kept part stays exactly where it was; the cut-away part is
    removed from the file. Undo brings it back.
  - Delete text, pictures or table frames: the blue box has a small trash bin on its top-right
    corner; click it to delete that text or picture. Point at a table (on its lines or an empty part
    of a cell) to frame the whole table: its bin removes the table's lines and shading, the text stays.
    (To remove a whole area with its text, use Erase.) Undo brings it back.
  - Right-click inside a blue box: Copy (the copy follows the mouse: click where it should go;
    text stays real text and also goes to the Windows clipboard), Paste (Ctrl+V) and Delete.
  - Right-click a picture for more (also a scan or a picture that fills the page, like a converted
    photo): Save as PNG (the picture as it shows, turned or cropped, its see-through parts kept, at
    its own resolution: a stamp or signature you cleaned up, to use again), Transform and Crop
    (above), and
    Remove Background, Greyscale, Black & White, Auto Enhance, Contrast, Brightness
    and Hue, for just this picture. A tool with nothing to set (Greyscale, Black & White, Auto
    Enhance) is done at once: Undo if you don't like it. The others open in the tool panel (see
    "Tools in the panel" under WHOLE DOCUMENT AND PICTURE TOOLS), where the picture gets a dashed
    frame and the page shows the change before you apply it. Right-click a scan in a longer PDF and
    they work on the scans of this page, all pages or the pages you type, and Clean Background is
    there too. These tools are only in the right-click menu, so they are clearly for pictures.
    Remove Background: makes the background of a picture see-through, e.g. the paper behind a
    scanned signature; the page behind it shows through. Strength (Gentle - Strong) sets how much is
    removed; a pale smudge round a stamp (faint colour spread over the paper, away from the ink) goes
    too; click the picture on the page on its background to remove a particular colour instead
    (a logo on a coloured box). Soft edges keeps ink smooth; "Also inside closed shapes" clears the
    middle of letters like o, a, e. The picture's pixels aren't changed (no quality lost) and other
    pages showing it keep theirs.
    Greyscale, Black & White: the picture in shades of grey, or black and white (a photo with
    uneven light, like a photographed signature, is evened out first so the paper stays clean).
    Auto Enhance: uneven light evened out on a photographed page or signature, a
    colour cast taken out (yellow indoor light, blue shade), then the best contrast and brightness,
    keeping each colour natural (a real photo keeps its light and shadows).
    Contrast, Brightness: either Auto (the app decides: Contrast stretches the
    picture from black ink to white paper; Brightness makes the paper white and lifts a dark
    picture) or the slider (Less - More, Darker - Lighter) to set it yourself.
    Hue: turns the picture's colours round the colour wheel; the slider is marked
    with colour names (the colour red becomes).
    Colorize gives the whole picture one colour instead (Red, Yellow, Green, Cyan, Blue, Purple);
    black-and-white and grey pictures always use it, e.g. Black & White, then Hue to make a
    signature's lines blue.
    These change only that picture on that page; Undo brings it back.
  - Copied pictures, tables and areas also go to the Windows clipboard, so they can be pasted in
    another PdfEdit window (another PDF, at the same size) or in other programs.
  - Ctrl+V with a picture copied in another program (a browser, the Snipping Tool, a picture file
    copied in Explorer) adds that picture, like Add Image. Otherwise it puts PdfEdit's last copy again.
  - Edit text: click any text on the page to change it: the words, font, size, colour and bold /
    italic / underline (for the whole text or selected words, as in Add Text). PdfEdit keeps the
    original font; if the font inside the PDF is missing letters you typed, it uses the same font
    from the fonts folder or Windows, or a similar free one (see fonts\README.txt).
  - Drag on an empty part of the page to move the view.

  EDIT
  - Add Text: click the button, click on the page where the text should sit (the lines snap to
    nearby text), type it and choose font, size and colour. The fonts the document uses most are
    at the top of the font list. Weights other than Regular and Bold have their own entry, as in
    Word (Suisse Int'l Medium, Inter Light); B gives that family's Bold. To make single words bold, italic, underlined or coloured, select
    them and click B, I, U or a colour. Afterwards it can be edited, moved and deleted like any text.
    The eyedropper next to More... takes a colour from the PDF: click it, then click the colour on the
    page (the button shows the colour under the mouse; Esc cancels). Picked colours are also kept in
    More...'s custom colours (empty for each PDF you open) so they are easy to use again.
    The text box shows the text in the chosen font and at the size it will have on the page at the
    current zoom. The up and down arrow keys change the font one by one and the text shows each one at
    once: on the font box (after choosing a font, or Tab to it: it then has a maroon outline) or in
    the open list, where pointing at a font with the mouse also shows it (a click or Enter keeps
    it; Esc or a click outside the list goes back to the font from before).
  - Add Image: choose a picture (PNG, JPG, GIF, BMP, TIFF, WebP): it follows the mouse at its real
    size; scroll to make it bigger or smaller, click where it should go. The hint bar shows the
    size of its ink in mm (its white margin not counted) on the page's real paper: a page of A4's
    shape but another size (a phone scan) counts as A4, so a stamp looks as big next to the text
    as on paper. The size comes from the scanner's dpi in the file (scan stamps at 600 dpi, crop
    them, keep them as PNG), or, if the file doesn't say, a usual one (a round stamp 40 mm across,
    a signature 50 mm wide). The size you place a stamp or signature at is remembered: the same
    picture comes in at that size next time, in any PDF. Other pictures without a real size come
    in at most half the page wide. Transparent backgrounds stay transparent. The picture is made as small as it can be
    without looking any different, without asking: sharper than 300 dpi where it is placed (such as
    a large phone photo placed small) it is brought down to 300 dpi (still sharp in print, and when
    made half as big again), then packed only as far as it still looks the same at that
    sharpness; it is never stored larger than its own file. Photos turned by the camera come out
    upright. Afterwards it can be moved, resized and deleted like any picture.
  - Copy Area: drag a box around anything on the page (a picture, text, a logo...): it is copied
    as one picture that follows the mouse; scroll to make it bigger or smaller, click where it
    should go. Ctrl+V puts it again, also on another page or in another PDF.
  - Erase: drag a rectangle; everything inside it (text, pictures, lines, links) is removed
    for good and filled with the surrounding colour.
  - Smart Erase: drag a rectangle; text, stamps, signatures, pictures and lines on top are
    removed and the background stays. Real text and pictures are removed with the background
    picture left untouched. On scans and flattened pages, the marks (dark, coloured or white, also
    white words on a coloured bar) are taken out of the picture and the background is rebuilt:
    patterns, stripes, lines and edges are continued from where they repeat nearby, flat colours
    and gradients are filled smoothly.
  - Remove Watermark: removes watermarks that PDF programs add over or under the page - marked
    watermarks (Acrobat and most tools), watermark layers, see-through text, pictures or lettering
    turned into shapes, and big pale slanted text like DRAFT. Choose the pages like in Delete:
    one page (3), a range (3-7), several (1, 4, 7-9), or all of them. A watermark that is part of
    a scanned picture can't be removed this way: use Smart Erase.
  - Blend: makes added stamps and signatures look part of the page. They are drawn as real ink
    is: where they cross text both stay visible, as on paper, with neither covering the other.
    Then each page becomes one picture at their sharpness, so text, stamps and signatures look as
    one, and nothing of the page as it was stays in the file. High is barely softened,
    Medium like a good scan, Low like a photocopy, Very low like a fax. Text can no longer be
    selected. Their backgrounds are left as they are: to take one away, right-click the stamp or
    signature and use Remove Background, where you choose the strength.

  PAGE
  - Organize: all pages side by side. Drag a page to move it (a maroon line shows where it goes;
    near the top or bottom the view scrolls). The page under the mouse shows Rotate Right and
    Delete at its top right. Ctrl + mouse wheel or the zoom buttons make the pages bigger or
    smaller; the wheel scrolls. Nothing changes until Done; Cancel or Esc leaves the PDF as it
    was, and Undo takes all of it back in one step.
  - Rotate Left / Rotate Right: turn the current page a quarter turn.
  - Auto Rotate: turns sideways or upside-down pages the right way up (this page or all pages),
    from the direction of the text, or for scans from the picture. Pages it can't judge (no text,
    pictures, or scripts like Russian-only text) are left as they are.
  - Deskew: straightens scanned pages that are slightly tilted (this page or all pages).
    The scan itself is not re-compressed, so no quality is lost.
  - Delete: delete one page (3), a range (3-7) or several (1, 4, 7-9).
  - Export: save pages as new PDF files - all pages, this page, or the pages you type
    (1-3, 5, 8-12) - as one PDF, one PDF for each range typed (here three files), or one PDF
    for each page. The file names say which pages are in them (report p1-3.pdf). PdfEdit
    asks before replacing a file. This PDF stays as it is; unsaved changes are included,
    and the new files keep its password and its title and author.

  WHOLE DOCUMENT AND PICTURE TOOLS
  The Edit section ends with tools for whole pages or the whole document: Greyscale, Black &
  White, Clean Background, Read Text and Shrink. Auto Enhance, Contrast, Brightness and Hue are in the
  right-click menu of a picture or scan.
  - Clean Background: scanned pages get pure white paper: yellowish or grey paper, dots and
    specks, fold lines, scanner shadows and scanner lines of faint colour speckles go. Text,
    punctuation, lines, stamps, logos and their colours stay, also light grey print such as a
    footer or small print (it is crisp, where shadows and smudges are soft). The grain of rough
    paper goes too, and on phone photos of pages the photo's noise and the soft shadow of a curled
    page. Black & White cleans the same way first, so these don't turn into black specks.
  - Missing fonts: when a PDF uses a font that is neither stored in it nor on your PC, PdfEdit looks
    for it on Google Fonts in the background and adds it to its fonts folder, so edits use it. A
    commercial font that isn't free (Times New Roman, Calibri, PMingLiU...) gets its free match
    (Tinos, Carlito, Noto Serif TC...). A small note says which font was added; otherwise nothing
    is shown. Only the font's name is sent, nothing from the document.
  - Find & Replace (Ctrl+F, the magnifier in the top bar, or right-click a word: Find "word"): opens in
    the panel. Every match on every page is found as you type, marked on the pages (the one chosen in
    orange) and listed with its page and line; Enter or the arrows go to the next one, Shift+Enter back,
    a line of the list jumps to it. Capitals don't count (unless Match case), Whole words skips "Ltda"
    when you look for "Ltd". Numbers and codes are found however they are written: 2450 finds 2,450.00,
    and an IBAN or account number typed without spaces finds it with spaces, dashes or dots. Full-width
    digits and signs of Chinese documents (１２３，：) count as ordinary ones, accents don't count
    (é = e), and a word broken over two lines (with or without a hyphen) is still found. It also finds
    text typed in form fields and comments, and hidden text: white on white, tiny, or covered by a
    shape (marked "hidden" in the list).
    Replace with (Ctrl+H): Replace changes this one and goes on to the next; Replace All changes them
    all. The new words are written in the text's own font, size and colour, every other letter stays
    where it was (justified spacing too), the rest of the words on that line move along, and a column
    further along (an amount) stays put; if a line now runs past the page's margin, you are told.
    Matches on scans and hidden text are left by Replace. Erase All removes every match for good (from
    the text, and from the picture on scans, as Smart Erase); it asks first. Undo takes any of these
    back in one step.
  - Read Text (Whole document, the Find panel, or Scan's "Read the text"): makes scanned pages searchable. Windows'
    own text reader (Windows 10 and 11, on this PC: nothing is sent anywhere) reads each word, and it
    becomes invisible text exactly over it: the page looks the same, and its text can be found, selected
    and copied, here and in other programs. Only scanned pages without text are read. Windows reads the
    languages installed in Settings > Time & language > Language & region: for Chinese documents add
    Chinese (Simplified) there once (with it, mixed Chinese and English pages are read). Printed text is
    read well; handwriting and stamps hardly or not at all. Not on a Mac yet.
  - Tools in the panel: a tool opens in the panel only when there is something to set or choose
    (Contrast, Brightness, Hue, Remove Background, Blend, or which pages: Greyscale, Black & White
    and Clean Background in a PDF of several pages); otherwise it is done at once and Undo takes it
    back. The panel widens to about a third of the window (more with a larger File > Text
    Size). The page in the middle of the view shows the change as you set it; zoom and scroll as
    usual (a picture changed from its right-click menu has a dashed frame). Hold "Hold to compare
    with the original" to see it as it was. Pages (whole pages, or a scan right-clicked): this
    page, all pages, or the pages you type.
    Apply (or Enter) makes the change; Cancel, Esc or "< Tools" closes it with nothing changed.
  - Auto Enhance (right-click): photos and pictures made to look better (uneven light evened out on
    photographed pages, colour cast taken out, then the best contrast and brightness).
  - Contrast (right-click): more or less contrast in scans and pictures (faded text darker, colours stronger):
    Auto (the full range, black ink to white paper) or the slider. With Auto each picture gets its own.
  - Brightness (right-click): scans and pictures lighter or darker, the same way; Auto makes the paper white and
    lifts dark pictures.
  - Greyscale: text, drawings and pictures become shades of grey (right-click: just the picture).
  - Black & White (right-click: just the picture): text and lines become pure black on white, pictures black and white - scans
    like a crisp photocopy, photos as fine dots (like a newspaper photo), with any text on them
    kept crisp. Light grey text turns solid black too, also next to dark text. A scan's paper is
    cleaned first (as Clean Background), so its grain and specks don't turn into black dots and
    light stamps stay whole. Files get much
    smaller, except with photos (fine dots take more room).
  - Shrink: one click, no questions. Fonts and file structure are compacted, then PdfEdit makes
    every picture as small as it can while it still looks the same: it tries stronger packing,
    compares each try with the original at the size the picture is shown (shapes and detail,
    flat colours, and smooth bars and gradients staying smooth, without bands or cloudy patches)
    and keeps the strongest that looks the same. Then each changed picture is checked once more
    where it sits on its pages, with whatever covers it or shows through it: if it looks
    different there, it goes back one step gentler until it looks the same. A picture that can't
    get smaller without changing how it looks is left as it is.
    Scanned pages are compacted first (often a tenth of their size): the text stays sharp in black
    and white at the scan's resolution (at most 400 dpi: a sharper scan, such as a phone photo
    of a page, is worked on at 400 dpi, which is faster and still sharper than print), while paper, shading and photos are kept at 150 dpi, and
    the colours of the ink are kept. Each compacted page is checked against the scan, and one that
    wouldn't look the same (a speckled logo, ragged bars) stays as the scan. Searchable text, notes
    and anything drawn on the pages stay as they were. Large scans are compacted on several
    processor cores at once.
    For a file that must fit a limit (an upload or email), use Flatten with a size.
    After Flatten or Shrink the window's title also shows the size the file will
    have once saved.

  SECURITY
  - Flatten: turn every page into a picture so nothing can be selected, copied or edited.
    Choose Standard (smallest), As current document (medium) or Lossless (best), or limit the
    result to a file size in KB or MB. Black-and-white pages are packed as scanners and fax machines
    do (CCITT Group 4) when that is smaller. A PDF made from text usually gets bigger when
    flattened: each page becomes a picture.
  - Protect (Security): two questions. Who can open it: anyone, or only with a password (one box;
    the eye shows what you typed). What others may do: print, copy text, edit, fill in forms. When
    something is unticked a second box appears, named after it ("Password to print:"): the password
    that allows it again (left empty: a secret one; Unlock in PdfEdit still lifts it for you).
    256-bit AES. Written when you save (Undo until then); the passwords can go into passwords.txt,
    so PdfEdit opens the PDF without asking. Flatten, Shrink, Blend and Undo keep the protection.
  - Unlock: removes the password and all restrictions when you save (no question: Undo until then).
  - Fill in forms: a PDF with form fields says so in a bar at the top (its cross closes it), and its
    fields are light blue. Click a text field to type in it (Tab: the next field, Shift+Tab back,
    Enter keeps it, Esc cancels; a click anywhere else keeps it too); a tick box or round choice is
    ticked with a click; a list shows its choices. Each answer is one Undo step, kept in the form
    itself (other programs show and change it). Right-click a field: Lock answers makes the form part
    of the page, so the answers can't be changed any more (before sending it back). Signature fields:
    sign with Add Image.
  - Sanitize (no question: Undo until you save): removes all hidden document information when you save: title, author, dates,
    program names, XMP data and the file ID.


  Undo / Redo work for every change until you save (up to 5 steps).
  Normal saves never add, remove or change the PDF's metadata (dates, author, file ID ...);
  only Sanitize does.
  Hover over any button for 3 seconds to see what it does.
  The window's title shows the file's name and its size on disk (as last saved).

FILE MENU
  - Open (one PDF or several) / Save / Save As
  - Print (Ctrl+P, or Print in the top bar): pick the printer, the pages, copies (collated or not), the size
    (fit the paper, actual size, or shrink only pages too large), the orientation (Auto
    turns each page to fit), colour, greyscale or black & white (as the Black & White
    tool makes it), and one or both sides. The right side shows each page as it will
    come out on the paper. Settings... opens the printer's own settings (paper tray,
    quality; Windows). PdfEdit remembers your choices.
    Windows: each page goes straight to the printer as a fine picture (300 dpi in colour,
    600 in greyscale and black & white). Mac: the pages go to macOS's own printing.
  - Scan (Windows): scan pages from your scanner or all-in-one printer (Windows' own scanner
    support, nothing to install). Pick the scanner, the glass or the feeder (also both sides),
    the paper (A4, Letter or Legal: only that area is scanned), Colour, Greyscale or
    Black & white, and the resolution (300 dpi is sharp and not too big; what your scanner
    can't do is greyed out). PdfEdit can straighten crooked pages, clean the background and make the
    file much smaller (compacted, as Shrink does with scans) as they come in. The pages
    go into a new PDF, into this one after the page you are on, or at the end. After each scan:
    Scan more or Done; Undo takes a scan away. A new PDF opens beside the PDFs already open
    (the list on the file's name), so this one stays as it is.
  - Document Properties (Ctrl+I): everything about the PDF - title, author, dates,
    security, pages, fonts and more.
  - Set As Default: makes PdfEdit the PDF app for your Windows user (opens Windows'
    Default apps page so you can confirm). PDF files then show the PdfEdit icon.
  - Right-click Menu (Convert / Combine): adds to Explorer's right-click menu
      Convert to PDF     - Word documents (needs Microsoft Word), text files and images
      Combine PDF files  - select several PDFs; put them in order, then Combine
    The results open in PdfEdit unsaved (several converted files all in one window, in the list
    on the file's name); save them only if you want to keep them.
    Images keep their full quality (a JPG is placed byte for byte). The page has the size the
    image's dpi gives it; when that dpi is missing or wrong (a page under 2 or over 17 inches) the
    image is fitted on A4 / Letter instead.
  - Text Size: the size of all text in PdfEdit (6 to 40, default 11; 13 on a Mac).

PASSWORD-PROTECTED PDFS
  - PdfEdit tries every line of passwords.txt (next to PdfEdit.exe) before asking.
    When you type a password you can tick "Remember this password" to add it there.
  - The lock indicator shows how the open PDF is protected and which password opened it.
  - passwords.txt is plain text: keep it private and don't share it with the app folder.

PORTABLE
  Copy the whole "PdfEdit" folder anywhere (USB stick, another PC).
  Everything is kept inside it:

    PdfEdit\
      PdfEdit.exe      <- the launcher
      pdfedit.py       <- the app
      PdfEdit.ico      <- icon for the window and for PDF files
      runtime\         <- its own private Python with PyMuPDF, Pillow and fontTools
      fonts\           <- extra fonts for editing text (optional, see README.txt inside)
      passwords.txt    <- your saved PDF passwords (created when you first save one)
      settings.json    <- text size and options (created when you change them)

  If you move the folder after using Set As Default or the right-click menu, PdfEdit
  updates those entries by itself the next time it starts.

UPDATES
  Once a day, the first time PdfEdit starts, it checks GitHub for a newer version.
  If there is one, it quietly downloads only the new pdfedit.py (checked against its
  checksum) and puts it in place after you close PdfEdit. Nothing is shown and
  nothing else changes: passwords.txt, settings.json, your fonts and the runtime are
  kept. The version before is kept as update\pdfedit-previous.py. (Mac: the app itself
  is never changed; the new pdfedit.py goes in ~/Library/Application Support/PdfEdit.)

REQUIREMENTS
  Windows 10 or 11 (64-bit), or a Mac with Apple silicon and macOS 12 or later.
  Microsoft Word only for converting Word documents to PDF.
  Don't put the folder in "Program Files" (the app must be able to write next to itself).

LICENSE
  PdfEdit is free software under the GNU Affero General Public License v3.0 (see LICENSE).
  It is built on MuPDF / PyMuPDF by Artifex Software (AGPL-3.0), Pillow (MIT-CMU),
  fontTools (MIT) and Python (PSF License). Their licence files are in the runtime folder.
