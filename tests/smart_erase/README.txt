Smart Erase tests (not part of the app or the release zip)

  python make_pages.py   makes the test pages: with.pdf, without.pdf (the right answer), rects.json
  python check.py        erases the words on every page (PNG and JPEG) and scores the result (lower is better);
                         before / after / right-answer pictures go to results/

All test content is made up. When a real document shows a problem, a look-alike page (same kind of background,
invented words) is added to make_pages.py and its name to NAMES in check.py; real documents are never kept here.
Score on 22 Dec 2026: 21.8 (see the per-page lines for where it stands).
