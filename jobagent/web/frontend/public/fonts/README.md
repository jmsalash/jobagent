# Fonts

Self-hosted font file for the headings.

## Source

Downloaded from the [Fontsource](https://fontsource.org/) CDN mirror on jsDelivr:

```bash
curl -fsSLO https://cdn.jsdelivr.net/fontsource/fonts/ibm-plex-sans-condensed@latest/latin-600-normal.woff2
```

Then renamed `latin-600-normal.woff2` (IBM Plex Sans Condensed, weight 600) to
`plex-condensed-600.woff2`.

Original font family: IBM Plex, designed by IBM / Bold Monday, licensed under the
[SIL Open Font License 1.1](https://openfontlicense.org/).

## Fallback behaviour

`src/tokens.css` declares an `@font-face` rule pointing at `/fonts/plex-condensed-600.woff2`
with `font-display: swap`. If the file is missing, the `--display` variable falls back to
`"Helvetica Neue", Arial, sans-serif`; layout is unaffected. Body text uses the system font.
