"""Browser checks at the public entry point. See docs/maintenance.md for the Chrome setup."""

import re
import threading
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

import pytest
from werkzeug.serving import make_server

from conftest import INTERIOR, STASH, WORLD, fixture_jpeg
from map76.app import create_app
from map76.snapshots import data_root

pw = pytest.importorskip("playwright.sync_api", reason="Install Playwright to run the browser checks.")
CELL = "Vault-Tec Ag Research Center"


@contextmanager
def serve(root):
    server = make_server("127.0.0.1", 0, create_app(root), threaded=True)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.fixture
def installed(install_snapshot):
    with serve(data_root()) as url:
        yield url, install_snapshot


def test_theme_follows_device_until_chosen_and_keeps_map_state(chrome, installed):
    url, install = installed
    install()
    page = chrome.new_page(color_scheme="light")
    try:
        page.goto(url)
        switch = page.get_by_role("switch", name="Dark mode")
        pw.expect(switch).to_be_visible(timeout=2000)
        pw.expect(switch).not_to_be_checked()
        page.emulate_media(color_scheme="dark")
        pw.expect(switch).to_be_checked()
        pw.expect(page.locator(".panel")).to_have_css("background-color", "rgb(19, 23, 26)")

        page.get_by_role("searchbox").fill("caps stash")
        page.locator(".result").filter(has_text="Appalachia").click()
        page.get_by_label("Select a pin").select_option(str(0x7EC7))
        popup = page.locator(".leaflet-popup-content-wrapper")
        pw.expect(popup).to_be_visible()
        zoom = page.locator("#zoom-level").inner_text()
        switch.press("Space")
        pw.expect(switch).not_to_be_checked()
        pw.expect(popup).to_have_css("background-color", "rgb(253, 246, 227)")
        pw.expect(page.get_by_label("Select a pin")).to_have_value(str(0x7EC7))
        assert page.locator("#zoom-level").inner_text() == zoom
        page.get_by_role("button", name="Back to results").click()
        pw.expect(page.get_by_role("searchbox")).to_have_value("caps stash")
        page.reload()
        pw.expect(switch).not_to_be_checked()
        pw.expect(page.locator(".panel")).to_have_css("background-color", "rgb(253, 246, 227)")
    finally:
        page.close()


def test_theme_switch_works_while_map_script_is_loading(chrome, installed):
    url, install = installed
    install()
    page = chrome.new_page(color_scheme="dark")
    try:
        pending = []
        page.route("**/static/app.js", pending.append)
        page.goto(url, wait_until="commit")
        page.wait_for_function("document.readyState === 'interactive'", timeout=3000)
        switch = page.get_by_role("switch", name="Dark mode")
        pw.expect(switch).to_be_checked(timeout=1500)
        switch.click()
        pw.expect(page.locator(".panel")).to_have_css("background-color", "rgb(253, 246, 227)")
        pending.pop().continue_()
        page.wait_for_load_state()
        pw.expect(switch).not_to_be_checked()
    finally:
        page.close()


def test_theme_still_switches_with_storage_blocked(chrome, installed):
    url, install = installed
    install()
    page = chrome.new_page(color_scheme="light")
    try:
        page.add_init_script("""Object.defineProperty(window, 'localStorage', {
            get() { throw new DOMException('Storage blocked', 'SecurityError'); }
        })""")
        page.goto(url)
        switch = page.get_by_role("switch", name="Dark mode")
        pw.expect(switch).to_be_visible(timeout=2000)
        switch.click()
        pw.expect(page.locator(".panel")).to_have_css("background-color", "rgb(19, 23, 26)")
        pw.expect(page.get_by_role("searchbox")).to_be_enabled()
        switch.click()
        pw.expect(switch).not_to_be_checked()
    finally:
        page.close()


@pytest.mark.parametrize("width,height", [(1280, 800), (390, 844)])
def test_stash_lookup_entrance_and_return(chrome, installed, width, height):
    url, install = installed
    digest = install()
    phone = width < 600
    page = chrome.new_page(viewport={"width": width, "height": height}, has_touch=phone)
    errors, requests = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: requests.append(urlsplit(r.url).path))
    try:
        assert page.goto(url).status == 200
        query = page.get_by_role("searchbox", name="Find an object")
        query.fill("caps stash")
        results = page.get_by_role("region", name="Search results")
        indoor = results.get_by_role("button").filter(has_text=CELL).filter(has_not_text="Test locker")
        indoor.click()
        pw.expect(page.get_by_role("heading", name=CELL, exact=True)).to_be_visible()
        pw.expect(page.get_by_text("Coordinate grid", exact=True)).to_be_visible()
        page.get_by_label("Select a pin").select_option(str(0x133B1))
        detail = page.get_by_role("region", name="Pin details")
        pw.expect(detail).to_contain_text("312.70")
        if phone:
            page.get_by_role("button", name="Hide panel").click()
            pw.expect(page.get_by_label("Select a pin")).not_to_be_visible()
            page.get_by_role("button", name="Show panel").click()
        # Change the real active snapshot. The open page must keep using the first.
        install(prepare=lambda db: db.execute("UPDATE Entity SET editorID='Changed' WHERE entityFormID=?", (STASH,)))
        page.get_by_role("button", name="Show entrance").click()
        pw.expect(page.get_by_role("heading", name="Appalachia", exact=True)).to_be_visible()
        pw.expect(detail).to_contain_text("00012E11")
        pw.expect(detail).to_contain_text("-118731.05")
        pw.expect(detail).to_contain_text(CELL)
        page.get_by_role("button", name="Return indoors").click()
        pw.expect(detail).to_contain_text("000133B1")
        pw.expect(detail).to_contain_text("-763.51")
        page.get_by_role("button", name="Back to results").click()
        pw.expect(query).to_have_value("caps stash")
        results.get_by_role("button").filter(has_text="Appalachia").press("Enter")
        page.get_by_label("Select a pin").select_option(str(0x7EC7))
        pw.expect(detail).to_contain_text("00007EC7")
        pw.expect(detail).to_contain_text("24880.64")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert requests.count("/api/status") == 1
        assert all(f"/api/{digest}/" in path for path in requests if path.startswith("/api/") and path != "/api/status")
        assert not errors
    finally:
        page.close()


@pytest.mark.parametrize("active", [None, '{"id":123}'])
def test_first_run_has_operator_action_without_map(chrome, installed, active):
    url, _ = installed
    if active:
        root = data_root()
        root.mkdir()
        (root / "active.json").write_text(active)
    page = chrome.new_page()
    try:
        assert page.goto(url).status == 200
        pw.expect(page.get_by_role("alert")).to_contain_text("map76.update")
        pw.expect(page.get_by_role("searchbox")).not_to_be_enabled()
        pw.expect(page.locator(".leaflet-container")).to_have_count(0)
    finally:
        page.close()


@pytest.mark.parametrize("source", ["mouse", "touch"])
def test_pinching_map_changes_map_scale_not_page_scale(chrome, installed, source):
    # Chrome calls the desktop trackpad source "mouse" in its gesture protocol.
    url, install = installed
    install()
    mobile = source == "touch"
    page = chrome.new_page(has_touch=mobile, is_mobile=mobile,
                           viewport={"width": 390 if mobile else 1280, "height": 800})
    try:
        page.goto(url)
        page.locator(".leaflet-tile-loaded").first.wait_for()
        box = page.locator("#map").bounding_box()
        origin = {"x": round(box["x"] + box["width"] * .6),
                  "y": round(box["y"] + box["height"] * .5)}
        session = page.context.new_cdp_session(page)
        level = page.locator("#zoom-level")
        initial = float(level.inner_text().split()[-1])
        for scale, expected in [(2, initial + 1), (.5, initial)]:
            session.send("Input.synthesizePinchGesture", {
                **origin, "scaleFactor": scale, "gestureSourceType": source, "relativeSpeed": 800
            })
            if mobile:
                # Chrome's synthetic touch also includes travel to pass its pinch threshold.
                page.wait_for_function("""z => Math.abs(Number(
                    document.querySelector('#zoom-level').textContent.slice(5)) - z) <= 0.5""", arg=expected)
            else:
                pw.expect(level).to_have_text(f"Zoom {expected:g}")
            assert page.evaluate("visualViewport.scale") == 1
    finally:
        page.close()


def test_wheel_and_safari_pinch_are_scoped_to_map(chrome, installed):
    url, install = installed
    install()
    page = chrome.new_page()
    try:
        page.goto(url)
        page.locator(".leaflet-tile-loaded").first.wait_for()
        level = page.locator("#zoom-level")
        initial = float(level.inner_text().split()[-1])
        page.locator("#map").hover()
        page.mouse.wheel(0, -120)
        page.wait_for_function("z => Number(document.querySelector('#zoom-level').textContent.slice(5)) > z", arg=initial)
        page.mouse.wheel(0, 120)
        pw.expect(level).to_have_text(f"Zoom {initial:g}")

        # Exercise WebKit's cumulative GestureEvent.scale contract without hardware.
        def gesture(target, name, scale):
            return target.evaluate("""(el, [name, scale]) => {
                const r = el.getBoundingClientRect();
                const event = new MouseEvent(name, {bubbles: true, cancelable: true,
                    clientX: r.x + r.width / 2, clientY: r.y + r.height / 2});
                Object.defineProperty(event, 'scale', {value: scale});
                return el.dispatchEvent(event);
            }""", [name, scale])

        panel = page.locator("#panel-body")
        assert gesture(panel, "gesturestart", 1)
        canvas = page.locator("#map")
        assert not gesture(canvas, "gesturestart", 1)
        assert not gesture(canvas, "gesturechange", 2)
        pw.expect(level).to_have_text(f"Zoom {initial + 1:g}")
        assert not gesture(canvas, "gesturechange", 1)
        assert not gesture(canvas, "gestureend", 1)
        pw.expect(level).to_have_text(f"Zoom {initial:g}")
    finally:
        page.close()


def test_paging_exact_groups_and_empty_space(chrome, installed):
    url, install = installed
    long_label = "Huge " + "q" * 1100

    def prepare(db):
        db.execute("""INSERT INTO Space SELECT 123,'Other',spaceDisplayName,0,0,0,0,100,0,0
                      FROM Space WHERE spaceFormID=?""", (INTERIOR,))
        db.executemany("""INSERT INTO Position
            (spaceFormID,referenceFormID,instanceFormID,lockLevel,label,x,y,z,rotX,rotY,rotZ,initiallyDisabled)
            VALUES (?,?,?,NULL,?,1,2,3,0,0,0,0)""", [
                (WORLD, STASH, 1000 + i, long_label if i < 502 else f"More {i}")
                for i in range(558)])

    install(prepare=prepare)
    page = chrome.new_page()
    point_urls = []
    page.on("request", lambda r: point_urls.append(parse_qs(urlsplit(r.url).query))
            if "/points?" in r.url else None)
    try:
        assert page.goto(url).status == 200
        query = page.get_by_role("searchbox")
        query.fill("More")
        page.get_by_role("button", name="Next results").click()
        results = page.get_by_role("region", name="Search results")
        pw.expect(results).to_contain_text("More 557")
        query.fill("Huge")
        results.get_by_role("button").filter(has_text="Huge").click()
        pw.expect(page.get_by_label("Select a pin").locator("option")).to_have_count(501)
        page.get_by_role("button", name="Next pins").click()
        pw.expect(page.get_by_label("Select a pin").locator("option")).to_have_count(3)
        page.get_by_label("Select a pin").select_option("1501")
        pw.expect(page.get_by_role("region", name="Pin details")).to_contain_text("000005DD")
        assert [p["offset"] for p in point_urls] == [["0"], ["500"]]
        assert all(re.fullmatch("[a-f0-9]{64}", p["group"][0]) and "lock" not in p and "label" not in p
                   for p in point_urls)
        page.get_by_role("button", name="Back to results").click()
        query.fill("")
        page.get_by_label("Search area").select_option("123")
        pw.expect(results).to_contain_text("No placements")
        pw.expect(page.get_by_text("No direct outdoor entrance", exact=False)).to_be_visible()
    finally:
        page.close()


def test_phone_results_visible_and_overview_fits_whole_map(chrome, installed):
    url, install = installed
    install()
    page = chrome.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    try:
        page.goto(url)
        page.get_by_role("searchbox").fill("caps stash")
        first = page.locator(".result").first
        pw.expect(first).to_contain_text("CapsStash")
        pw.expect(first).to_be_in_viewport(ratio=1)
        page.get_by_role("button", name="Hide panel").tap()
        page.get_by_role("button", name="Overview").tap()
        # The top-left and bottom-right tile corners must both be inside the map.
        page.wait_for_load_state("networkidle")
        box = page.locator("#map").bounding_box()
        rects = page.locator(".leaflet-tile-loaded").evaluate_all(
            "tiles => tiles.map(t => { const r = t.getBoundingClientRect(); return [r.left,r.right,r.top,r.bottom]; })")
        assert rects
        assert min(r[0] for r in rects) >= box["x"] - 1
        assert max(r[1] for r in rects) <= box["x"] + box["width"] + 1
        assert min(r[2] for r in rects) >= box["y"] - 1
        assert max(r[3] for r in rects) <= box["y"] + box["height"] + 1
    finally:
        page.close()


def test_delayed_points_cannot_replace_another_space(chrome, installed):
    url, install = installed
    install()
    page = chrome.new_page()
    held = []
    page.route(f"**/points?space={INTERIOR}&*", lambda route: held.append((route, route.fetch())))
    try:
        page.goto(url)
        query = page.get_by_role("searchbox")
        query.fill("caps stash")
        results = page.get_by_role("region", name="Search results")
        results.get_by_role("button").filter(has_text=CELL).first.click()
        pw.expect(page.get_by_text("Loading pins…", exact=True)).to_be_visible()
        page.get_by_role("button", name="Back to results").click()
        results.get_by_role("button").filter(has_text="Appalachia").click()
        detail = page.get_by_role("region", name="Pin details")
        pw.expect(detail).to_contain_text("00007EC7")
        assert len(held) == 1
        route, response = held.pop()
        route.fulfill(response=response)
        page.wait_for_load_state("networkidle")
        pw.expect(detail).to_contain_text("00007EC7")
        pw.expect(page.get_by_role("heading", name="Appalachia", exact=True)).to_be_visible()
    finally:
        page.close()


def test_selection_across_searches_keeps_maps_and_exact_groups_separate(chrome, installed):
    url, install = installed
    install()
    page = chrome.new_page()
    page.set_default_timeout(5000)
    try:
        page.goto(url)
        query = page.get_by_role("searchbox")
        query.fill("Test locker")
        pw.expect(page.locator(".result")).to_have_count(1)
        page.get_by_role("button", name="Select multiple").click()
        page.get_by_role("checkbox").press("Space")
        query.fill("caps stash")
        boxes = page.get_by_role("checkbox")
        pw.expect(boxes).to_have_count(3)
        pw.expect(page.get_by_role("checkbox", name=re.compile("Test locker"))).to_be_checked()
        for box in boxes.all():
            if not box.is_checked():
                box.check()
        page.get_by_role("button", name="Show 3 on map").click()
        pins = page.get_by_label("Select a pin")
        pw.expect(pins.locator("option")).to_have_count(3)
        area = page.get_by_label("Selected area", exact=True)
        pw.expect(area).to_have_value(str(INTERIOR))
        pins.select_option("101")
        detail = page.get_by_role("region", name="Pin details")
        pw.expect(detail).to_contain_text("Test locker")
        page.get_by_role("button", name="Show entrance").click()
        pw.expect(area).to_be_hidden()
        pw.expect(detail).to_contain_text("00012E11")
        page.get_by_role("button", name="Return indoors").click()
        pw.expect(detail).to_contain_text("Test locker")
        pw.expect(pins).to_have_value("101")
        pins.select_option(str(0x133B1))
        pw.expect(detail).not_to_contain_text("Test locker")
        area.select_option(str(WORLD))
        pw.expect(page.locator("#map-title")).to_have_text("Appalachia")
        pw.expect(pins.locator("option")).to_have_count(2)
        pw.expect(detail).to_contain_text("00007EC7")
        page.get_by_role("button", name="Back to results").click()
        pw.expect(query).to_have_value("caps stash")
        pw.expect(page.get_by_role("checkbox", checked=True)).to_have_count(3)
    finally:
        page.close()


def test_combined_pin_pages_include_both_groups_and_retry_together(chrome, installed):
    url, install = installed

    def prepare(db):
        db.executemany("""INSERT INTO Position
            (spaceFormID,referenceFormID,instanceFormID,lockLevel,label,x,y,z,rotX,rotY,rotZ,initiallyDisabled)
            VALUES (?,?,?,NULL,?,1,2,3,0,0,0,0)""", (
                (WORLD, STASH, i, "Batch A" if i < 6000 else "Batch B") for i in range(1000, 8500)))
        db.execute("UPDATE Position SET label='Batch C' WHERE instanceFormID=8499")

    install(prepare=prepare)
    page = chrome.new_page()
    page.set_default_timeout(5000)
    page.route("**/points?*label=Batch+B*", lambda route: route.abort(), times=1)
    try:
        page.goto(url)
        page.get_by_role("searchbox").fill("Batch")
        pw.expect(page.locator(".result")).to_have_count(3)
        page.get_by_role("button", name="Select multiple").click()
        for box in page.get_by_role("checkbox").all():
            box.check()
        page.get_by_role("button", name="Show 3 on map").click()
        pw.expect(page.get_by_label("Select a pin")).to_be_disabled()
        page.get_by_role("button", name="Try again").click()
        choices = page.locator("#pin-select option[value]:not([value=''])")
        seen = []
        while True:
            pw.expect(choices.first).to_be_attached()
            values = choices.evaluate_all("options => options.map(o => Number(o.value))")
            assert min(values) < 6000 <= max(values)
            small = page.get_by_role("listitem").filter(has_text="Batch C")
            pw.expect(small).to_contain_text("1 of 1" if 8499 in values else "0 of 1")
            seen.extend(values)
            assert len(seen) <= 7500
            next_page = page.get_by_role("button", name="Next pins")
            if next_page.is_disabled():
                break
            next_page.click()
        assert sorted(seen) == list(range(1000, 8500))
        page.get_by_role("button", name="Previous pins").click()
        pw.expect(choices.first).to_be_attached()
        pw.expect(page.get_by_role("button", name="Next pins")).to_be_enabled()
    finally:
        page.close()


def test_keyboard_picks_survive_result_paging_in_both_directions(chrome, installed):
    url, install = installed

    def prepare(db):
        db.executemany("""INSERT INTO Position
            (spaceFormID,referenceFormID,instanceFormID,lockLevel,label,x,y,z,rotX,rotY,rotZ,initiallyDisabled)
            VALUES (?,?,?,'',?,1,2,3,0,0,0,0)""", (
                (WORLD, STASH, 1000 + i, f"Office {i:02}") for i in range(51)))

    install(prepare=prepare)
    page = chrome.new_page()
    try:
        page.goto(url)
        page.get_by_role("searchbox").fill("Office")
        page.get_by_role("button", name="Select multiple").press("Enter")
        first = page.get_by_role("checkbox", name=re.compile("Office 00"))
        last = page.get_by_role("checkbox", name=re.compile("Office 50"))
        pw.expect(first).to_be_focused()
        first.press("Space")
        page.get_by_role("button", name="Next results").press("Enter")
        pw.expect(last).to_be_focused()
        last.press("Space")
        page.get_by_role("button", name="Previous results").press("Enter")
        pw.expect(first).to_be_checked()
        pw.expect(first).to_be_focused()
        page.get_by_role("button", name="Show 2 on map").press("Enter")
        pins = page.get_by_label("Select a pin")
        pw.expect(pins.locator("option")).to_have_count(3)
        assert pins.locator("option").evaluate_all("opts => opts.map(o => o.value)") == ["", "1000", "1050"]
        pw.expect(page.locator("#pin-status")).to_contain_text("2 pins")
    finally:
        page.close()


def raster_pixel(page, space, zoom, u, v):
    """Locate a known native pixel on the rendered XYZ tile, in browser coordinates."""
    stride = 4096 / 2**zoom
    column, row = int(u // stride), int(v // stride)
    tile = page.locator(f'.leaflet-tile-loaded[src$="/tiles/{space}/{zoom}/{column}/{row}.jpg"]')
    tile.wait_for()
    box = tile.bounding_box()
    return (box["x"] + (u / stride - column) * box["width"],
            box["y"] + (v / stride - row) * box["height"])


@pytest.mark.parametrize("adjust_indoor_view", [False, True])
def test_phone_stash_and_door_keep_their_view_across_panel_changes(chrome, installed, adjust_indoor_view):
    url, install = installed
    install(members={"img/cell/VTecAgCenter01.jpg": fixture_jpeg()})
    page = chrome.new_page(viewport={"width": 375, "height": 667}, has_touch=True, is_mobile=True)
    page.set_default_timeout(5000)

    def view(space, u, v):
        # Measure a known point on the rendered artwork relative to the visible map center.
        page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        zoom = float(page.locator("#zoom-level").inner_text().split()[-1])
        x, y = raster_pixel(page, space, round(zoom), u, v)
        box = page.locator("#map").bounding_box()
        assert box["x"] < x < box["x"] + box["width"]
        assert box["y"] < y < box["y"] + box["height"]
        return zoom, x - box["x"] - box["width"] / 2, y - box["y"] - box["height"] / 2

    stash = (INTERIOR, 1460.97, 404.16)
    door = (WORLD, 1216.70, 1928.69)
    try:
        page.goto(url)
        page.get_by_role("button", name="Caps stash", exact=True).tap()
        page.locator(".result").filter(has_text=CELL).filter(has_not_text="Test locker").tap()
        pw.expect(page.locator("#pin-detail")).to_contain_text("000133B1")
        pw.expect(page.get_by_role("button", name="Show entrance")).to_be_visible()
        if adjust_indoor_view:
            page.get_by_role("button", name="Zoom out").tap()
            pw.expect(page.locator("#zoom-level")).to_have_text("Zoom 3")
            page.locator("#map").press("ArrowRight")
            pw.expect(page.locator(".leaflet-pan-anim")).to_have_count(0)
        indoor = view(*stash)
        if adjust_indoor_view:
            assert abs(indoor[1]) > 40
        page.get_by_role("button", name="Hide panel").tap()
        expanded = view(*stash)
        page.get_by_role("button", name="Show entrance").tap()
        pw.expect(page.locator(".leaflet-popup")).to_contain_text("00012E11")
        outside = view(*door)
        page.get_by_role("button", name="Show panel").tap()
        contracted = view(*door)
        pw.expect(page.locator(".leaflet-popup-close-button")).to_be_in_viewport(ratio=1, timeout=1500)
        page.get_by_role("button", name="Return indoors").tap()
        pw.expect(page.locator("#pin-detail")).to_contain_text("000133B1")
        pw.expect(page.get_by_role("button", name="Show entrance")).to_be_visible()
        restored = view(*stash)
        for before, after in [(indoor, expanded), (outside, contracted), (indoor, restored)]:
            assert before[0] == after[0]
            assert before[1:] == pytest.approx(after[1:], abs=2)
    finally:
        page.close()


def test_phone_final_words_outside_artwork_and_back(chrome, installed):
    url, install = installed

    def brown_house(db):
        db.execute("""INSERT INTO Space VALUES (7202047, 'StormBrownHouse', 'The Brown House', 0, 1,
            2207.4825309515, -741.4785055518125, 2541.034938097, 0, 0)""")
        db.execute("""INSERT INTO Entity (entityFormID,displayName,editorID,signature)
            VALUES (9621980,'Final Words','RTSV_Note_IggyFinalWords','NOTE')""")
        db.execute("""INSERT INTO Position (spaceFormID,referenceFormID,instanceFormID,x,y,z,label,
            initiallyDisabled,rotX,rotY,rotZ) VALUES (7202047,9621980,0x0092D1E4,
            2720.13256835938,1749.58166503906,1696.70361328125,'',0,0,0,0)""")

    install(prepare=brown_house, members={"img/cell/StormBrownHouse.jpg": fixture_jpeg()})
    page = chrome.new_page(viewport={"width": 375, "height": 667}, has_touch=True, is_mobile=True)
    try:
        page.goto(url)
        page.get_by_role("searchbox").fill("Final Words")
        page.get_by_role("button", name=re.compile("Final Words.*The Brown House")).tap()
        pw.expect(page.locator("#pin-detail")).to_contain_text("0092D1E4")
        pw.expect(page.locator("#surface")).to_contain_text(re.compile("outside.*artwork", re.I))
        # The marker is still at the selected location, even though there is no tile behind it.
        box = page.locator("#map").bounding_box()
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        popup = page.locator(".leaflet-popup")
        pw.expect(popup).to_contain_text("0092D1E4")
        for value in ("2720.13", "1749.58", "1696.70"):
            pw.expect(popup).to_contain_text(value)
        page.get_by_role("button", name="Overview").tap()
        pw.expect(page.locator("#surface")).to_have_text("Interior map")
        pw.expect(page.locator('.leaflet-tile-loaded[src*="/tiles/7202047/"]').first).to_be_visible()
    finally:
        page.close()


def test_landmarks_align_with_xyz_tiles_and_indoor_pin_accepts_touch(chrome, installed):
    url, install = installed
    install(members={"img/cell/VTecAgCenter01.jpg": fixture_jpeg()})
    page = chrome.new_page(viewport={"width": 1280, "height": 800}, has_touch=True)
    try:
        page.goto(url)
        for name, u, v in [("Vault 76", 1322.56, 1388.68), ("Foundation", 2314.82, 2772.78)]:
            label = page.get_by_text(name, exact=True)
            label.wait_for()
            zoom = round(float(page.locator("#zoom-level").inner_text().split()[-1]))
            x, y = raster_pixel(page, WORLD, zoom, u, v)
            box = label.bounding_box()
            assert box["x"] + box["width"] / 2 == pytest.approx(x, abs=2)
            assert box["y"] + box["height"] / 2 == pytest.approx(y, abs=2)
        page.set_viewport_size({"width": 390, "height": 844})
        page.get_by_role("button", name="Caps stash", exact=True).tap()
        page.get_by_role("region", name="Search results").get_by_role("button").filter(has_text=CELL).first.tap()
        pw.expect(page.locator("#surface")).to_have_text("Interior map")
        page.get_by_role("button", name="Hide panel").tap()
        x, y = raster_pixel(page, INTERIOR, 4, 1460.97, 404.16)
        page.touchscreen.tap(x, y)
        popup = page.locator(".leaflet-popup")
        pw.expect(popup).to_contain_text("000133B1")
        pw.expect(popup).to_contain_text("312.70")
    finally:
        page.close()


def test_tile_failure_uses_grid_and_failed_point_request_can_retry(chrome, installed):
    url, install = installed
    install()
    page = chrome.new_page()
    page.route(f"**/tiles/{WORLD}/**", lambda route: route.abort())
    page.route("**/points?*", lambda route: route.fulfill(status=503, json={"error": "Data unavailable"}), times=1)
    try:
        page.goto(url)
        pw.expect(page.locator("#map-kind")).to_contain_text("Map image could not load")
        pw.expect(page.locator(".grid-tile").first).to_contain_text("X ")
        page.get_by_role("searchbox").fill("caps stash")
        page.get_by_role("region", name="Search results").get_by_role("button").filter(has_text="Appalachia").click()
        pw.expect(page.locator("#pin-status")).to_contain_text("Pins could not load")
        page.get_by_role("button", name="Try again").click()
        pw.expect(page.get_by_role("region", name="Pin details")).to_contain_text("00007EC7")
    finally:
        page.close()


def test_all_spaces_starts_in_appalachia_even_with_space_zero(chrome, installed):
    url, install = installed
    install(prepare=lambda db: db.execute("INSERT INTO Space VALUES (0,'Other','Other cell',0,0,1,2,100,0,0)"))
    page = chrome.new_page()
    try:
        page.goto(url)
        pw.expect(page.get_by_role("searchbox")).to_be_enabled()
        pw.expect(page.locator("#map-title")).to_have_text("Appalachia")
        page.get_by_label("Search area").select_option("0")
        pw.expect(page.locator("#map-title")).to_have_text("Other cell")
    finally:
        page.close()


def test_missing_map_library_gives_retry(chrome, installed):
    url, install = installed
    install()
    page = chrome.new_page()
    page.route("**/vendor/leaflet/leaflet.js", lambda route: route.abort(), times=1)
    try:
        page.goto(url)
        pw.expect(page.get_by_role("alert")).to_contain_text("map library")
        page.get_by_role("button", name="Try again").click()
        pw.expect(page.get_by_role("searchbox")).to_be_enabled()
        pw.expect(page.locator("#surface")).to_have_text("Illustrated map")
    finally:
        page.close()


def safe_groups(db):
    db.execute("UPDATE Entity SET displayName='Safe', editorID='LootPriorityPrewar_Safe_Wall' WHERE entityFormID=?",
               (STASH,))
    db.executemany("""INSERT INTO Position
        (spaceFormID,referenceFormID,instanceFormID,lockLevel,label,x,y,z,rotX,rotY,rotZ,initiallyDisabled)
        VALUES (?,?,?,?,?,1,2,3,0,0,0,0)""",
        [(WORLD, STASH, 300 + i, f"Level{i}", "Office wall safe") for i in range(20)])


def test_safe_lock_and_label_are_readable_on_narrow_desktop(chrome, installed):
    url, install = installed
    install(prepare=safe_groups)
    page = chrome.new_page(viewport={"width": 1024, "height": 768})
    try:
        page.goto(url)
        page.get_by_role("searchbox").fill("safe")
        for level in ("Level1", "Level2"):
            row = page.locator(".result").filter(has_text=re.compile(rf"{level}\b"))
            row.scroll_into_view_if_needed()
            for token in (level, "Office wall safe"):
                # Text can exist in the DOM but be painted outside an ellipsis.
                visible = row.evaluate("""(row, text) => {
                    const nodes = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
                    while (nodes.nextNode()) {
                        const node = nodes.currentNode, index = node.data.indexOf(text);
                        if (index < 0) continue;
                        const range = document.createRange();
                        range.setStart(node, index); range.setEnd(node, index + text.length);
                        const box = row.getBoundingClientRect();
                        return [...range.getClientRects()].every(r =>
                            r.left >= box.left && r.right <= box.right && r.bottom <= box.bottom);
                    }
                    return false;
                }""", token)
                assert visible, f"{token} is clipped"
            assert row.inner_text().index(level) < row.inner_text().index("LootPriorityPrewar_Safe_Wall")
    finally:
        page.close()


def test_phone_ultra_long_lock_and_label_have_bounded_previews_and_full_details(chrome, installed):
    url, install = installed
    lock = "RequiresKey:" + "K" * 8000 + ":Blue"
    label = "Test locker:" + "L" * 8000 + ":North"
    install(prepare=lambda db: db.execute("UPDATE Position SET lockLevel=?, label=? WHERE instanceFormID=101",
                                           (lock, label)))
    page = chrome.new_page(viewport={"width": 375, "height": 667}, has_touch=True, is_mobile=True)
    try:
        page.goto(url)
        page.get_by_role("searchbox").fill("Test locker")
        row = page.get_by_role("button", name=re.compile("RequiresKey:.*Test locker:"))
        row.wait_for()
        assert row.bounding_box()["height"] < 200
        row.tap()
        details = page.get_by_role("region", name="Selected result")
        pw.expect(page.locator("#pin-detail")).to_contain_text("00000065")
        accessible = details.aria_snapshot()
        assert lock in accessible and label in accessible
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.close()


@pytest.mark.parametrize("width,height", [(375, 667), (667, 375)])
def test_short_phone_overview_with_panel_open_and_after_resize(chrome, installed, width, height):
    url, install = installed
    install(members={"img/cell/VTecAgCenter01.jpg": fixture_jpeg()})
    page = chrome.new_page(viewport={"width": width, "height": height}, has_touch=True, is_mobile=True)
    failed = []
    page.on("response", lambda r: failed.append(r.url) if "/tiles/" in r.url and r.status != 200 else None)
    try:
        page.goto(url)
        page.get_by_label("Search area").select_option(str(INTERIOR))
        pw.expect(page.get_by_role("button", name="Show entrance")).to_be_visible()
        page.get_by_role("button", name="Overview").tap()
        tile = page.locator(f'.leaflet-tile-loaded[src$="/tiles/{INTERIOR}/0/0/0.jpg"]')
        pw.expect(tile).to_be_visible()

        def check_overview():
            box, art = page.locator("#map").bounding_box(), tile.bounding_box()
            assert art["width"] > 0
            assert art["x"] >= box["x"] - 1 and art["y"] >= box["y"] - 1
            assert art["x"] + art["width"] <= box["x"] + box["width"] + 1
            assert art["y"] + art["height"] <= box["y"] + box["height"] + 1

        check_overview()
        expanded = page.locator("#map").bounding_box()
        page.get_by_role("button", name="Hide panel").tap()
        pw.expect(page.get_by_label("Search area")).to_be_hidden()
        collapsed = page.locator("#map").bounding_box()
        assert collapsed["width"] >= expanded["width"] and collapsed["height"] >= expanded["height"]
        page.get_by_role("button", name="Overview").tap()
        page.get_by_role("button", name="Show panel").tap()
        page.wait_for_load_state("networkidle")
        check_overview()
        assert not failed
    finally:
        page.close()


def test_outdoor_context_retry_survives_group_selection(chrome, installed):
    url, install = installed
    install()
    page = chrome.new_page()
    page.route(f"**/context/{WORLD}", lambda route: route.abort(), times=1)
    try:
        page.goto(url)
        retry = page.get_by_role("button", name="Try again")
        pw.expect(retry).to_be_visible()
        page.get_by_role("searchbox").fill("caps stash")
        page.locator(".result").filter(has_text="Appalachia").click()
        pw.expect(page.get_by_role("region", name="Pin details")).to_contain_text("00007EC7")
        pw.expect(retry).to_be_visible()
        retry.click()
        pw.expect(retry).to_be_hidden()
        page.get_by_role("button", name="Overview").click()
        pw.expect(page.get_by_text("Vault 76", exact=True)).to_be_visible()
    finally:
        page.close()


def test_return_to_fifteenth_result_restores_focus_and_scroll(chrome, installed):
    url, install = installed
    install(prepare=safe_groups)
    page = chrome.new_page(viewport={"width": 375, "height": 667}, has_touch=True, is_mobile=True)
    try:
        page.goto(url)
        page.get_by_role("searchbox").fill("safe")
        result = page.locator(".result").nth(14)
        result.scroll_into_view_if_needed()
        old_y = result.bounding_box()["y"]
        result.tap()
        page.get_by_role("button", name="Back to results").tap()
        pw.expect(result).to_be_focused()
        pw.expect(result).to_be_in_viewport(ratio=1)
        assert result.bounding_box()["y"] == pytest.approx(old_y, abs=2)
    finally:
        page.close()
