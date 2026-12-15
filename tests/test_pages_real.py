"""Optional end-to-end checks against an already exported, local Mappalachia release."""

import gzip
import json
import os
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from conftest import INTERIOR, WORLD, static_server
from map76 import queries
from map76.snapshots import active_snapshot_id, data_root, snapshot_dir


@pytest.mark.skipif(not os.environ.get("MAP76_TEST_SITE"), reason="Set MAP76_TEST_SITE to a local export.")
def test_exported_feedback(chrome):
    site = Path(os.environ["MAP76_TEST_SITE"]).resolve()
    endpoint = "https://feedback.withlinda.dev"
    with static_server(site) as url:
        page = chrome.new_page()
        page.set_default_timeout(5000)
        failed_assets, errors, requests = [], [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: failed_assets.append(r.url) if r.status >= 400 else None)

        def offline(route):
            request = route.request
            if request.url.startswith(url + "/"):
                return route.continue_()
            requests.append((request.method, request.url))
            if request.method == "GET" and request.url.startswith(endpoint + "/v1/sites/map76/feedback?"):
                return route.fulfill(json={"feedback": []})
            route.abort()

        page.route("**/*", offline)
        try:
            page.goto(url)
            link = page.get_by_role("link", name="Feedback")
            assert link.is_visible()
            assert not requests
            link.click()
            page.wait_for_url(url + "/feedback/")
            board = page.locator("[data-afb-board]")
            assert board.get_attribute("data-endpoint") == endpoint
            page.locator("feedback-view[data-empty]").wait_for()
            assert len(requests) == 1
            assert page.locator(".brand img").evaluate("image => image.naturalWidth > 0")
            assert page.locator("feedback-view").evaluate("el => getComputedStyle(el).display === 'block'")
            page.get_by_role("link", name="Feedback privacy").click()
            page.wait_for_url(url + "/feedback/privacy/")
            page.get_by_role("link", name="Back to map").click()
            page.wait_for_url(url + "/")
            assert not failed_assets and not errors
        finally:
            page.close()


@pytest.mark.skipif(not os.environ.get("MAP76_TEST_SITE"), reason="Set MAP76_TEST_SITE to a local export.")
def test_real_site_matches_snapshot(chrome):
    site = Path(os.environ["MAP76_TEST_SITE"]).resolve()
    assert (site / "status.json").is_file(), "Build the static map with python -m map76.export first."
    status = json.loads((site / "status.json").read_text())
    root = data_root().resolve()
    assert status["id"] == active_snapshot_id(root)
    version = site / "maps/v1" / status["id"]
    files = [p for p in site.rglob("*") if p.is_file()]
    assert len(files) <= 20000
    assert max(p.stat().st_size for p in files) <= 25 * 1024**2
    assert not any(p.suffix in {".db", ".zip", ".py"} for p in files)
    catalog = json.loads(gzip.decompress((version / "search.bin").read_bytes()))
    with closing(queries.connect(snapshot_dir(root, status["id"]) / "map.db")) as db:
        groups, pins = db.execute("""
            SELECT count(*), sum(count) FROM Position_PreGrouped WHERE initiallyDisabled=0
        """).fetchone()
        assert len(catalog["groups"]) == groups
        assert sum(row[4] for row in catalog["groups"]) == pins
        assert sum(p.stat().st_size for p in (version / "pins").glob("*.bin")) == pins * 28
        spaces = json.loads((version / "spaces.json").read_text())
        assert len(spaces) == db.execute("SELECT count(*) FROM Space").fetchone()[0]
        for space in spaces:
            if space["image"]:
                tiles = version / "tiles" / str(space["id"])
                assert len(list(tiles.rglob("*.jpg"))) == (341 if space["world"] else 21)
        samples = {q: queries.search(db, q, None, 0) for q in ("", "caps stash", "bobblehead", "power armor")}
    with static_server(site) as url:
        for width in (390, 1280):
            page = chrome.new_page(viewport={"width": width, "height": 844}, has_touch=width == 390)
            requests, errors = [], []
            page.on("request", lambda r: requests.append(urlsplit(r.url).path))
            page.on("pageerror", lambda e: errors.append(str(e)))
            try:
                page.goto(url)
                page.locator(".leaflet-tile-loaded").first.wait_for()
                for text, expected in samples.items():
                    page.locator("#query").fill(text)
                    page.locator("#submit").click()
                    page.locator(".result").first.wait_for()
                    assert page.locator(".result-title").all_text_contents() == [r["name"] for r in expected["items"]]
                    assert page.locator(".result-count").all_text_contents() == [
                        f'{r["count"]:,}' for r in expected["items"]]
                    assert page.locator("#results-next").is_enabled() == expected["more"]
                assert not any("/pins/" in p for p in requests)
                assert requests.count(f"/maps/v1/{status['id']}/search.bin") == 1
                if status["release"] == "2.1.1.0":
                    page.locator("#query").fill("caps stash")
                    for space, pin in ((WORLD, 0x7EC7), (INTERIOR, 0x133B1)):
                        page.locator("#area").select_option(str(space))
                        page.locator(".result").filter(has_text="LPI_Loot_CapsStash_Tin").first.click()
                        page.locator("#pin-select").select_option(str(pin))
                        assert f"{pin:08X}" in page.locator("#pin-detail").inner_text()
                        if space == INTERIOR:
                            page.locator("#door-action").click()
                            assert "00012E11" in page.locator("#pin-detail").inner_text()
                            page.locator("#door-action").click()
                            assert "000133B1" in page.locator("#pin-detail").inner_text()
                        page.locator("#back-results").click()
                assert not errors
                assert not any(p.startswith("/api/") for p in requests)
            finally:
                page.close()
