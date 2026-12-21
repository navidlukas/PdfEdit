# PdfEdit: notes for Claude

## Rules from the owner
- **Always ask before any push to GitHub.** Keep changes local until the owner says to publish.
  The owner often combines several updates into one release: when asked, list everything
  changed since the last release, then ask once before pushing.
- Raise `APP_VERSION` (top of `pdfedit.py`) only as part of an approved release push.
- Keep the owner signed in to GitHub in the built-in browser; never sign out.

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
- Normal saves must never add, remove or change metadata; only Sanitize does.
- Every pop-up uses the `Dialog` class (maroon frame, centred, follows File > Text Size).
- Tabs: Home (Add Text, Copy Area, Shrink, Convert to Greyscale, Convert to B/W, Remove Watermark), Erase (Erase, Erase Content),
  Page (Rotate Left, Rotate Right, Auto Rotate, Deskew, Clean Background, Auto Contrast, Delete), Security (Flatten, Remove Security, Sanitize). Tooltips live in `TIPS` (tab tips under "tab <name>").
- The owner often asks for a mock-up first: show it before changing the app.
