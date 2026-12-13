# rachi-wallpapers

Open-licensed 4K wallpaper sets for [RachiOS](https://github.com/Reckeck/Rachi). Themes are built from them,
and widget layouts are tuned to them.

Every image is CC0, public domain or CC BY, at least 3840×2160, and comes with its author, its source and
a colour summary. The git history holds no image at all: it holds the list. The files live in GitHub
releases, addressed by their content.

> **Status:** the repository is being set up. The first set (`set-2026.12`) is being collected; the `wall`
> tool and the CI described below are not written yet. Until they are, this README describes the design
> they are built to.

## How it works

```
sources.toml ──PR──▶ CI checks ──merge──▶ objects-0 … objects-f   (files, uploaded once, by sha256)
                                    └─tag─▶ set-YYYY.MM            (catalog.json + thumbs.tar.zst)
                                                 │
                                    package rachi-wallpapers ──▶ /usr/share/rachi/wallpapers/
```

| Part | Where | What it holds |
|---|---|---|
| `sources.toml` | git | one entry per image: id, genre, source link, author, licence, sha256 of the original |
| `objects-0` … `objects-f` | releases | `<sha256>.<ext>` originals and `<sha256>.screen.webp` previews, picked by the first hex digit |
| `set-YYYY.MM` | releases | `catalog.json` (everything a client needs) and `thumbs.tar.zst` |
| `rachi-wallpapers` package | RachiOS package repository | the catalog, every thumbnail, the originals of the default theme |

A file is uploaded once and never again: a set is only a list that points at objects by their hash, so a
new set weighs megabytes, not gigabytes.

### Three sizes per image

| Size | Width | Format | About | Used for |
|---|---|---|---|---|
| thumbnail | 480 px | WebP | 60 KB | the grid of the wallpaper picker, read from disk while scrolling |
| screen | 1920 px | WebP | 600 KB | previewing and trying on; the palette is computed from it |
| original | ≥ 3840 px | JPEG/PNG as published | ≤ 40 MB | fetched only when the image is applied |

### On a RachiOS machine

1. The picker shows thumbnails from the package; no network is needed.
2. Trying an image on fetches its screen preview into `~/.cache/rachi/wallpapers/`.
3. Applying it sets the screen preview at once and recolours the theme from the catalog's palette. The
   original is fetched in the background into `~/.local/share/rachi/wallpapers/` (resumable, checked
   against its sha256, renamed into place whole), then replaces the preview.
4. Mirror first, then the original source; a file whose sha256 does not match is thrown away.
5. Offline, the downloaded images and the default theme keep working; the rest are marked as needing the
   network.

The network is used only when someone picks an image; nothing is sent but the request for that file.

## The set

About 200 images in 20 genres: mountains, forest, ocean and coast, desert, snow and ice, aurora and night
sky, space, city at night, architecture, minimal, abstract and textures, botanical macro, autumn, rain and
fog, skies, lakes and rivers, Japanese landscapes, underwater, classic landscape paintings, vintage
scientific plates.

Rules for every image:

- **Licence:** CC0, Public Domain Mark (or public domain by law, such as NASA works), CC BY 2.0–4.0. No NC,
  ND or SA; no unclear rights. Unsplash and Pexels are not used: their licences forbid compiling their
  photos into a similar collection.
- **Quality:** at least 3840×2160 (height ≥ 1600 for wider frames), sharp, not upscaled, not heavily
  compressed; no visible text, logos or watermarks; no people as the subject.
- **Sources:** Wikimedia Commons (featured and quality images), NASA, ESA/Hubble/Webb, open-access museum
  collections (The Met, Art Institute of Chicago), Openverse.

## Changing the set

```sh
./wall add <source-url> --genre mountains   # fetches the facts, checks licence and size, writes the entry
./wall withdraw <id> --reason "…"            # an author's request or a licence mistake
./wall prune --dry-run                       # run by the maintainer only, never by CI
```

- **Add or remove** an image in a pull request. CI downloads each new file from its source again, checks
  the sha256, the licence, the size and that it is not a duplicate (exact or perceptual). It then posts a
  contact sheet of what was added and removed, with palettes and licences. See
  [CONTRIBUTING.md](CONTRIBUTING.md).
- **Removed** images leave the next set; their objects stay, so older sets and machines that already use
  them keep working.
- **A better version** of an image keeps its id and gets a new sha256; the catalog notes `superseded_by`.
- **A tag** `set-YYYY.MM` publishes the set; the RachiOS package then pins that set by version and by the
  sha256 of its catalog.

### Old releases

Sets are kept forever. Objects are only added; one is deleted only when its image is withdrawn. A prune is
possible only for an object that no set of the last two years uses, whose id has a newer version and
whose source link still works, and only when the maintainer runs it.

## Attribution and licences

- **Images** keep their own licences; each one is named in the catalog, and in
  [ATTRIBUTION.md](ATTRIBUTION.md) once the first set is out. RachiOS shows the author, the source and the
  licence next to each image and writes them into the file's metadata when it is downloaded.
- **The catalog and the other metadata** are released under [CC0 1.0](LICENSE-CC0).
- **The code** (the `wall` tool and CI) is under [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE), at your
  option, like RachiOS.

Are you the author of an image here and want it credited differently or removed?
[Open a withdrawal request](../../issues/new?template=withdraw.yml); it is handled before anything else.
