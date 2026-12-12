"""Check the public export with a file server that cannot run the Python API."""

from urllib.parse import urlsplit

import pytest

from conftest import INTERIOR, WORLD, fixture_jpeg, static_server
from map76.export import build
from map76.snapshots import data_root

pw = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def site(tmp_path, install_snapshot):
    output = tmp_path / "dist"

    def publish(**options):
        digest = install_snapshot(**options)
        build(data_root(), output)
        return digest

    with static_server(output) as url:
        yield url, publish


@pytest.mark.parametrize("width", [375, 1280])
def test_static_lookup(chrome, site, width):
    url, publish = site
    digest = publish(members={"img/cell/VTecAgCenter01.jpg": fixture_jpeg()})
    page = chrome.new_page(viewport={"width": width, "height": 720}, has_touch=True)
    page.set_default_timeout(5000)
    requests = []
    page.on("request", lambda r: requests.append(urlsplit(r.url).path))
    try:
        page.goto(url)
        assert "/api/status" not in requests
        page.get_by_role("searchbox").fill("caps stash")
        rows = page.locator(".result")
        pw.expect(rows).to_have_count(3)
        assert not any("/pins/" in p or p.endswith(".db") for p in requests)
        rows.filter(has_text="Vault-Tec").filter(has_not_text="Test locker").tap()
        pw.expect(page.locator("#pin-detail")).to_contain_text("000133B1")
        pw.expect(page.locator("#surface")).to_have_text("Interior map")
        tile = page.locator(f'img[src$="/tiles/{INTERIOR}/4/1/0.jpg"]')
        box = tile.bounding_box()
        page.touchscreen.tap(box["x"] + box["width"] * (1460.97 / 1024 - 1),
                             box["y"] + box["height"] * 404.16 / 1024)
        pw.expect(page.locator(".leaflet-popup")).to_contain_text("312.70")
        page.locator("#door-action").click()
        pw.expect(page.locator("#pin-detail")).to_contain_text("00012E11")
        page.locator("#door-action").click()
        pw.expect(page.locator("#pin-detail")).to_contain_text("000133B1")
        page.locator("#overview").click()
        pw.expect(page.locator(".leaflet-popup")).to_have_count(0)
        preview = page.locator(f'img[src$="/tiles/{INTERIOR}/2/0/0.jpg"]')
        pw.expect(preview).to_be_visible()
        panel = page.locator("#map").bounding_box()
        assert preview.bounding_box()["width"] <= min(panel["width"], panel["height"]) + 1
        box = preview.bounding_box()
        page.touchscreen.tap(box["x"] + box["width"] * 1460.97 / 4096,
                             box["y"] + box["height"] * 404.16 / 4096)
        pw.expect(page.locator(".leaflet-popup")).to_contain_text("000133B1")
        page.locator(".leaflet-popup-close-button").click()
        zoom = page.locator("#zoom-level").inner_text()
        page.context.new_cdp_session(page).send("Input.synthesizePinchGesture", {
            "x": round(panel["x"] + panel["width"] / 2), "y": round(panel["y"] + panel["height"] / 2),
            "scaleFactor": 2, "gestureSourceType": "touch", "relativeSpeed": 800
        })
        pw.expect(page.locator("#zoom-level")).not_to_have_text(zoom)
        assert not any("/api/" in p for p in requests)
        assert all(digest in p for p in requests if p.startswith("/maps/"))
    finally:
        page.close()


def test_map_both_firecracker_variants_on_phone(chrome, site):
    url, publish = site

    def firecrackers(db):
        for base, name, size, x in [(201, "LPI_FloraFirecracker01", 943, -50000),
                                    (202, "LPI_FloraFirecracker02", 935, 50000)]:
            db.execute("INSERT INTO Entity (entityFormID,editorID,signature) VALUES (?,?,'LVLI')", (base, name))
            db.executemany("""
                INSERT INTO Position (instanceFormID,spaceFormID,referenceFormID,x,y,z,lockLevel,label,
                                      initiallyDisabled,rotX,rotY,rotZ)
                VALUES (?,?,?,?,0,?,'','',0,0,0,0)
            """, ((base * 1000 + i, WORLD, base, x, i) for i in range(size)))

    publish(prepare=firecrackers)
    page = chrome.new_page(viewport={"width": 375, "height": 667}, has_touch=True, is_mobile=True)
    page.set_default_timeout(5000)
    requests = []
    page.on("request", lambda r: requests.append(r.url) if "/pins/" in r.url else None)
    try:
        page.goto(url)
        page.get_by_role("searchbox").fill("firecracker")
        pw.expect(page.locator(".result")).to_have_count(2)
        page.get_by_role("button", name="Select multiple").tap()
        rows = page.get_by_role("checkbox")
        pw.expect(rows.first).to_be_in_viewport(ratio=1)
        pw.expect(rows.last).to_be_in_viewport(ratio=1)
        rows.first.tap()
        page.get_by_text("LPI_FloraFirecracker02", exact=True).tap()
        pw.expect(rows.first).to_be_checked()
        pw.expect(rows.last).to_be_checked()
        assert not requests
        page.get_by_role("button", name="Show 2 on map").tap()
        pins = page.get_by_label("Select a pin")
        pw.expect(pins.locator("option")).to_have_count(1879)
        pw.expect(page.locator("#pin-total")).to_contain_text("1,878")
        pw.expect(page.locator("#pin-total")).to_be_in_viewport(ratio=1)
        pw.expect(page.locator("#pin-pager")).to_be_hidden()
        assert len(requests) == 1  # Both groups and all four batches are in one binary block.
        for pin, name in [("201942", "LPI_FloraFirecracker01"), ("202934", "LPI_FloraFirecracker02")]:
            pins.select_option(pin)
            # Leaflet keeps the previous popup in the DOM while it fades out.
            pw.expect(page.locator(".leaflet-popup")).to_have_count(1)
            pw.expect(page.locator(".leaflet-popup")).to_contain_text(name)
            pw.expect(page.locator(".leaflet-popup-close-button")).to_be_in_viewport(ratio=1)
            pw.expect(page.locator("#pin-detail")).to_contain_text(name)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.get_by_role("button", name="Back to results").tap()
        pw.expect(rows.first).to_be_checked()
        rows.first.uncheck()
        pw.expect(rows.last).to_be_checked()
        page.get_by_role("button", name="Cancel").tap()
        pw.expect(rows).to_have_count(0)
        page.get_by_role("button", name="Select multiple").tap()
        pw.expect(page.get_by_role("button", name="Show on map")).to_be_disabled()
    finally:
        page.close()


def test_stalled_search_can_retry(chrome, site):
    url, publish = site
    publish()
    page = chrome.new_page()
    held = []
    page.clock.install()
    page.route("**/search.bin", lambda route: held.append(route), times=1)
    try:
        with page.expect_request("**/search.bin"):
            page.goto(url)
        page.locator("#query").fill("caps stash")
        page.clock.run_for(300)  # Start the debounced second search before the deadline expires.
        page.clock.fast_forward(61000)
        pw.expect(page.locator("#result-status")).to_contain_text("Try again")
        page.locator("#result-status button").click()
        pw.expect(page.locator(".result")).to_have_count(3)
    finally:
        page.close()


def test_search_retry_and_order(chrome, site):
    url, publish = site
    publish(prepare=lambda db: db.execute("UPDATE Position SET label='50%_safe' WHERE instanceFormID=101"))
    page = chrome.new_page()
    page.set_default_timeout(5000)
    held = []
    page.route("**/search.bin", lambda route: route.abort(), times=1)
    try:
        page.goto(url)
        pw.expect(page.locator("#result-status")).to_contain_text("Try again")
        page.route("**/search.bin", lambda route: held.append(route), times=1)
        with page.expect_request("**/search.bin"):
            page.locator("#result-status button").click()
        page.locator("#query").fill("door")
        page.locator("#search-form").evaluate("form => form.requestSubmit()")
        assert held
        held.pop().continue_()
        rows = page.locator(".result")
        pw.expect(rows).to_have_count(1)
        pw.expect(rows).to_contain_text("TestDoor")
        page.locator("#query").fill("%_")
        pw.expect(rows).to_contain_text("50%_safe")
        page.locator("#area").select_option(str(WORLD))
        pw.expect(rows).to_have_count(0)
        page.locator("#query").fill("CAPS stash")
        pw.expect(rows).to_have_count(1)
        page.locator("#area").select_option(str(INTERIOR))
        pw.expect(page.locator("#surface")).to_have_text("Coordinate grid")
        pw.expect(rows).to_have_count(2)
        assert rows.nth(1).inner_text().endswith("50%_safe")
    finally:
        page.close()


def test_split_page_and_retired_version(chrome, site):
    url, publish = site

    def prepare(db):
        db.executemany("""
            INSERT INTO Position (instanceFormID,spaceFormID,referenceFormID,x,y,z,lockLevel,label,
                                  initiallyDisabled,rotX,rotY,rotZ)
            VALUES (?,?,100,0,0,0,NULL,?,0,0,0,0)
        """, ((i, INTERIOR, "A" if i < 108000 else "B") for i in range(100000, 108500)))

    publish(prepare=prepare)
    page = chrome.new_page()
    page.set_default_timeout(5000)
    try:
        page.goto(url)
        row = page.locator(".result").filter(has_text="Label: B")
        row.wait_for()
        publish()
        row.click()
        choices = page.locator("#pin-select option")
        pw.expect(choices).to_have_count(501)
        assert choices.nth(1).get_attribute("value") == "108000"
        assert choices.last.get_attribute("value") == "108499"
        page.locator("#back-results").click()
        publish(prepare=lambda db: db.execute("UPDATE Entity SET displayName='New door' WHERE entityFormID=100"))
        page.route("**/pins/*.bin", lambda route: route.continue_())
        row.click()
        pw.expect(page.get_by_role("button", name="Reload map")).to_be_visible()
    finally:
        page.close()
