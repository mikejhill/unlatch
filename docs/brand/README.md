# Unlatch Brand

<!-- markdownlint-disable MD033 -->
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="wordmark-dark.svg">
  <img src="wordmark-light.svg" alt="Unlatch" width="320">
</picture>
<!-- markdownlint-enable MD033 -->

The mark is an open padlock: the shackle has swung free of a brass body on a
deep navy tile. It says what the tool does (a held file is let go) and stays
legible at 16 pixels, where the brass body and the keyhole still read.

## Name

**Unlatch** is the verb the user wants: undo whatever latch keeps a file from
being deleted, renamed, or moved. It is short, pronounceable, and free on PyPI
and GitHub.

## Assets

| File | Use |
| --- | --- |
| `icon.svg` | Editable square master; the source of every other file |
| `wordmark-light.svg`, `wordmark-dark.svg` | Icon and outlined lettering for light and dark surfaces |
| `icon-16.png` through `icon-512.png` | Transparent pixel exports |
| `wordmark-light.png`, `wordmark-dark.png` | Transparent 2x raster wordmarks |
| `unlatch.ico` | Multi-size Windows icon (16 to 256 px, PNG frames) |
| `../../src/unlatch/assets/unlatch.ico`, `unlatch.svg` | Packaged runtime copies used by the window and the Explorer menu |

## Design Rules

- Navy tile: `#1B2A4A`; brass body: `#F2B33D`; shackle: `#EEF2F8`.
- Wordmark ink: `#1B2A4A` on light surfaces, `#EEF2F8` on dark surfaces.
- Keep 4 units of clear space around the 64-unit icon (the tile already
  includes it).
- Use the icon alone below a 160-pixel wordmark width; minimum icon size is
  16 pixels.
- Scale proportionally; do not stretch, rotate, recolor parts, or add effects.
- The lettering is Segoe UI Semibold, outlined, so the files render without
  installed fonts.

## Regenerating

SVG is authoritative. Edit `icon.svg`, then run:

```powershell
uv run poe brand
```

This rewrites every PNG, both wordmarks, and both ICO files.
