# CLI Mascots

- `codex-black-cat.png` — Pixel Snapper output; black cat for Codex CLI.
- `gemini-white-cat.png` — Pixel Snapper output; white cat for Gemini CLI.
- `codex-black-cat-source.png` and `gemini-white-cat-source.png` — transparent source illustrations before snapping.
- `codex-gemini-pair-snapped.png` and `codex-gemini-pair-source.png` — paired sprite sheet and its source.

## Pixel Snapper

The open-source [SpriteFusion Pixel Snapper](https://github.com/Hugo-Dz/spritefusion-pixel-snapper) was cloned to `work/tools/spritefusion-pixel-snapper` and built locally. It is MIT licensed. Each avatar was processed with a 24-color palette; the tool auto-detected the pixel size and preserved the transparent background.

From the AI Hub workspace, rerun either conversion with:

```powershell
& '.\work\tools\spritefusion-pixel-snapper\target\release\spritefusion-pixel-snapper.exe' `
  '.\assets\cli-mascots\codex-black-cat-source.png' `
  '.\assets\cli-mascots\codex-black-cat.png' 24

& '.\work\tools\spritefusion-pixel-snapper\target\release\spritefusion-pixel-snapper.exe' `
  '.\assets\cli-mascots\gemini-white-cat-source.png' `
  '.\assets\cli-mascots\gemini-white-cat.png' 24
```
