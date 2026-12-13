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

A work by someone else joins a set only with CC0, the Public Domain Mark, CC BY or the author's written
permission, and only after an issue discusses it.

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
