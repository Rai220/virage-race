"""Drive the real UI + Robitronic packet parser, without a physical USB decoder."""

import json
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

from ops.local import preview

URL = "http://127.0.0.1:8791/"


class Quiet(WSGIRequestHandler):
    def log(self, *args):
        pass


@contextmanager
def site():
    app = preview()
    server = make_server("127.0.0.1", 8791, app, request_handler=Quiet)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture
def running(chromium):
    with site():
        context = chromium.new_context()
        page = context.new_page()
        errors = []
        unexpected = []
        context.on("page", lambda p: p.on("pageerror", lambda e: errors.append(str(e))))
        page.on("pageerror", lambda e: errors.append(str(e)))

        def observe(request):
            if request.url.startswith("blob:"):
                return
            if (
                request.method != "GET"
                or not request.url.startswith(URL)
                or request.resource_type not in {"script", "image", "stylesheet", "document"}
            ):
                unexpected.append((request.method, request.url, request.resource_type))

        context.on("request", observe)
        page.goto(URL)
        expect(page.locator("#archiveStatus")).to_contain_text("только в этом браузере")
        yield page
        context.close()
        assert not errors
        assert not unexpected


def saved(page):
    expect(page.locator("#archiveStatus")).to_have_text("Заезд сохранён в этом браузере.")
    return page.evaluate("raceArchive.all()")


def packet(page, tid, tick):
    page.evaluate(
        """([tid,tick]) => {
        const bytes = new Uint8Array([13,0,0x84,tid,tid>>8,0,0,tick,tick>>8,tick>>16,tick>>24,0,0]);
        handleInputReport({reportId:13,data:new DataView(bytes.buffer)});
    }""",
        [tid, tick],
    )


def race(page, name="Аня"):
    if not page.locator("#raceName").input_value().strip():
        page.locator("#raceName").fill("Тренировка")
    page.evaluate(
        """name => {
        transponderNames['123'] = name; saveTransponderNames();
        lastDecoderTimerValue = 3000;
        launchRace();
    }""",
        name,
    )
    for tick in [4200, 4300, 7600, 12000, 15000]:
        packet(page, 123, tick)


def test_offline_reopen_and_reset(running):
    page = running
    page.context.set_offline(True)
    race(page)
    page.locator("#clearBtn").click()
    page.locator("#raceStopBtn").click()
    expect(page.locator("#raceExcelBtn")).to_be_visible()
    (first,) = saved(page)
    page.locator("#raceResetBtn").click()
    page.context.set_offline(False)
    page.reload()
    assert page.evaluate("raceArchive.all()") == [first]
    assert page.evaluate("transponderNames['123']") == "Аня"
    race(page, "Вася")
    page.locator("#raceStopBtn").click()
    races = saved(page)
    assert len(races) == 2
    assert first in races
    assert sum(len(r["passings"]) for r in races) == 8
    assert sorted(r["results"][0]["name"] for r in races) == ["Аня", "Вася"]


def test_old_pending_race_migrates_and_other_profile_is_empty(running, chromium):
    from server.examples import example

    page = running
    old = example(1600000000000, [(123, "До обновления")], 0)
    page.goto(URL + "logo.png")
    page.evaluate(
        """async race => {
        await new Promise((resolve, reject) => {
            const del = indexedDB.deleteDatabase("virage-race-archive");
            del.onsuccess = resolve;
            del.onerror = reject;
        });
        await new Promise((resolve, reject) => {
            const r=indexedDB.open("virage-race-archive",1);
            r.onupgradeneeded = () => {
                r.result.createObjectStore('settings').put({id:"legacy"}, "browser");
                const q=r.result.createObjectStore('outbox',{keyPath:'id'});
                q.createIndex('byEnd','ended_at');
                q.add(race);
            };
            r.onsuccess=()=>{r.result.close(); resolve();};
            r.onerror=reject;
        });
    }""",
        old,
    )
    page.goto(URL)
    assert page.evaluate("raceArchive.all()") == [old]
    page.goto(URL + "admin/")
    expect(page.locator("#rows")).to_contain_text("До обновления")
    expect(page.locator("#rows")).to_contain_text("Без названия")
    isolated = chromium.new_context()
    other = isolated.new_page()
    other.goto(URL + "admin/")
    expect(other.locator("#rows")).to_contain_text("Здесь появятся результаты")
    isolated.close()


def test_pause_unknown_driver_and_no_practice(running):
    page = running
    page.evaluate("transponderNames['75']='Лев'")
    packet(page, 75, 100)
    page.locator("#raceName").fill("Заезд")
    page.evaluate("launchRace()")
    packet(page, 77, 3300)
    packet(page, 77, 6400)
    page.locator("#regNameInput").fill('Ника "Тест"')
    page.locator("#regSaveBtn").click()
    page.locator("#racePauseBtn").click()
    packet(page, 77, 9400)
    page.locator("#raceStopBtn").click()
    races = saved(page)
    packet(page, 75, 12500)
    assert [(p["name"], p["status"]) for p in races[0]["passings"]] == [
        ('Ника "Тест"', "start"),
        ('Ника "Тест"', "lap"),
        ('Ника "Тест"', "paused"),
    ]
    assert len(races[0]["pauses"]) == 1


def test_local_archive_and_csv(running, tmp_path):
    page = running
    malicious = '=1+1,"<b>Это имя</b>"'
    race(page, malicious)
    page.locator("#raceStopBtn").click()
    saved(page)
    page.goto(URL + "admin/")
    expect(page.locator("#dashboard")).to_be_visible()
    expect(page.locator("input[type=password]")).to_have_count(0)
    expect(page.locator("#rows tbody tr")).to_have_count(1)
    page.locator("#rows button.link").first.click()
    expect(page.locator("#detail")).to_be_visible()
    expect(page.locator("#run")).to_contain_text(malicious)
    expect(page.locator("#run")).to_contain_text("00:10.800")
    expect(page.locator("#run b")).to_have_count(0)
    page.locator("#close").click()
    page.locator("#driver").fill("это ИМЯ")
    page.locator("[data-tab=results]").click()
    expect(page.locator("#rows")).to_contain_text("00:10.800")
    expect(page.locator("#rows")).to_contain_text("00:03.600")
    page.locator("[data-tab=drivers]").click()
    expect(page.locator("#rows")).to_contain_text(malicious)
    page.locator("[data-tab=passings]").click()
    expect(page.locator("#rows tbody tr")).to_have_count(4)
    with page.expect_download() as download:
        page.locator("#csv").click()
    csv = tmp_path / "export.csv"
    download.value.save_as(csv)
    lines = csv.read_text(encoding="utf-8-sig").splitlines()
    assert len(lines) == 5
    assert all("'=1+1" in line for line in lines[1:])
    assert not page.evaluate("Object.keys(localStorage).some(k => k.match(/token|session|password/i))")
    for width in [1440, 768, 390, 320]:
        page.set_viewport_size({"width": width, "height": 820})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#driver").fill("несуществующий")
    page.locator("#apply").click()
    expect(page.locator("#rows")).to_contain_text("Ничего не найдено")


@pytest.mark.parametrize("mode", ["staggered", "mass"])
def test_timed_finish(running, mode):
    page = running
    page.locator("#raceName").fill("Квалификация")
    page.locator("#raceMode").select_option(mode)
    page.locator("#raceDuration").fill("1")
    page.evaluate("""() => {
        transponderNames = {'1':'Иван', '2':'Пётр', '3':'Лена'};
        lastDecoderTimerValue = 1000;
        launchRace();
    }""")
    for tid, tick in [(1, 2000), (2, 3000), (2, 28000), (1, 29000)]:
        packet(page, tid, tick)
    if mode == "mass":
        page.evaluate(
            "raceStartTime -= 61000; raceArchiveData.started_at = raceStartTime; checkTimedFinish()"
        )
        packet(page, 3, 62050)
    packet(page, 2, 64000)
    packet(page, 1, 65500)
    packet(page, 2, 71000)
    entries = page.evaluate("getRaceSortedEntries()")
    page.locator("#raceStopBtn").click()
    races = saved(page)
    run = races[0]
    assert [
        (n, r["tid"], r["total_ms"], r["laps"], r["finished"]) for n, r in enumerate(run["results"], 1)
    ] == [(e["pos"], int(e["tid"]), e["totalTime"], e["lapsCount"], True) for e in entries]
    statuses = [p["status"] for p in run["passings"]]
    assert statuses.count("finished") == 1
    assert statuses.count("late") == (mode == "mass")


def test_archive_link_keeps_race_open(running):
    page = running
    page.locator("#raceName").fill("Заезд")
    page.evaluate("launchRace()")
    link = page.get_by_role("link", name="Все заезды")
    with page.context.expect_page() as opened:
        link.click()
    archive = opened.value
    expect(archive).to_have_url(URL + "admin/")
    expect(archive.locator("#rows")).to_contain_text("Здесь появятся результаты")
    expect(page.locator("#raceStopBtn")).to_be_visible()
    assert page.evaluate("raceActive")
    page.evaluate("stopRace()")
    assert page.evaluate("raceArchive.all()") == []
    archive.close()


def test_blocked_storage_and_recovery_download(running):
    page = running
    page.add_init_script("""
        for (const key of ['localStorage','indexedDB']) Object.defineProperty(window,key,{
            get() {throw new Error('Blocked');}
        });
    """)
    page.reload()
    expect(page.locator("#archiveStatus")).to_contain_text("Локальный архив недоступен")
    race(page)
    page.locator("#raceStopBtn").click()
    expect(page.locator("#archiveStatus")).to_contain_text("Вне архива — 1")
    with page.expect_download() as file:
        page.locator("#raceExcelBtn").click()
    assert file.value.suggested_filename.endswith(".xls")
    page.locator("#raceResetBtn").click()
    with page.expect_download() as file:
        page.locator("#savePending").click()
    assert len(json.loads(file.value.path().read_text())["races"][0]["passings"]) == 4
    page.locator("#raceStartBtn").click()
    page.locator("#cdCancel").click()
    expect(page.locator("#raceStartBtn")).to_be_enabled()


def test_decoder_controls_and_back_to_back_races(running):
    page = running
    # Only the CP2110 is simulated. Exercise connect, countdown, fragmented HID frames,
    # operator controls and a second finish immediately after reset.
    page.add_init_script("""
        const device = Object.assign(new EventTarget(), {
            opened: false, productName: 'CP2110 test', vendorId: 0x10c4, productId: 0x86b9,
            async open() {this.opened = true;},
            async close() {this.opened = false;},
            reports: [],
            async sendFeatureReport(id,data) {this.reports.push([id,...data]);}
        });
        const hid = Object.assign(new EventTarget(), {async requestDevice() {return [device];}});
        Object.defineProperty(navigator, 'hid', {value: hid});
        window.sendFrame = (tid,tick) => {
            const frame = new Uint8Array([13,0,132,tid,tid>>8,0,0,tick,tick>>8,tick>>16,tick>>24,0,0]);
            for (const fragment of [frame.slice(0,6),frame.slice(6)]) {
                const event = Object.assign(new Event('inputreport'), {
                    reportId:fragment.length, data:new DataView(fragment.buffer)
                });
                device.dispatchEvent(event);
            }
        };
    """)
    page.reload()
    page.locator("#connectBtn").click()
    expect(page.locator("#statusText")).to_have_text("Подключено")
    assert page.evaluate("hidDevice.reports.map(r=>r[0])") == [0x50, 0x41]
    page.locator("#raceName").fill("Финал")
    page.locator("#raceDuration").fill("0")
    page.get_by_role("button", name="Старт").click()
    expect(page.locator("#raceStopBtn")).to_be_visible(timeout=10000)
    page.evaluate("sendFrame(312,1000)")
    page.locator("#regNameInput").fill("Ира")
    page.locator("#regSaveBtn").click()
    page.evaluate("sendFrame(312,5000)")
    page.get_by_role("button", name="Конец гонки").click()
    expect(page.locator("#raceReportBtn")).to_be_visible()
    page.locator("#raceResetBtn").click()
    page.evaluate("launchRace(); sendFrame(312,9000);sendFrame(312,13000);")
    page.get_by_role("button", name="Конец гонки").click()
    races = saved(page)
    assert len(races) == 2
    for run in races:
        (result,) = run["results"]
        assert (result["tid"], result["name"], result["laps"]) == (312, "Ира", 1)
        assert run["passings"][1]["lap_ms"] == 4000
    page.locator("#connectBtn").click()
    expect(page.locator("#statusText")).to_have_text("Отключено")


def test_import_export_filter_and_pagination(running, tmp_path):
    from server.examples import example

    page = running
    page.goto(URL + "admin/")
    expect(page.locator("#restore")).to_be_enabled()
    races = [example(1600000000000 + i * 600000, [(77, "Даша"), (78, "Маша")], i) for i in range(32)]
    races[0]["name"] = "Тренировка"
    archive = tmp_path / "archive.json"
    archive.write_text(json.dumps({"format": "virage-race-v1", "races": races}))
    page.locator("#file").set_input_files(archive)
    expect(page.locator("#backupStatus")).to_contain_text("Добавлено заездов — 32")
    expect(page.locator("#rows tbody tr")).to_have_count(30)
    page.locator("#next").click()
    expect(page.locator("#rows tbody tr")).to_have_count(2)
    with page.expect_download() as file:
        page.locator("#csv").click()
    assert len(file.value.path().read_text().splitlines()) == 33
    page.locator("#file").set_input_files(archive)
    expect(page.locator("#backupStatus")).to_contain_text("Добавлено заездов — 0")
    page.locator("#mode").select_option("staggered")
    page.locator("#driver").fill("#77")
    page.locator("[data-tab=results]").click()
    expect(page.locator("#rows tbody tr")).to_have_count(2)
    expect(page.locator("#rows")).not_to_contain_text("Маша")
    with page.expect_download() as file:
        page.locator("#backup").click()
    items = json.loads(file.value.path().read_text())["races"]
    assert sorted(items, key=lambda r: r["started_at"]) == races
    archive.write_text(json.dumps({"format": "virage-race-v1", "races": [{**races[0], "id": "bad"}]}))
    page.locator("#file").set_input_files(archive)
    expect(page.locator("#backupStatus")).to_contain_text("Импорт не выполнен")
    assert len(page.evaluate("raceArchive.all()")) == 32


def test_from_disk(chromium):
    context = chromium.new_context(offline=True)
    page = context.new_page()
    page.goto((Path(__file__).resolve().parents[1] / "index.html").as_uri())
    race(page)
    page.locator("#raceStopBtn").click()
    saved(page)
    with context.expect_page() as opened:
        page.get_by_role("link", name="Все заезды").click()
    expect(opened.value.locator("#rows")).to_contain_text("Аня")
    context.close()


def test_timing_unaffected_if_archive_script_does_not_load(running):
    page = running
    page.route("**/local-archive.js*", lambda route: route.abort())
    page.reload()
    race(page)
    page.locator("#raceStopBtn").click()
    expect(page.locator("#raceResultsBody")).to_contain_text("00:10.800")
    expect(page.locator("#raceReportBtn")).to_be_enabled()
    with page.expect_download() as download:
        page.locator("#raceExcelBtn").click()
    assert download.value.suggested_filename.endswith(".xls")
    page.locator("#raceResetBtn").click()
    expect(page.locator("#raceStartBtn")).to_be_enabled()


def test_required_name_remembered_and_reusable(running):
    page = running
    field = page.get_by_label("Название заезда")
    start = page.locator("#raceStartBtn")
    for blank in ("", "   "):
        field.fill(blank)
        start.click()
        expect(field).to_be_focused()
        expect(page.locator("#raceNameError")).to_be_visible()
        expect(page.locator("#cdCancel")).to_have_count(0)
        assert not page.evaluate("raceActive")
    field.fill("  Финал  ")
    field.press("Enter")
    expect(page.locator("#cdCancel")).to_be_visible()
    page.locator("#cdCancel").click()
    expect(field).to_be_editable()
    expect(field).to_have_value("Финал")
    page.reload()
    expect(field).to_have_value("Финал")
    race(page)
    expect(page.locator("#raceTitle")).to_have_text("Финал")
    page.locator("#raceStopBtn").click()
    (first,) = saved(page)
    assert first["name"] == "Финал"
    page.locator("#raceResetBtn").click()
    expect(field).to_have_value("Финал")
    page.evaluate("launchRace()")
    packet(page, 123, 21000)
    packet(page, 123, 24500)
    page.locator("#raceStopBtn").click()
    runs = saved(page)
    assert len({r["id"] for r in runs}) == 2
    assert {r["name"] for r in runs} == {"Финал"}
    page.reload()
    expect(field).to_have_value("Финал")
    field.fill("Кубок")
    page.reload()
    expect(field).to_have_value("Кубок")
    assert page.evaluate("raceArchive.all()") == runs


def test_live_standings_and_named_history_across_tabs(running):
    page = running
    page.locator("#raceName").fill("Кубок · Финал")
    race(page)
    with page.context.expect_page() as popup:
        page.get_by_role("link", name="Данные", exact=True).click()
    viewer = popup.value
    live = viewer.locator("#live")
    expect(live.locator("h2")).to_have_text("Кубок · Финал")
    expect(live).to_contain_text("Аня")
    expect(live).to_contain_text("00:10.800")
    expect(viewer.locator("#stats strong").first).to_have_text("0")
    assert page.evaluate("raceActive")
    page.context.set_offline(True)
    page.locator("#racePauseBtn").click()
    expect(live.locator(".live-state")).to_have_text("Пауза")
    clock = live.locator(".live-clock").inner_text()
    packet(page, 123, 21000)
    expect(live).to_contain_text("Проездов 5")
    expect(live.locator(".live-clock")).to_have_text(clock)
    page.locator("#raceResumeBtn").click()
    expect(live.locator(".live-state")).to_have_text("Гонка идёт")
    packet(page, 123, 25500)
    expect(live).to_contain_text("Проездов 6")
    expect(live.locator(".live-clock")).not_to_have_text(clock)
    page.locator("#raceStopBtn").click()
    saved(page)
    expect(live).to_be_hidden()
    expect(viewer.locator("#stats strong").first).to_have_text("1")
    expect(viewer.locator("#rows")).to_contain_text("Кубок · Финал")
    viewer.locator("#raceName").fill("ФИНАЛ")
    viewer.locator("[data-tab=results]").click()
    expect(viewer.locator("#rows tbody tr")).to_have_count(1)
    page.locator("#raceResetBtn").click()
    page.locator("#raceName").fill("Кубок · Отбор")
    page.evaluate("launchRace()")
    expect(live.locator("h2")).to_have_text("Кубок · Отбор")
    expect(live).to_contain_text("Ожидание проездов")
    packet(page, 123, 31000)
    packet(page, 123, 34000)
    expect(live).to_contain_text("00:03.000")
    page.locator("#raceStopBtn").click()
    saved(page)
    expect(live).to_be_hidden()
    expect(viewer.locator("#latest")).to_contain_text("Кубок · Отбор")
    expect(viewer.locator("#raceName")).to_have_value("ФИНАЛ")
    expect(viewer.locator("#rows tbody tr")).to_have_count(1)
    expect(viewer.locator("#rows")).to_contain_text("Кубок · Финал")
    viewer.locator("#clear").click()
    expect(viewer.locator("#rows tbody tr")).to_have_count(2)
    expect(viewer.locator("#rows")).to_contain_text("Кубок · Отбор")
    expect(viewer.locator("#stats strong").first).to_have_text("2")
    viewer.locator("#rows .race-link button").first.click()
    expect(viewer.locator("#runTitle")).to_contain_text("Кубок · Отбор")
    expect(viewer.locator("#run")).to_contain_text("00:03.000")


def test_name_in_reports_and_downloads(running):
    from xml.etree import ElementTree

    page = running
    title = '=1+1, "А & Б" <b>Финал</b>'
    page.locator("#raceName").fill(title)
    race(page)
    page.locator("#raceStopBtn").click()
    saved(page)
    with page.expect_popup() as popup:
        page.locator("#raceReportBtn").click()
    expect(popup.value.locator("h1")).to_contain_text(title)
    expect(popup.value.locator("h1 b")).to_have_count(0)
    popup.value.close()
    with page.expect_download() as xls:
        page.locator("#raceExcelBtn").click()
    assert title in "".join(ElementTree.parse(xls.value.path()).getroot().itertext())
    page.goto(URL + "admin/")
    expect(page.locator("#rows")).to_contain_text(title)
    for section in ("races", "results", "passings"):
        page.locator(f"[data-tab={section}]").click()
        expect(page.locator("#rows")).to_contain_text(title)
        with page.expect_download() as csv:
            page.locator("#csv").click()
        content = csv.value.path().read_text()
        assert "race_name" in content and "'=1+1" in content
    with page.expect_download() as backup:
        page.locator("#backup").click()
    assert json.loads(backup.value.path().read_text())["races"][0]["name"] == title


def load_sample_archive(page, count):
    from server.examples import example

    page.goto(URL + "admin/")
    expect(page.locator("#restore")).to_be_enabled()
    first = page.evaluate("new Date('2026-01-01T12:00:00').getTime()")
    runs = [
        dict(
            example(first + i * 86400000, [(111, "Ира"), (222, "Лев")], i),
            name="Финал" if i % 2 else "Кубок",
        )
        for i in range(count)
    ]
    page.locator("#file").set_input_files(
        dict(
            name="races.json",
            mimeType="application/json",
            buffer=json.dumps({"format": "virage-race-v1", "races": runs}).encode(),
        )
    )
    expect(page.locator("#stats strong").first).to_have_text(str(count))
    return runs


def test_rename_delete_sync_and_undo_by_import(running):
    archive = running
    runs = load_sample_archive(archive, 3)
    peer = archive.context.new_page()
    peer.goto(URL + "admin/")
    for page in (archive, peer):
        page.locator("#rows .race-link button").first.click()
    archive.locator("#rename").click()
    archive.locator("#newName").fill("  ")
    archive.locator("#saveName").click()
    expect(archive.locator("#renameError")).to_contain_text("Введите название")
    archive.locator("#newName").fill("  Кубок <A>  ")
    archive.locator("#saveName").click()
    for page in (archive, peer):
        expect(page.locator("#runTitle")).to_contain_text("Кубок <A>")
        expect(page.locator("#rows .race-link button").last).to_have_text("Кубок")
    stored = archive.evaluate("raceArchive.all()")
    assert sorted(stored, key=lambda r: r["started_at"]) == [
        runs[0],
        runs[1],
        {**runs[2], "name": "Кубок <A>"},
    ]
    archive.locator("#deleteOne").click()
    archive.locator("#cancelDelete").click()
    assert len(archive.evaluate("raceArchive.all()")) == 3
    archive.locator("#deleteOne").click()
    with archive.expect_download() as download:
        archive.locator("#saveSelection").click()
    assert json.loads(download.value.path().read_text())["races"] == [{**runs[2], "name": "Кубок <A>"}]
    archive.locator("#confirmDelete").click()
    for page in (archive, peer):
        expect(page.locator("#detail")).to_be_hidden()
        expect(page.locator("#rows tbody tr")).to_have_count(2)
    archive.locator("#file").set_input_files(
        dict(name="restore.json", mimeType="application/json", buffer=download.value.path().read_bytes())
    )
    expect(peer.locator("#rows tbody tr")).to_have_count(3)
    expect(peer.locator("#rows")).to_contain_text("Кубок <A>")


def test_delete_cutoff_and_concurrent_rename(running):
    page = running
    runs = load_sample_archive(page, 4)
    page.locator("#cleanup").click()
    expect(page.locator("#confirmDelete")).to_be_disabled()
    page.locator("#cutoff").fill("2026-01-03")
    expect(page.locator("#confirmDelete")).to_have_text("Удалить (2)")
    peer = page.context.new_page()
    peer.goto(URL + "admin/")
    peer.locator("#rows .race-link button").last.click()
    peer.locator("#rename").click()
    peer.locator("#newName").fill("Новая редакция")
    peer.locator("#saveName").click()
    expect(peer.locator("#runTitle")).to_contain_text("Новая редакция")
    page.locator("#confirmDelete").click()
    expect(page.locator("#deleteError")).to_contain_text("Архив изменился")
    assert len(page.evaluate("raceArchive.all()")) == 4
    page.locator("#cancelDelete").click()
    page.locator("#cleanup").click()
    page.locator("#cutoff").fill("2026-01-03")
    page.locator("#confirmDelete").click()
    expect(page.locator("#rows tbody tr")).to_have_count(2)
    page.reload()
    assert sorted(page.evaluate("raceArchive.all()"), key=lambda r: r["started_at"]) == runs[2:]


def test_reports_all_pages_and_filters(running):
    import csv
    import io

    page = running
    runs = load_sample_archive(page, 41)
    page.locator("#pageSize").select_option("10")
    expect(page.locator("#range")).to_have_text("1–10 из 41")
    page.locator("#pageLinks button").last.click()
    expect(page.locator("#range")).to_have_text("41–41 из 41")
    expect(page.locator("#next")).to_be_disabled()
    page.locator("#reports").click()

    def report_csv(kind):
        page.locator("#reportKind").select_option(kind)
        with page.expect_download() as download:
            page.locator("#reportCSV").click()
        return list(csv.DictReader(io.StringIO(download.value.path().read_text(encoding="utf-8-sig"))))

    groups = report_csv("groups")
    assert {r["race_name"]: int(r["races"]) for r in groups} == {"Кубок": 21, "Финал": 20}
    assert sum(int(r["laps"]) for r in groups) == sum(d["laps"] for run in runs for d in run["results"])
    podiums = report_csv("podiums")
    assert len(podiums) == 2
    for driver in podiums:
        assert int(driver["wins"]) == sum(run["results"][0]["name"] == driver["driver"] for run in runs)
        assert int(driver["podiums"]) == 41
    fastest = report_csv("fastest")
    assert len(fastest) == 2
    for driver in fastest:
        assert int(driver["best_ms"]) == min(
            p["lap_ms"]
            for run in runs
            for p in run["passings"]
            if p["name"] == driver["driver"] and p["status"] == "lap"
        )
    assert len(report_csv("protocol")) == 82
    page.locator("#closeReport").click()
    page.locator("#raceName").fill("финал")
    page.locator("#driver").fill("#222")
    page.locator("#apply").click()
    expect(page.locator("#stats strong").first).to_have_text("20")
    page.locator("#reports").click()
    assert len(report_csv("protocol")) == 20
    assert report_csv("fastest")[0]["driver"] == "Лев"
    assert len(report_csv("groups")) == 1


@pytest.mark.parametrize("scoring,leader", [("laps", 1), ("bestLap", 2), ("best3", 3)])
def test_independent_start_and_scoring(running, scoring, leader):
    page = running
    page.locator("#raceName").fill("Квалификация")
    page.locator("#raceMode").select_option("staggered")
    page.locator("#raceScoring").select_option(scoring)
    page.evaluate("transponderNames={1:'Анна',2:'Лев',3:'Ира',4:'Игорь'};launchRace()")
    # A single quick lap must not beat a faster consecutive series.
    samples = {1: [10, 10, 10, 10, 10], 2: [3, 19, 4, 18], 3: [15, 6, 5, 6], 4: [5, 5]}
    events = []
    for tid, laps in samples.items():
        tick = tid * 1000
        events.append((tick, tid))
        for duration in laps:
            tick += duration * 1000
            events.append((tick, tid))
    for tick, tid in sorted(events):
        packet(page, tid, tick)
    assert page.evaluate("getRaceSortedEntries()[0].tid") == str(leader)
    expect(page.locator("#raceResultsBody tr").first).to_contain_text(f"#{leader}")
    page.locator("#raceStopBtn").click()
    (run,) = saved(page)
    assert run["mode"] == "staggered" and run["scoring"] == scoring
    assert run["results"][0]["tid"] == leader
    assert {r["tid"]: r["total_ms"] for r in run["results"]} == {
        k: sum(v) * 1000 for k, v in samples.items()
    }
    if scoring == "best3":
        assert run["results"][-1]["position"] is None
        expect(page.locator("#raceResultsBody tr").last.locator("td").first).to_have_text("—")
    page.goto(URL + "admin/")
    page.locator("#scoring").select_option(scoring)
    page.locator("#apply").click()
    expect(page.locator("#rows")).to_contain_text({1: "Анна", 2: "Лев", 3: "Ира"}[leader])
    page.locator("#reports").click()
    page.locator("#reportKind").select_option("best3")
    expect(page.locator("#reportBody tbody tr")).to_have_count(3)
    top = page.locator("#reportBody tbody tr").first
    expect(top).to_contain_text("Ира")
    expect(top).to_contain_text("2–4")
    expect(top).to_contain_text("00:17.000")
    with page.expect_download() as csv:
        page.locator("#reportCSV").click()
    assert '"17000","2–4","6000","5000","6000"' in csv.value.path().read_text()
    if scoring == "best3":
        page.locator("#reportKind").select_option("podiums")
        row = page.locator("#reportBody tbody tr").filter(has_text="Игорь")
        expect(row.locator("td").nth(6)).to_have_text("0")


def test_named_calls_live_gates_and_import(running, chromium):
    page = running
    page.locator("#raceName").fill("По именам")
    page.locator("#raceMode").select_option("named")
    page.locator("#raceStartBtn").click()
    expect(page.locator("#cdCancel")).to_have_count(0)
    page.evaluate("transponderNames={1:'Аня',2:'Петя',3:'Лев'}; saveTransponderNames();")
    page.get_by_role("button", name="Петя выше").click()
    page.locator("#namedList input").last.uncheck()
    page.locator("#callInterval").fill("10")
    page.reload()
    expect(page.locator("#namedList label").first).to_contain_text("Петя")
    expect(page.locator("#namedList input").last).not_to_be_checked()
    with page.context.expect_page() as popup:
        page.locator("#raceData").click()
    viewer = popup.value
    page.evaluate("launchRace()")
    expect(viewer.locator("#live .call")).to_contain_text("Старт · Петя")
    packet(page, 1, 1000)
    packet(page, 3, 1200)
    packet(page, 2, 1500)
    packet(page, 2, 8500)
    page.evaluate("raceStartTime -= 10000; raceArchiveData.started_at=raceStartTime; updateCall()")
    expect(viewer.locator("#live .call")).to_contain_text("Старт · Аня")
    packet(page, 1, 11500)
    packet(page, 1, 15500)
    expect(viewer.locator("#live tbody tr").first).to_contain_text("Аня")
    page.locator("#raceStopBtn").click()
    (run,) = saved(page)
    assert [d["tid"] for d in run["lineup"]] == [2, 1] and run["interval_ms"] == 10000
    assert [p["status"] for p in run["passings"]] == [
        "early",
        "unlisted",
        "start",
        "lap",
        "start",
        "lap",
    ]
    assert [(r["tid"], r["total_ms"]) for r in run["results"]] == [(1, 4000), (2, 7000)]
    expect(viewer.locator("#rows")).to_contain_text("По именам")
    with viewer.expect_download() as backup:
        viewer.locator("#backup").click()
    target = chromium.new_page()
    try:
        target.goto(URL + "admin/")
        expect(target.locator("#restore")).to_be_enabled()
        target.locator("#file").set_input_files(
            dict(name="saved.json", mimeType="application/json", buffer=backup.value.path().read_bytes())
        )
        expect(target.locator("#rows tbody tr")).to_have_count(1)
        target.locator("#rows .race-link button").click()
        expect(target.locator("#run")).to_contain_text("Петя #2 → Аня #1")
        expect(target.locator("#run")).to_contain_text("До вызова")
        expect(target.locator("#run")).to_contain_text("Вне списка")
        assert target.evaluate("raceArchive.all()") == [run]
    finally:
        target.close()


def test_personal_deadline_and_grace(running):
    page = running
    page.locator("#raceMode").select_option("staggered")
    page.locator("#raceName").fill("Отбор")
    page.locator("#raceDuration").fill("1")
    page.locator("#raceGrace").select_option("30")
    page.evaluate("transponderNames={1:'Анна',2:'Ира'}; launchRace()")
    for tid, tick in [(1, 1000), (2, 2000), (1, 56500), (2, 58000), (1, 91000), (2, 92001)]:
        packet(page, tid, tick)
    page.locator("#raceStopBtn").click()
    (run,) = saved(page)
    first, second = run["results"]
    assert first["finished"] and first["total_ms"] == 90000 and first["laps"] == 2
    assert second["timed_out"] and second["laps"] == 1
    assert run["passings"][-1]["status"] == "timeout"


def test_shared_places_and_no_cross_race_triples(running):
    page = running
    page.locator("#raceName").fill("Парный")
    page.locator("#raceScoring").select_option("best3")
    page.evaluate("transponderNames={1:'Ира',2:'Лев',3:'Анна',4:'Ян'};launchRace()")
    for tick in (4000, 8000, 12000, 16000):
        for tid in (1, 2, 3, 4):
            if tid == 4 and tick == 16000:
                continue
            packet(page, tid, tick if tid != 3 else tick + tick // 4)
    page.locator("#raceStopBtn").click()
    (run,) = saved(page)
    assert [r["position"] for r in run["results"]] == [1, 1, 3, None]
    page.locator("#raceResetBtn").click()
    page.evaluate("launchRace()")
    for tick in (23000, 27000, 31000):
        packet(page, 4, tick)
    page.locator("#raceStopBtn").click()
    saved(page)
    page.goto(URL + "admin/")
    page.locator("#reports").click()
    page.locator("#reportKind").select_option("best3")
    expect(page.locator("#reportBody tbody tr")).to_have_count(3)
    expect(page.locator("#reportBody")).not_to_contain_text("Ян")
