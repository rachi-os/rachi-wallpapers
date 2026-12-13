# Contributing

Thank you for adding to the set. Every change goes through a pull request; nothing is pushed to `main`
directly.

## Adding an image

1. Describe a scene in `scenes/` (the generator's parameters: composition, palette, layers).
2. Render it: `./wall render <scene>`. Look at the original at 100 % and at the previews.
3. Run `./wall add <scene> --genre <genre>`. It writes the entry to `sources.toml`; do not write entries
   by hand.
4. Open a pull request. CI renders the scene again, checks that the result matches, and posts a contact
   sheet of the change. Look at it before asking for a review.

## The rules

| | Accepted | Not accepted |
|---|---|---|
| Origin | scenes made by the generator in this repository | images copied or traced from other collections, desktops, themes or sites |
| Size | at least 3840×2160 | anything smaller |
| Quality | sharp at 100 %, smooth gradients | banding, visible noise that is not part of the design |
| Content | abstract, minimal, landscapes, sci-fi, synthwave, atmospheric scenes | text, logos, watermarks, brands, people's likenesses |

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
