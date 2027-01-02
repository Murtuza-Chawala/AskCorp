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


def capture_guide(page, name, height, notes):
    """Add numbered markers in the capture browser only. Leave application assets untouched."""
    page.evaluate(
        """({notes, height}) => {
          window.scrollTo(0, 0);
          const guide = document.createElement('aside');
          guide.id = 'capture-overlay';
          guide.style.cssText = 'position:absolute;inset:0;pointer-events:none;z-index:10';
          const key = document.createElement('div');
          key.style.cssText = 'position:absolute;left:0;right:0;display:grid;grid-template-columns:repeat(3,1fr);height:118px;padding:0 50px;background:#0c3439;color:white;align-items:center';
          key.style.top = height + 'px';
          guide.append(key);
          notes.forEach(([selector, title, label], i) => {
            const rect = document.querySelector(selector).getBoundingClientRect();
            const marker = document.createElement('span');
            const color = ['#85f0d1', '#ffb47f', '#d4c5ff'][i];
            marker.style.cssText = 'display:grid;place-items:center;flex:none;width:38px;height:38px;border-radius:50%;font-weight:750;font-size:21px;color:#092b31;background:'+color;
            marker.textContent = i+1;
            const line = document.createElement('div');
            line.style.cssText = 'display:flex;gap:16px;align-items:center';
            const copy = document.createElement('div');
            copy.style.cssText = 'font-size:18px;color:#e1efee';
            const heading = document.createElement('strong');
            heading.style.cssText = 'display:block;font-size:22px;color:white';
            heading.textContent = title;
            copy.append(heading, label);
            line.append(marker.cloneNode(true), copy);
            key.append(line);
            const left = rect.left - 52;
            const top = rect.top + Math.min(40,rect.height/2) - 19;
            if(left < 0 || top < 0 || top+38 > height) throw Error(selector);
            Object.assign(marker.style, {position:'absolute', left:left+'px', top:top+'px', boxShadow:'0 0 0 2px #0c3439,0 0 0 6px white'});
            guide.append(marker);
          });
          document.body.append(guide);
        }""",
        {"notes": notes, "height": height},
    )
    try:
        page.screenshot(
            path=f"docs/screenshots/{name}.jpg",
            clip={"x": 0, "y": 0, "width": 1440, "height": height + 118},
            quality=93,
            full_page=True,
            animations="disabled",
        )
    finally:
        page.locator("#capture-overlay").evaluate("(el) => el.remove()")


def check(browser, url, width, height):
    page = browser.new_page(viewport={"width": width, "height": height})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url)
    page.locator(".persona-card").filter(has_text="Murtuza").click()
    expect(page.locator("#recent .record").first).to_be_visible()
    expect(page.locator("#balance")).to_contain_text("14")
    page.evaluate("document.fonts.ready")
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    desktop_capture = width == 1440 and os.getenv("CAPTURE")
    if desktop_capture:
        capture_guide(
            page,
            "local-workspace",
            994,
            [
                ("#chat-form", "Ask a question", "Choose local search or a model."),
                (".shortcuts", "Start a task", "Check a claim, leave or VPN status."),
                (".overview .between", "Follow up", "Revisit tickets and requests."),
            ],
        )
    elif os.getenv("CAPTURE"):
        page.screenshot(path="docs/screenshots/mobile.jpg", quality=91)
    page.get_by_text("Service status", exact=True).click()
    expect(page.locator("#record-list article").first).to_contain_text("Degraded")
    page.keyboard.press("Escape")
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
    expect(page.locator(".workflow .hitl_approval")).to_contain_text("Pending")
    page.locator(".hitl-card button").click()
    expect(page.locator(".review-path")).to_contain_text("On hold")
    page.locator("#quick-persona-select").select_option("priya.deshmukh@askcorp.io")
    note = "Client meeting confirmed. Receipt checked."
    expect(page.locator(".review-note")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    page.locator(".review-note").fill(note)
    if desktop_capture:
        page.locator(".review-note").blur()
        capture_guide(
            page,
            "approval",
            590,
            [
                (".panel-card > p", "Check the claim", "Compare the amount with the limit."),
                (".review-path", "Verify the hold", "The expense is still pending."),
                (".review-note", "Decide", "Add a note, then approve or reject."),
            ],
        )
    page.locator(".btn-approve").click()
    expect(page.locator("#approvals-list")).to_contain_text(note)
    expect(page.locator(".review-path")).to_contain_text("Expense recorded")
    page.locator('[data-tab="admin"]').click()
    page.locator(".trace summary").first.click()
    expect(page.locator(".trace[open] .workflow .finance_agent")).to_be_visible()
    page.locator("#run-evals-btn").click()
    expect(page.locator("#eval-summary-box")).to_contain_text("15/15 cases")
    page.locator('[data-tab="chat"]').click()
    page.locator("#quick-persona-select").select_option("murtuza.chawala@askcorp.io")
    expect(page.locator("#user-pill")).to_contain_text("Murtuza")
    page.get_by_text("More", exact=True).click()
    page.get_by_text("Check leave and VPN together", exact=True).click()
    expect(page.locator(".msg-body")).to_contain_text("DEGRADED")
    expect(page.locator("#chat-feed .workflow strong").first).to_have_text("Workflow")
    expect(page.locator("#chat-feed .workflow li strong")).to_have_text(
        ["Privacy", "Routing", "HR", "IT support", "Answer"]
    )
    page.locator("#chat-feed .supervisor button").click()
    expect(page.locator("#chat-feed .step-note")).to_contain_text("HR and IT support")
    page.locator("#chat-feed .it_agent button").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#chat-feed .step-note")).to_contain_text("Services checked")
    page.keyboard.press("Enter")
    expect(page.locator("#chat-feed .step-note")).to_be_hidden()
    page.locator(".sources summary").click()
    expect(page.locator(".sources article").first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    page.locator(".sources summary").click()
    if desktop_capture:
        expect(page.locator("#toast")).to_be_hidden()
        page.locator("#chat-feed .supervisor button").click()
        capture_guide(
            page,
            "answer",
            856,
            [
                ("#chat-feed .workflow ol", "Select a step", "Inspect the route and timings."),
                (".msg-body", "Read the answer", "HR and IT share one response."),
                (".sources", "Check the evidence", "Expand the policy sections."),
            ],
        )
    page.locator("#new-thread-btn").click()
    page.locator("[data-tab='kb']").click()
    page.locator("#kb-query").fill("paternity")
    page.locator("#kb-query").press("Enter")
    expect(page.locator("#kb-results")).to_contain_text("Paternity")
    page.locator("[data-tab='chat']").click()
    page.get_by_role("button", name="Request leave", exact=True).click()
    page.locator("#leave-date").fill("2099-01-15")
    page.locator("#leave-form button").click()
    expect(page.locator(".hitl-card")).to_contain_text("2099-01-15")
    page.locator("#new-thread-btn").click()
    page.get_by_text("More", exact=True).click()
    page.get_by_text("Test a blocked request", exact=True).click()
    expect(page.locator("#chat-feed .workflow li")).to_have_count(1)
    expect(page.locator("#chat-feed .workflow .blocked")).to_contain_text("Blocked")
    page.locator('[data-tab="approvals"]').click()
    page.locator("#quick-persona-select").select_option("priya.deshmukh@askcorp.io")
    page.locator(".btn-reject").click()
    expect(page.locator(".review-path .declined")).to_have_text("Rejected")
    expect(page.locator(".review-path .held")).to_have_text("No changes")
    assert not errors, errors
    page.close()
    print(f"Passed at {width} × {height}")


def run_viewport(width, height):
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
            LLM_MODEL="",
            LLM_BASE_URL="",
            LLM_FACTORY="",
            LLM_API_KEY="",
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
                check(browser, url, width, height)
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    for size in ((1440, 1010), (390, 844)):
        run_viewport(*size)
