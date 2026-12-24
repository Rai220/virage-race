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
- Archives each nonempty race when the operator presses “Конец гонки” (End race), in the current browser profile.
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
- [Local race archive](https://krestnikov.org/virage-race/admin/)
- [RC driving simulator in 3D](https://krestnikov.org/virage_3d_race/)

Choose mass start, individual timing from the first crossing, or a named lineup with visual prompts for the race director. Select laps and time, fastest lap or fastest three consecutive laps independently. See [timing rules and sources](docs/RACE_RULES.md) in Russian.

Enter a race name next to **Старт** (Start) and press Start or Enter. The browser remembers the name. Reusing a name creates a separate record each time. Open **Данные** (Data) in another tab to follow the timer, standings and laps in the same browser profile. The archive updates automatically after a race is saved.

Timing, names and race records stay in the browser. The app never uploads them. Press **Конец гонки** (End race) to save a nonempty race to IndexedDB, even after a timed finish. Wait for the local save confirmation before closing the tab. If storage is unavailable, download the unsaved races from the footer.

Open **Все заезды** (All races) to view results and crossings without signing in. Filter by race name, date, start mode, driver or transponder. Older records appear as **Без названия** (Untitled). CSV includes all pages of the filtered section. Displayed times are local. CSV timestamps use UTC and durations are in milliseconds.

Open a race by name to rename or delete it. **Удалить старые** selects races from the entire archive before the selected local date, ignoring filters. Review the count and save a copy before confirming deletion. Use the page controls to jump between pages or change the page size.

**Отчёты** offers summaries by race name, podium counts, fastest laps, best consecutive three-lap runs and standings. Reports use the applied filters across all pages and support CSV and printing to PDF. The original **Отчёт** button remains available on the timing page.

Choose **Скачать архив** to download all races as JSON. Use **Импорт из JSON** to restore them in another profile or on another machine. Import skips existing race IDs. Clearing site data or closing a private session can erase the local archive. Keep backups.

When upgrading, finish any race and close old tabs. The new version retains queued races in the same profile. To bring in older races stored only on the retired service, use a local backup.

## Run locally

1. Open `index.html` from a full checkout in a supported browser.
2. Click connect and select your CP2110 device in the browser dialog.
3. Start race tracking and pass cars through the loop/frame.

You can also run `make setup` and `make local` to serve the static files from the [loopback site](http://127.0.0.1:8791/). The hosted site, local preview and local files can use different storage. See [testing and backups](docs/OPERATIONS.md) (in Russian).

## Project structure

- `index.html` - timing, decoder and local reports.
- `local-archive.js` - IndexedDB storage, JSON import and export.
- `admin/` - local archive viewer.
- `server/`, `ops/` - legacy archive recovery and development tools.
- `docs/` - documentation and device photos.

## Notes

- The interface text is currently in Russian.
- Browser support is intentionally limited to engines with WebHID.
