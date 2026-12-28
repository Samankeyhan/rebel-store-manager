# Branding: everything that makes this app one shop's app

Swap the files in this folder, rebuild the screens (`start-rebel.cmd --rebuild`), and the app is another shop's. No other
file names the shop or a colour; `tests/test_branding.py` fails when one does.

| File | What it is | Used for |
| --- | --- | --- |
| `brand.json` | names, address, phone, the two browser colours, the invoice pictures | everywhere, the invoice too |
| `logo.svg` | the logo, square | login page, top of the menu |
| `icon.svg` | the browser tab icon, square | browser tab |
| `icon-192.png`, `icon-512.png` | the icon, 192×192 and 512×512 | home screen (Android) |
| `icon-maskable-512.png` | the icon with a filled background to the edges; keep the drawing inside the middle 80 % | home screen (Android, round or square cut) |
| `apple-icon-180.png` | the icon with a filled background, 180×180, not transparent | home screen (iPhone) |
| `theme.css` | every colour, for the light and the dark theme, and the corner radius | all screens |
| `fonts.ts`, `fonts/` | the font | all screens |

The logo and icons here are plain placeholders until the real ones arrive. Keep the file names. A PNG logo works too: save it
as `logo.png` and change the one import in `components/brand.tsx`.

`brand.json`:
- `appName`, `appNameShort` (under the home-screen icon, at most 12 letters), `appDescription`: the app's name on the screens.
- `appNameEnglish`: what the black command windows and the API call the app.
- `shopName`, `address`, `phone`: printed on the invoice; `shopName` is also in the dashboard's welcome.
- `panelDomain`: the address of the app on a server, without `https://` and `www`. After a change run `python -m tools.server.domain`, which
  writes it into the few files that cannot look it up (docs/RUNNING-server.md, section 5).
- `themeColor`, `backgroundColor`: the phone's title bar and the opening screen; `#RRGGBB`.
- `invoiceLogo`, `invoiceFooter`: pictures on the invoice, from the project folder. A missing file is left out.

A new theme must stay readable: text on its background at least 4.5:1, in both themes. Money colours (`--profit`, `--loss`,
`--warn`) carry meaning; keep them green, red and amber.

Internal names stay as they are whatever the shop: `start-rebel.cmd`, `REBEL_DB`, the browser's saved-setting keys.
