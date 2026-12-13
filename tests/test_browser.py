"""Drive the real UI + Robitronic packet parser, without a physical USB decoder."""

import secrets
import threading
from contextlib import contextmanager

import pytest
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

from ops.local import preview

URL = "http://127.0.0.1:8791/"


class Quiet(WSGIRequestHandler):
    def log(self, *args):
        pass


@contextmanager
def site(folder, password):
    app, vault = preview(folder, password)
    server = make_server("127.0.0.1", 8791, app, request_handler=Quiet)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield vault
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
        vault.db.close()


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture
def running(tmp_path, chromium):
    password = secrets.token_urlsafe(24)
    with site(tmp_path, password) as vault:
        context = chromium.new_context()
        page = context.new_page()
        errors = []
        requests = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r) if "/api/" in r.url else None)
        page.goto(URL)
        page.wait_for_function("document.getElementById('browserId').textContent.length === 36")
        yield page, vault.db, requests, password
        context.close()
        assert not errors


def packet(page, tid, tick):
    page.evaluate(
        """([tid,tick]) => {
        const bytes = new Uint8Array([13,0,0x84,tid,tid>>8,0,0,tick,tick>>8,tick>>16,tick>>24,0,0]);
        handleInputReport({reportId:13,data:new DataView(bytes.buffer)});
    }""",
        [tid, tick],
    )


def race(page, name="Аня"):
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


def test_offline_reopen_and_retry(running):
    page, db, requests, _ = running
    browser = page.locator("#browserId").inner_text()
    page.context.set_offline(True)
    race(page)
    page.locator("#raceStopBtn").click()
    expect(page.locator("#archiveRetry")).to_be_visible()
    expect(page.locator("#raceExcelBtn")).to_be_visible()
    page.locator("#raceResetBtn").click()
    page.context.set_offline(False)
    page.reload()
    expect(page.locator("#browserId")).to_have_text(browser)
    expect(page.locator("#archiveRetry")).to_be_visible()
    race(page, "Вася")
    expect(page.locator("#archiveRetry")).to_be_hidden()
    assert not requests
    page.locator("#raceStopBtn").click()
    expect(page.locator("#archiveStatus")).to_have_text("Результаты сохранены")
    assert len(requests) == 1
    assert len(requests[0].post_data_json["races"]) == 2
    assert db.execute("SELECT count(*) FROM races").fetchone()[0] == 2
    assert db.execute("SELECT count(*) FROM browsers").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM passings").fetchone()[0] == 8


def test_lost_receipt_and_clear(running):
    page, db, requests, _ = running

    def without_receipt(route):
        assert route.fetch().ok
        route.abort()

    page.route("**/api/v1/races", without_receipt, times=1)
    race(page)
    page.locator("#clearBtn").click()
    assert not requests
    page.locator("#raceStopBtn").click()
    expect(page.locator("#archiveRetry")).to_be_visible()
    page.locator("#raceResetBtn").click()
    page.locator("#archiveRetry").click()
    expect(page.locator("#archiveStatus")).to_have_text("Результаты сохранены")
    assert len(requests) == 2
    assert db.execute("SELECT count(*) FROM races").fetchone()[0] == 1
    assert tuple(db.execute("SELECT laps, best_ms, best3_ms, avg_ms FROM results").fetchone()) == (
        3,
        3000,
        10800,
        3600,
    )


def test_pause_unknown_driver_and_no_practice(running):
    page, db, requests, _ = running
    page.evaluate("transponderNames['75']='Лев'")
    packet(page, 75, 100)
    page.evaluate("launchRace()")
    packet(page, 77, 3300)
    packet(page, 77, 6400)
    page.locator("#regNameInput").fill('Ника "Тест"')
    page.locator("#regSaveBtn").click()
    page.locator("#racePauseBtn").click()
    packet(page, 77, 9400)
    assert not requests
    page.locator("#raceStopBtn").click()
    expect(page.locator("#archiveStatus")).to_have_text("Результаты сохранены")
    packet(page, 75, 12500)
    assert len(requests) == 1
    assert [tuple(r) for r in db.execute("SELECT name,status FROM passings ORDER BY n")] == [
        ('Ника "Тест"', "start"),
        ('Ника "Тест"', "lap"),
        ('Ника "Тест"', "paused"),
    ]
    assert db.execute("SELECT pauses FROM races").fetchone()[0] != "[]"


def test_admin_browser_and_csv(running, tmp_path):
    page, _, requests, password = running
    malicious = '=1+1,"<b>Это имя</b>"'
    race(page, malicious)
    page.locator("#raceStopBtn").click()
    expect(page.locator("#archiveStatus")).to_have_text("Результаты сохранены")
    browser = page.locator("#browserId").inner_text()
    page.goto(URL + "admin/")
    expect(page.locator("#dashboard")).to_be_hidden()
    page.locator("#password").fill("wrong")
    page.locator("#enter").click()
    expect(page.locator("#loginMessage")).to_have_text("Неверный пароль.")
    page.locator("#password").fill(password)
    page.locator("#enter").click()
    expect(page.locator("#rows tbody tr")).to_have_count(1)
    page.locator("#rows button.link").first.click()
    expect(page.locator("#detail")).to_be_visible()
    expect(page.locator("#run")).to_contain_text(malicious)
    expect(page.locator("#run")).to_contain_text("00:10.800")
    expect(page.locator("#run b")).to_have_count(0)
    page.locator("#close").click()
    page.locator("#browser").fill(browser[0:10])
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
    assert all(password not in req.url for req in requests)
    assert not page.evaluate("Object.keys(localStorage).some(k => k.match(/token|session|password/i))")
    for width in [1440, 768, 390, 320]:
        page.set_viewport_size({"width": width, "height": 820})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#driver").fill("несуществующий")
    page.locator("#apply").click()
    expect(page.locator("#rows")).to_contain_text("Ничего не найдено")
    page.locator("#logout").click()
    expect(page.locator("#dashboard")).to_be_hidden()
    expect(page.locator("#rows")).to_be_empty()
    expect(page.locator("#password")).to_have_value("")


@pytest.mark.parametrize("mode", ["staggered", "mass"])
def test_timed_finish(running, mode):
    page, db, requests, _ = running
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
    assert not requests
    entries = page.evaluate("getRaceSortedEntries()")
    page.locator("#raceStopBtn").click()
    expect(page.locator("#archiveStatus")).to_have_text("Результаты сохранены")
    assert len(requests) == 1
    assert [
        tuple(r)
        for r in db.execute("SELECT position,tid,total_ms,laps,finished FROM results ORDER BY position")
    ] == [(e["pos"], int(e["tid"]), e["totalTime"], e["lapsCount"], True) for e in entries]
    assert db.execute("SELECT count(*) FROM passings WHERE status='finished'").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM passings WHERE status='late'").fetchone()[0] == (
        mode == "mass"
    )


def test_browser_ids_tabs_and_contexts(running, chromium):
    page, _, requests, _ = running
    browser = page.locator("#browserId").inner_text()
    other = page.context.new_page()
    other.goto(URL)
    expect(other.locator("#browserId")).to_have_text(browser)
    other.close()
    isolated = chromium.new_context()
    other = isolated.new_page()
    other.goto(URL)
    other.wait_for_function("document.getElementById('browserId').textContent.length === 36")
    assert other.locator("#browserId").inner_text() != browser
    isolated.close()
    page.evaluate("launchRace(); stopRace()")
    expect(page.locator("#raceResetBtn")).to_be_visible()
    assert not requests


def test_archive_link_keeps_race_open(running):
    page, _, requests, _ = running
    page.evaluate("launchRace()")
    link = page.get_by_role("link", name="Все заезды")
    expect(page.locator("#browserId + a")).to_have_text("Все заезды")
    with page.context.expect_page() as opened:
        link.click()
    archive = opened.value
    expect(archive).to_have_url(URL + "admin/")
    expect(archive.locator("#password")).to_be_visible()
    expect(archive.locator("#dashboard")).to_be_hidden()
    expect(page.locator("#raceStopBtn")).to_be_visible()
    assert page.evaluate("raceActive")
    assert not requests
    archive.close()


def test_blocked_storage_and_503(running):
    page, _, requests, _ = running
    page.add_init_script("""
        for (const key of ['localStorage','indexedDB']) Object.defineProperty(window,key,{
            get() {throw new Error('Blocked');}
        });
    """)
    page.route("**/api/v1/races", lambda route: route.fulfill(status=503, body="{}"))
    page.reload()
    expect(page.locator("#archiveStatus")).to_contain_text("Временное хранение")
    race(page)
    page.locator("#raceStopBtn").click()
    expect(page.locator("#archiveStatus")).to_contain_text("503")
    with page.expect_download() as file:
        page.locator("#raceExcelBtn").click()
    assert file.value.suggested_filename.endswith(".xls")
    page.locator("#raceResetBtn").click()
    page.locator("#raceStartBtn").click()
    page.locator("#cdCancel").click()
    assert len(requests) == 1
    expect(page.locator("#raceStartBtn")).to_be_enabled()


def test_decoder_controls_and_back_to_back_races(running):
    page, db, requests, _ = running
    # Only the CP2110 is simulated. Exercise connect, countdown, fragmented HID frames,
    # operator controls and a second finish while the server is still answering.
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
    page.locator("#raceDuration").fill("0")
    page.get_by_role("button", name="Старт").click()
    expect(page.locator("#raceStopBtn")).to_be_visible(timeout=10000)
    page.evaluate("sendFrame(312,1000)")
    page.locator("#regNameInput").fill("Ира")
    page.locator("#regSaveBtn").click()
    page.evaluate("sendFrame(312,5000)")
    assert not requests
    held = []
    page.route("**/api/v1/races", lambda route: held.append(route), times=1)
    with page.expect_request("**/api/v1/races"):
        page.get_by_role("button", name="Конец гонки").click()
    expect(page.locator("#raceReportBtn")).to_be_visible()
    page.locator("#raceResetBtn").click()
    page.evaluate("launchRace(); sendFrame(312,9000);sendFrame(312,13000);")
    page.get_by_role("button", name="Конец гонки").click()
    expect(page.locator("#archiveStatus")).to_contain_text("Ожидают отправки")
    assert len(held) == 1
    held[0].continue_()
    expect(page.locator("#archiveStatus")).to_have_text("Результаты сохранены")
    assert len(requests) == 2
    assert db.execute("SELECT count(*) FROM races").fetchone()[0] == 2
    assert [tuple(row) for row in db.execute("SELECT tid,name,laps,best_ms FROM results")] == [
        (312, "Ира", 1, 4000),
        (312, "Ира", 1, 4000),
    ]
    page.locator("#connectBtn").click()
    expect(page.locator("#statusText")).to_have_text("Отключено")


def test_browser_names_filter_and_export(running, tmp_path):
    page, db, _, password = running
    from server.api import now_ms
    from server.examples import seed

    with db:
        seed(db, now_ms())
    page.goto(URL + "admin/")
    page.locator("#password").fill(password)
    page.locator("#enter").click()
    expect(page.locator("#rows tbody tr")).to_have_count(6)
    page.locator("#scope").select_option("real")
    expect(page.locator("#rows")).to_contain_text("Ничего не найдено")
    page.locator("#scope").select_option("demo")
    page.locator("[data-tab=browsers]").click()
    expect(page.locator("#rows tbody tr")).to_have_count(2)
    first = page.locator("#rows tbody tr").first
    first.locator(".edit-name").click()
    name = '=Трасса "<b>А</b>"'
    page.locator("#browserName").fill(name)
    page.locator("#nameSave").click()
    expect(first).to_contain_text(name)
    expect(first.locator("b")).to_have_count(0)
    expect(page.locator("#rows tbody tr").last).to_contain_text("Малый зал")
    page.locator("#browser").fill("тРАССА")
    page.locator("[data-tab=races]").click()
    expect(page.locator("#rows tbody tr")).to_have_count(3)
    with page.expect_download() as file:
        page.locator("#csv").click()
    csv = tmp_path / "aliases.csv"
    file.value.save_as(csv)
    raw = csv.read_text(encoding="utf-8-sig")
    assert "browser_name,is_demo" in raw and "'=Трасса" in raw and len(raw.splitlines()) == 4
    page.locator("#rows tbody tr .link").first.click()
    expect(page.locator("#detail")).to_contain_text(name)
    page.locator("#detail .edit-name").click()
    page.locator("#browserName").fill("")
    page.locator("#nameSave").click()
    expect(page.locator("#detail")).to_contain_text("Без имени")
    page.locator("#close").click()
    expect(page.locator("#rows tbody tr")).to_have_count(3)
    expect(page.locator("#rows")).not_to_contain_text(name)
    assert db.execute("SELECT count(*) FROM browser_labels WHERE name=''").fetchone()[0] == 1


def test_timing_unaffected_if_archive_script_does_not_load(running):
    page, _, requests, _ = running
    page.route("**/archive.js", lambda route: route.abort())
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
    assert not requests
