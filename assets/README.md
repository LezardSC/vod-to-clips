# Logo

Logo © Hordake (https://www.instagram.com/horzeau_/), used with permission. All rights reserved: the logo is not covered by the MIT license.

This covers `assets/logo.png` and every image made from it: the app icons in `app/src-tauri/icons/`, `app/public/logo.png` and `assets/logo-256.png`. The code is MIT, the logo is not: a fork must use another logo.

## Regenerating

`assets/logo.png` is the 3000×3000 source. After changing it, run from the repo root:

```sh
cd app && npx tauri icon ../assets/logo.png && cd ..
rm -rf app/src-tauri/icons/android app/src-tauri/icons/ios app/src-tauri/icons/64x64.png  # no mobile build
uv run python - <<'EOF'
from PIL import Image

src = Image.open("assets/logo.png")
fit = lambda w, h: src.resize((w, h), Image.LANCZOS)
fit(128, 128).save("app/public/logo.png", optimize=True)     # app header and favicon
fit(256, 256).save("assets/logo-256.png", optimize=True)     # READMEs
# Windows installer: NSIS wants plain 24-bit BMPs at these exact sizes.
for name, size, (side, pos) in (("nsis-header", (150, 57), (49, (97, 4))), ("nsis-sidebar", (164, 314), (132, (16, 40)))):
    canvas = Image.new("RGB", size, "white")
    canvas.paste(fit(side, side), pos, fit(side, side))
    canvas.save(f"app/src-tauri/icons/{name}.bmp")
EOF
uv run python -m pytest tests/test_branding.py -q
```
