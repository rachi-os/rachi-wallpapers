# Contributing

Thank you for adding to the set. Every change goes through a pull request; nothing is pushed to `main`
directly.

## Adding an image

1. Find it at a source whose licence can be read from the page or its API: Wikimedia Commons, NASA,
   ESA/Hubble/Webb, The Met or Art Institute of Chicago open access, Openverse.
2. Check it against the rules below.
3. Run `./wall add <source-url> --genre <genre>`. It writes the entry to `sources.toml`; do not write
   entries by hand.
4. Open a pull request. CI posts a contact sheet of the change; look at it before asking for a review.

## The rules

| | Accepted | Not accepted |
|---|---|---|
| Licence | CC0, Public Domain Mark, public domain by law (e.g. NASA), CC BY 2.0–4.0 | NC, ND, SA, "free for personal use", unclear rights, Unsplash, Pexels |
| Size | at least 3840×2160 (height ≥ 1600 for wider frames), up to 40 MB | anything smaller; upscaled images |
| Quality | sharp at 100 %, clean sky gradients | visible compression, heavy noise, oversharpening |
| Content | landscapes, nature, space, architecture, abstract, artworks in the public domain | people as the subject, text, logos, watermarks, brands |

CC BY images need an author: if the source names none, the image is not taken.

## Genres

`mountains`, `forest`, `ocean`, `desert`, `snow`, `night-sky`, `space`, `city-night`, `architecture`,
`minimal`, `abstract`, `botanical`, `autumn`, `fog`, `skies`, `lakes`, `japan`, `underwater`,
`paintings`, `plates`. A new genre is proposed in an issue first.

## Removing or replacing

- **Remove:** delete the entry in a pull request. The image leaves the next set; its file stays for
  older sets.
- **Replace with a better version:** `./wall add` with the new source and the same `--id`. The catalog
  records which version superseded which.
- **Withdraw** (an author's request, a licence mistake): only the maintainer runs `./wall withdraw`.
  Report it with the [withdrawal form](../../issues/new?template=withdraw.yml).

## Commits

Conventional Commits, English, for example `feat(set): add six winter mountain images` or
`fix(sources): correct the author of mountains-007`.
