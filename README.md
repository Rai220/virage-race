# Virage Race

English | [Русский](README.ru.md)

Single-page WebHID app for reading RC transponder passings from CP2110-based decoders (EasyLAP / Robitronic) and displaying live race stats.

![Virage Race interface](screenshot.png)

## What it does

- Connects to a CP2110 HID-UART device directly from the browser (no desktop app).
- Parses passings and shows them in real time.
- Tracks race state: start, stop, reset.
- Calculates lap metrics per transponder (laps count, last lap, best lap, average lap, total time).
- Stores transponder names in browser local storage.
- Archives each nonempty race when the operator presses “Конец гонки” (End race), without requiring user accounts.
- Includes raw log and hex dump views for diagnostics.

## Supported devices

| Model | Compatibility | Description |
|---|---|---|
| EasyLap ET005 (Mini-USB) | ✅ Supported | Previous generation USB controller |
| EasyLap ET005 (USB-C) | ✅ Supported | Current version of the controller |
| EasyLap EZL01 | ✅ Supported | Full kit: controller and 4 IR receivers |
| EasyLap EZL02 | ✅ Supported | Kit with 4 receivers and 4 transponders |

<p>
  <img src="docs/easylap-et005.png" alt="EasyLap ET005 controller" width="300">
  <img src="docs/easylap-ezl01.png" alt="EasyLap EZL01 kit" width="420">
</p>

## Requirements

- Google Chrome or Microsoft Edge (version 89+).
- WebHID support enabled in the browser.
- A compatible CP2110-based decoder connected via USB.

## Use online

- [Live timing](https://krestnikov.org/virage-race/)
- [Admin archive](https://krestnikov.org/virage-race/admin/)

The footer shows a random ID stored in IndexedDB for this browser profile. Drivers are identified by transponder and name. Clearing site data changes the ID and discards any unsent finishes.

Timing runs locally. The archive API runs on Cloud.ru Container Apps. Press **Конец гонки** (End race) to put the completed race into the local queue and submit it in one request. Each finish includes the browser ID, settings, pauses, names, transponder IDs, crossings, lap times and standings. Practice crossings and raw HID logs stay local. If the server is down, continue timing and exporting results. Retry from the footer or finish another race in the same browser. If browser storage is unavailable, keep the tab open until the upload is acknowledged.

The **Все заезды** link next to the ID opens the archive in a new tab. After signing in, use **Браузеры** to name any browser that has submitted a race. The name follows its ID across all races. Clear the field to remove a name.

The archive supports date, start mode, browser name or ID, driver and transponder filters, race details and CSV downloads. Choose **Без тестовых** to exclude example races from statistics and exports. Displayed times use the administrator's timezone. CSV timestamps are in UTC and durations are in milliseconds.

## Run locally

Local files work for timing without uploading anything to production.

1. Open `index.html` in a supported browser.
2. Click connect and select your CP2110 device in the browser dialog.
3. Start race tracking and pass cars through the loop/frame.

For a separate local archive run `make setup` and `make local`, then visit the [loopback site](http://127.0.0.1:8791/). See [operations and backups](docs/OPERATIONS.md) (in Russian).

## Project structure

- `index.html` - timing, decoder and local reports.
- `archive.js`, `api-config.js` - browser ID, finish queue and API location.
- `admin/` - static admin client hosted on GitHub Pages.
- `server/`, `Dockerfile`, `ops/` - backend, database and deployment tools.
- `screenshot.png` - interface screenshot used in this README.
- `docs/` - device photos used in this README.

## Notes

- The interface text is currently in Russian.
- Browser support is intentionally limited to engines with WebHID.
