# Limitations

- Captures do not include menus drawn with Slate (the editor's own UI, menus and dialogs): the
  screenshot comes from `HighResShot`, which renders the scene only. `hide_ui` is therefore a
  no-op.
- `HighResShot` is asynchronous; a capture is `pending` until its file appears.
- `compare` reads PNG files of 8 bits per channel (gray, gray with alpha, RGB, RGBA), not
  interlaced and not palette based. Other PNGs give exit code 2.
- `compare` reads whole images in memory (at most 64 million pixels and 256 MB per file) and is
  written in pure Python, so very large images take seconds.
- The default tolerance (8 of 255) and limits (0.1 %, 64 px, 0.5) are starting values that have not
  been validated on real captures.
- Captures do not record `state`, `seed` or `profile`; the `.c4.json` record leaves them empty and
  has no `sha256` because the image does not exist yet when the record is written.
