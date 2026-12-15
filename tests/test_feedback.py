"""Browser checks for the Map76 board, independent of a running feedback service."""

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import static_server
from map76.app import create_app
from map76.export import write_site


PROJECT = Path(__file__).resolve().parents[1] / "feedback"
LOCAL = "http://127.0.0.1:8787"


@pytest.fixture(scope="module")
def map_site(tmp_path_factory):
    directory = tmp_path_factory.mktemp("site")
    write_site(directory)
    return directory


@pytest.fixture(scope="module")
def local_site(map_site):
    subprocess.run(["npm", "run", "build:local", "--", "--outDir", str(map_site / "feedback")],
                   cwd=PROJECT, check=True)
    return map_site


@pytest.mark.parametrize("width", [320, 375])
def test_header_link(chrome, map_site, width):
    with static_server(map_site) as url:
        page = chrome.new_page(viewport={"width": width, "height": 640})
        try:
            page.goto(url)
            page.get_by_role("button", name="Field guide").click()
            page.get_by_role("button", name="Close guide").click()
            link = page.get_by_role("link", name="Feedback")
            assert link.is_visible()
            assert link.get_attribute("href") == "/feedback/"
            toggle = page.get_by_role("switch", name="Dark mode")
            assert toggle.is_visible()
            assert page.locator(".masthead").evaluate("""header => {
                const centers = [...header.querySelectorAll('.brand, .header-actions > *')].map(el => {
                    const r = el.getBoundingClientRect();
                    return r.top + r.height / 2;
                });
                return Math.max(...centers) - Math.min(...centers) <= 1;
            }""")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        finally:
            page.close()


def test_theme_shared_by_map_board_and_privacy(chrome, local_site):
    with static_server(local_site) as url:
        page = chrome.new_page(color_scheme="light")
        try:
            page.route(LOCAL + "/**", lambda route: route.abort())
            page.route(LOCAL + "/v1/sites/map76/feedback?*", lambda route: route.fulfill(json={"feedback": []}))
            page.goto(url)
            toggle = page.get_by_role("switch", name="Dark mode")
            assert toggle.is_visible()
            toggle.click()
            page.get_by_role("link", name="Feedback").click()
            page.wait_for_url(url + "/feedback/")
            assert toggle.is_checked()
            board = page.locator("feedback-view")
            assert board.evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(19, 23, 26)"
            page.locator(".afb-board-new summary").click()
            editor = page.locator("textarea:visible")
            editor.fill("Keep this draft")
            toggle.press("Enter")
            assert board.evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(253, 246, 227)"
            assert editor.input_value() == "Keep this draft"
            page.locator(".afb-privacy-link:visible").click()
            page.wait_for_url(url + "/feedback/privacy/")
            assert not toggle.is_checked()
            toggle.click()
            page.get_by_role("link", name="Back to map").click()
            page.wait_for_url(url + "/")
            assert toggle.is_checked()
        finally:
            page.close()


def test_privacy_follows_device_without_javascript(chrome, local_site):
    with static_server(local_site) as url:
        page = chrome.new_page(java_script_enabled=False, color_scheme="dark")
        try:
            page.goto(url + "/feedback/privacy/")
            assert not page.get_by_role("switch").is_visible()
            assert page.locator("body").evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(19, 23, 26)"
        finally:
            page.close()


@pytest.mark.parametrize("width, scheme", [(320, "light"), (1280, "dark")])
def test_feedback_navigation(chrome, local_site, width, scheme):
    with static_server(local_site) as url:
        page = chrome.new_page(viewport={"width": width, "height": 812}, color_scheme=scheme)
        try:
            page.route("https://**", lambda route: route.abort())
            board = LOCAL + "/v1/sites/map76/feedback*"
            page.route(board, lambda route: route.fulfill(json={"feedback": []}))
            page.route(board, lambda route: route.abort(), times=1)
            page.goto(url)
            page.get_by_role("link", name="Feedback").press("Enter")
            page.wait_for_url(url + "/feedback/")
            assert page.locator("[data-afb-board]").get_attribute("data-site") == "map76"
            page.get_by_role("button", name="Try again").press("Enter")
            page.get_by_text("No public posts yet", exact=False).filter(visible=True).first.wait_for()
            assert page.locator(".afb-board-new summary").evaluate("el => el === document.activeElement")
            page.keyboard.press("Enter")
            page.locator("textarea:visible").wait_for()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator(".afb-privacy-link:visible").click()
            page.wait_for_url(url + "/feedback/privacy/")
            assert "Cloudflare" in page.locator("main").inner_text()
            page.get_by_role("link", name="Back to map").click()
            page.wait_for_url(url + "/")
        finally:
            page.close()


def test_failed_receipt_keeps_draft(chrome, local_site):
    with static_server(local_site) as url:
        page = chrome.new_page()
        try:
            # Exercise the package's real form and solver without sending a real post.
            salt = "test?issued=1"
            challenge = {"algorithm": "SHA-256", "salt": salt, "signature": "test", "maxnumber": 1,
                         "challenge": hashlib.sha256((salt + "1").encode()).hexdigest()}
            endpoint = LOCAL + "/v1/sites/map76/feedback"
            page.route("https://**", lambda route: route.abort())
            page.route(LOCAL + "/v1/challenge", lambda route: route.fulfill(json=challenge))
            page.route(endpoint + "?*", lambda route: route.fulfill(json={"feedback": []}))
            page.route(endpoint, lambda route: route.fulfill(status=201, json={"status": "pending"}))
            page.goto(url + "/feedback/?search=private#coords")
            page.locator(".afb-board-new summary").click()
            editor = page.locator("textarea:visible")
            draft = "Please add a label for this location."
            editor.fill(draft)
            page.get_by_role("radio", name="Idea").check()
            page.get_by_label("Save draft in this tab").check()
            with page.expect_request(endpoint) as sent:
                page.get_by_role("button", name="Send").click()
            payload = sent.value.post_data_json
            assert payload["page_url"] == url + "/feedback/"
            assert "context" not in payload
            page.locator('[data-afb-status][data-kind="error"]').wait_for()
            assert editor.input_value() == draft
            page.reload()
            page.get_by_text("Resume draft").click()
            assert editor.input_value() == draft
            assert page.get_by_role("radio", name="Idea").is_checked()
        finally:
            page.close()


def test_flask_feedback_files(tmp_path, local_site):
    app = create_app(tmp_path / "private")
    client = app.test_client()
    app.config["FEEDBACK_DIR"] = tmp_path / "missing"
    assert client.get("/").status_code == 200
    assert client.get("/feedback/").status_code == 503
    directory = local_site / "feedback"
    app.config["FEEDBACK_DIR"] = directory
    assert client.get("/feedback").location.endswith("/feedback/")
    assert LOCAL.encode() in client.get("/feedback/").data
    assert b"Cloudflare" in client.get("/feedback/privacy/").data
    for asset in (directory / "_astro").iterdir():
        assert client.get("/feedback/_astro/" + asset.name).data == asset.read_bytes()
    for name in ["package.json", "src/board/theme.ts", "../data/active.json", "_astro/../index.html"]:
        assert client.get("/feedback/" + name).status_code == 404
    link = tmp_path / "linked"
    link.symlink_to(directory, target_is_directory=True)
    app.config["FEEDBACK_DIR"] = link
    assert client.get("/feedback/").status_code == 503


@pytest.mark.parametrize("damage", ["unused", "hardlink", "form", "board", "styles", "dependency"])
def test_incomplete_board_is_not_served(local_site, tmp_path, damage):
    directory = shutil.copytree(local_site / "feedback", tmp_path / "broken")
    assets = directory / "_astro"
    if damage == "unused":
        (assets / "unused.12345678.js").write_text('import "./unused.12345678.js";')
    elif damage == "hardlink":
        (tmp_path / "external").hardlink_to(next(assets.glob("*.js")))
    elif damage == "dependency":
        entry = next(assets.glob("FeedbackForm.*.js"))
        dependency = re.search(r'"\./([^"]+\.js)"', entry.read_text())[1]
        (assets / dependency).unlink()
    else:
        glob = {"form": "FeedbackForm.*.js", "board": "FeedbackBoard.*.js", "styles": "index.*.css"}[damage]
        bundle = next(assets.glob(glob))
        html = directory / "index.html"
        html.write_text(re.sub(r"<(?:link|script)[^>]*" + re.escape(bundle.name) + r"[^>]*>(?:</script>)?",
                               "", html.read_text()))
        bundle.unlink()
    app = create_app(tmp_path / "data")
    app.config["FEEDBACK_DIR"] = directory
    assert app.test_client().get("/feedback/").status_code == 503


def test_missing_form_script_blocks_native_submission(chrome, local_site):
    with static_server(local_site) as url:
        page = chrome.new_page()
        try:
            page.route("**/FeedbackForm.*.js", lambda route: route.abort())
            page.route("**/v1/**", lambda route: route.fulfill(json={"feedback": []}))
            page.goto(url + "/feedback/")
            form = page.locator(".afb-board-new form")
            form.evaluate("""el => {
                el.querySelector('textarea').value = 'A private draft';
                el.requestSubmit();
            }""")
            page.wait_for_load_state("networkidle")
            assert page.url == url + "/feedback/"
            assert not page.locator(".afb-board-new summary").is_visible()
            assert page.get_by_role("link", name="Back to map").is_visible()
        finally:
            page.close()


def test_reply_stays_with_its_thread(chrome, local_site):
    with static_server(local_site) as url:
        page = chrome.new_page(viewport={"width": 320, "height": 680})
        page.set_default_timeout(5000)
        try:
            posts = [{"id": key, "kind": "idea", "body": title, "created_at": 1,
                      "votes": 0, "replies": 0, "topic_status": "open"}
                     for key, title in [("one", "First suggestion"), ("two", "Second suggestion")]]
            page.route("**/v1/**", lambda route: route.abort())
            page.route("**/v1/sites/map76/feedback?*", lambda route: route.fulfill(json={"feedback": posts}))
            page.route("**/v1/feedback/one", lambda route: route.fulfill(json={"feedback": posts[0], "replies": []}))
            page.route("**/v1/feedback/two", lambda route: route.fulfill(json={"feedback": posts[1], "replies": []}))
            page.goto(url + "/feedback/")
            first = page.get_by_role("link", name="First suggestion")
            first.wait_for()
            controls = page.locator(".afb-toolbar button, .afb-toolbar select").all()
            assert len(controls) == 6
            for control in controls:
                assert control.is_visible()
                assert control.evaluate("""el => {
                    const rect = el.getBoundingClientRect();
                    return rect.left >= 0 && rect.right <= innerWidth && rect.height >= 44;
                }""")
            first.click()
            thread = page.locator("[data-afb-thread-post]")
            thread.get_by_text("First suggestion").wait_for()
            editor = page.locator("textarea:visible")
            editor.fill("This belongs to the first thread.")
            page.get_by_role("link", name="Back to board").click()
            page.get_by_role("link", name="Second suggestion").click()
            thread.get_by_text("Second suggestion").wait_for()
            assert editor.input_value() == ""
            page.evaluate("location.hash = 'afb-one'")
            thread.get_by_text("First suggestion").wait_for()
            assert editor.input_value() == "This belongs to the first thread."
        finally:
            page.close()


def test_late_thread_response_is_ignored(chrome, local_site):
    with static_server(local_site) as url:
        page = chrome.new_page()
        page.set_default_timeout(5000)
        waiting = []
        try:
            def respond(route, key):
                post = {"id": key, "body": "Thread " + key, "kind": "idea", "votes": 0,
                        "topic_status": "open", "created_at": 1}
                route.fulfill(json={"feedback": post, "replies": []})

            page.route("**/v1/**", lambda route: route.abort())
            page.route("**/v1/feedback/one", lambda route: waiting.append(route))
            page.route("**/v1/feedback/two", lambda route: respond(route, "two"))
            page.goto(url + "/feedback/#afb-one")
            page.wait_for_function("document.querySelector('[data-afb-reply]').dataset.parent === 'one'")
            page.evaluate("location.hash = 'afb-two'")
            thread = page.locator("[data-afb-thread-post]")
            thread.get_by_text("Thread two").wait_for()
            with page.expect_response(LOCAL + "/v1/feedback/one"):
                respond(waiting.pop(), "one")
            page.wait_for_load_state("networkidle")
            assert "Thread two" in thread.inner_text()
            assert page.locator("[data-afb-reply]").get_attribute("data-parent") == "two"
        finally:
            page.close()
