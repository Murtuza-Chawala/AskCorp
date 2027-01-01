"""Optional browser regression check. Runs the real app with disposable databases."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check(browser, url, width, height):
    page = browser.new_page(viewport={"width": width, "height": height})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url)
    page.locator(".persona-card").filter(has_text="Murtuza").click()
    page.get_by_text("Preview expense", exact=True).click()
    page.locator("#expense-amount").fill("12500")
    expect(page.locator("#expense-preview")).to_contain_text("Admin review required")
    expect(page.locator("#expense-send")).to_be_enabled()
    if width == 390 and os.environ.get("CAPTURE"):
        page.screenshot(path="docs/screenshots/expense-preview.jpg", quality=90)
    page.locator("#expense-amount").fill("4560.25")
    expect(page.locator("#expense-preview")).to_contain_text("Manager approval required")
    page.locator("#expense-send").click()
    expect(page.locator(".hitl-card")).to_contain_text("4,560.25")
    page.locator(".hitl-card button").click()
    page.locator("#quick-persona-select").select_option("priya.deshmukh@askcorp.io")
    note = f"Approved on {width}px screen"
    page.locator(".review-note").first.fill(note)
    page.locator(".btn-approve").first.click()
    expect(page.locator("#approvals-list")).to_contain_text(note)
    page.locator('[data-tab="admin"]').click()
    page.locator("#run-evals-btn").click()
    expect(page.locator("#eval-summary-box")).to_contain_text("15/15 cases")
    page.locator('[data-tab="chat"]').click()
    page.locator("#quick-persona-select").select_option("murtuza.chawala@askcorp.io")
    expect(page.locator("#user-pill")).to_contain_text("Murtuza")
    page.get_by_text("Multi-agent", exact=True).click()
    expect(page.locator(".msg-body")).to_contain_text("DEGRADED")
    page.locator(".sources summary").click()
    expect(page.locator(".sources article").first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    page.locator(".sources summary").click()
    if width == 1440 and os.environ.get("CAPTURE"):
        expect(page.locator("#toast")).to_be_hidden()
        page.locator(".chat-feed").evaluate("(el) => el.scrollTop=0")
        page.screenshot(path="docs/screenshots/local-workspace.jpg", quality=85)
    assert not errors, errors
    page.close()
    print(f"Passed at {width} × {height}")


def main():
    with TemporaryDirectory() as folder, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        url = f"http://127.0.0.1:{port}"
        env = dict(
            os.environ,
            APP_DB_PATH=f"{folder}/demo.db",
            CHECKPOINT_DB_PATH=f"{folder}/cp.db",
            DEFAULT_LLM_PROVIDER="local",
            GROK_ENABLED="false",
            GEMINI_API_KEY="",
            OPENROUTER_API_KEY="",
            LANGFUSE_PUBLIC_KEY="",
            LANGFUSE_SECRET_KEY="",
            GOOGLE_CLIENT_ID="",
            GOOGLE_CLIENT_SECRET="",
        )
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
            env=env,
            cwd=ROOT,
        )
        try:
            for _ in range(200):
                if server.poll() is not None:
                    raise RuntimeError("Server stopped during startup")
                try:
                    with urlopen(url + "/api/health", timeout=1):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise TimeoutError("Server not ready")
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
                for size in ((1440, 940), (390, 844)):
                    check(browser, url, *size)
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
