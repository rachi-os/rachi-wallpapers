# Contributing

Thank you for adding to the set. Every change goes through a pull request; nothing is pushed to `main`
directly.

## Adding an image

1. Describe a scene in `scenes/` (the generator's parameters: composition, palette, layers).
2. Render it: `./wall render <scene>`. Look at the original at 100 % and at the previews.
3. Run `./wall add <scene> --genre <genre>`. It writes the entry to `sources.toml`; do not write entries
   by hand.
4. Run `./wall verify --licences` and open a pull request. CI runs the unit tests, the same licence check
   and `./wall verify --releases` (the release assets' sha256 against `sources.toml`; it never uploads, the
   maintainer does with `./wall publish`). Rendering the scene again and a contact sheet of the change
   are planned with the generator.

## The rules

| | Accepted | Not accepted |
|---|---|---|
| Origin | scenes made by the generator in this repository | images copied or traced from other collections, desktops, themes or sites |
| Size | at least 3840×2160 | anything smaller |
| Quality | sharp at 100 %, smooth gradients | banding, visible noise that is not part of the design |
| Content | abstract, minimal, landscapes, sci-fi, synthwave, atmospheric scenes | text, logos, watermarks, brands, people's likenesses |

## What does not go in

The maintainer's review of the first downloaded candidates gave these rules. A background is quiet, with depth
and room for windows and icons; an image goes out when its main point is one of these:

1. Text, logos, brands, inscriptions (an operating system logo, a word written in sand).
2. A person, a face or a character as the subject; any vertical image.
3. Video games, films, TV series, celebrities, fan art of them.
4. Death, horror, religion: graves, skulls, creepy figures.
5. Postcard and travel stock: bright resort beaches, deck chairs, seashells, tulip fields, blossom branches.
6. A single object or animal as the subject: a parrot, a bottle shelf, a computer case, toys.
7. Dated or schoolbook graphics: line meshes, wavy lines, a solar-system chart, a bare 3D mannequin, a flat
   two-colour gradient.
8. Clutter with no calm area.

`./wall` applies what tags and words can tell (rules 1–6 in part, `[filter]` in `wall.toml`); the rest is the
reviewer's eye.

## Adding a work by someone else

A link from Pinterest or a wallpaper site is not a right to the image: a pin is usually someone else's work
posted again. `./wall add <link>` goes to the author first.

1. It finds the original through the pin's own link, or by searching for the image. That is the
   author's page: ArtStation, Behance, DeviantArt, a photographer's site.
2. If the author's page gives an open licence (CC0, the Public Domain Mark, CC BY, or an explicit "free to
   share with credit"), the image is added with the author's credit.
3. If not, `wall` drafts a short letter asking the author to allow the work in the RachiOS wallpaper sets,
   credited and linked. The answer is kept privately, outside this repository; the entry records
   `licence = "permission"`, the author and the date.
4. Without a licence or a permission the image does not join a set. An author who takes the permission
   back gets the image withdrawn.

`./wall fetch`, `search`, `pull` and `crawl` download candidates into the git-ignored `local/` folder for
review only (`./wall review`). Fetching an image gives no right to use it: `./wall add` refuses an image whose
licence is unknown unless you pass the author's licence (`--licence`) or the date of their permission
(`--permission-date`).

### Owner exceptions

An image of unknown licence can sit in the public list only as an owner exception: the maintainer adds it with
`./wall add … --owner-exception YYYY-MM-DD`, and the entry says `licence = "unknown"`, `exception = "owner"`, the
date, the author and the source link. If you are the author, ask for removal and the entry is marked `withdrawn`.
`./wall verify --licences` counts these separately and refuses an unknown licence without the exception.

## Genres

`minimal`, `abstract`, `gradient`, `landscape`, `night`, `space`, `synthwave`, `scifi`, `atmosphere`. A new
genre is proposed in an issue first.

## Removing or replacing

- **Remove:** delete the entry in a pull request. The image leaves the next set; its file stays for
  older sets.
- **Replace with a better version:** render the changed scene and run `./wall add` with the same `--id`.
  The catalog records which version superseded which.
- **Withdraw** (a mistake about rights): only the maintainer runs `./wall withdraw`. Report it with the
  [withdrawal form](../../issues/new?template=withdraw.yml).

## Commits

Conventional Commits, English, for example `feat(set): add six layered night landscapes` or
`fix(scenes): smooth the banding in gradient-004`.
