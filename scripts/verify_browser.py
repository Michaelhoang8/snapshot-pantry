"""Hosted-only real UI, native artifact downloads and video; no mocked responses."""

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

if os.environ.get("CI", "").lower() != "true":
    raise SystemExit(
        "Hosted CI only. Local browser QA belongs to the root CUA session."
    )

from playwright.sync_api import expect, sync_playwright  # noqa: E402
from verify_recovery import verify  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / ".runtime/browser-evidence"


def main():
    OUTPUT.mkdir(parents=True, exist_ok=False)
    events, errors = [], []
    result = {
        "passed": False,
        "scope": "Actual hosted Chromium UI with real native PostgreSQL jobs and downloads; no mocked responses.",
    }
    log = (OUTPUT / "server.log").open("wb")
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "pantry.server",
            "--workspace",
            str(ROOT / ".runtime/browser-workspace"),
            "--port",
            "0",
        ],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    playwright = browser = context = page = None
    try:
        deadline, url = time.monotonic() + 15, None
        while time.monotonic() < deadline:
            lines = (OUTPUT / "server.log").read_text(errors="replace").splitlines()
            if lines:
                ready = json.loads(lines[0])
                assert ready["pid"] == process.pid
                url = ready["url"]
                break
            if process.poll() is not None:
                raise RuntimeError("Owned browser service exited before readiness")
            time.sleep(0.05)
        if not url:
            raise TimeoutError("Browser service readiness deadline")
        playwright = sync_playwright().start()
        browser = playwright.chromium.launch()
        context = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            reduced_motion="reduce",
            record_video_dir=str(OUTPUT / "video"),
            record_video_size={"width": 1440, "height": 1000},
            accept_downloads=True,
        )
        context.tracing.start(screenshots=True, snapshots=True, sources=True)
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.on(
            "response",
            lambda response: events.append(
                {
                    "url": response.url,
                    "status": response.status,
                    "method": response.request.method,
                }
            ),
        )
        page.goto(url, wait_until="networkidle")
        page.get_by_role("button", name="New capture", exact=True).click()
        dialog = page.get_by_role(
            "dialog", name="Capture a recovery history", exact=True
        )
        dialog.get_by_role("textbox", name="Study title", exact=True).fill(
            "Hosted capture / 20 authored deletions"
        )
        dialog.get_by_role(
            "combobox", name="Authored bulk deletion", exact=True
        ).select_option("20")
        page.screenshot(path=str(OUTPUT / "new-capture.png"))
        dialog.get_by_role("button", name="Start native capture", exact=True).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(
            "Hosted capture / 20 authored deletions"
        )
        expect(page.locator(".study-status .status")).to_have_text(
            "Verified", timeout=150000
        )
        inspect = page.get_by_role("button", name=re.compile("^Inspect event ")).first
        expect(inspect).to_be_visible()
        page.screenshot(path=str(OUTPUT / "captured-history.png"), full_page=True)
        with page.expect_download() as download:
            page.get_by_role("link", name="Evidence ZIP", exact=True).click()
        capture_zip = OUTPUT / "capture.zip"
        download.value.save_as(capture_zip)
        page.get_by_role("button", name="Test restore", exact=True).click()
        dialog = page.get_by_role(
            "dialog", name="Test a named restore point", exact=True
        )
        dialog.get_by_role("textbox", name="Study title", exact=True).fill(
            "Hosted restore / before deletion"
        )
        dialog.get_by_role(
            "combobox", name="Named restore point", exact=True
        ).select_option("before_bulk_delete")
        dialog.get_by_role("combobox", name="Isolated fault", exact=True).select_option(
            "none"
        )
        dialog.get_by_role("button", name="Start native restore", exact=True).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(
            "Hosted restore / before deletion"
        )
        expect(page.locator(".study-status .status")).to_have_text(
            "Verified", timeout=150000
        )
        expect(page.locator(".restore-proof")).to_contain_text("20 rows recovered")
        page.screenshot(path=str(OUTPUT / "restored-records.png"), full_page=True)
        inspect.click()
        expect(
            page.get_by_role("dialog", name=re.compile("^Record comparison"))
        ).to_be_visible()
        page.screenshot(path=str(OUTPUT / "record-comparison.png"))
        page.keyboard.press("Escape")
        expect(inspect).to_be_focused()
        for label, name in (
            ("Receipt JSON", "restore.json"),
            ("Evidence ZIP", "restore.zip"),
        ):
            with page.expect_download() as download:
                page.get_by_role("link", name=label, exact=True).click()
            download.value.save_as(OUTPUT / name)
        result["independent_download_verification"] = verify(
            OUTPUT / "restore.zip", capture_zip, receipt=OUTPUT / "restore.json"
        )
        page.get_by_role("button", name="Source & scope", exact=True).click()
        expect(
            page.get_by_role("dialog", name="Source & interpretation", exact=True)
        ).to_contain_text("11,212")
        page.screenshot(path=str(OUTPUT / "source.png"))
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 390, "height": 844})
        page.evaluate("window.scrollTo(0,0)")
        page.evaluate("document.fonts.ready")
        assert page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        ), "Mobile page overflows"
        page.screenshot(path=str(OUTPUT / "mobile.png"), full_page=True)
        inspect.click()
        comparison = page.get_by_role("dialog", name=re.compile("^Record comparison"))
        expect(comparison).to_be_visible()
        assert comparison.evaluate(
            "element => element.scrollWidth <= element.clientWidth"
        ), "Mobile dialog overflows"
        page.screenshot(path=str(OUTPUT / "mobile-comparison.png"))
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 1440, "height": 1000})
        page.goto(url + "/legacy/", wait_until="networkidle")
        expect(page.locator(".legacy-notice")).to_contain_text(
            "Preserved local file-snapshot exercise"
        )
        assert page.locator("main").evaluate(
            "element => element.getBoundingClientRect().width > 700"
        ), "Legacy main is displaced into the narrow grid column"
        page.screenshot(path=str(OUTPUT / "legacy.png"))
        assert not errors, errors
        result.update(
            {
                "passed": True,
                "console_errors": errors,
                "network_records": len(events),
                "owned_server_pid": process.pid,
            }
        )
    except BaseException as error:
        result["error"] = f"{type(error).__name__}: {error}"
        if page:
            try:
                page.screenshot(
                    path=str(OUTPUT / "failure.png"), full_page=True, timeout=5000
                )
            except Exception as capture_error:
                result["failure_capture_error"] = str(capture_error)
        raise
    finally:
        for label, action in (
            (
                "trace",
                lambda: context.tracing.stop(path=str(OUTPUT / "trace.zip"))
                if context
                else None,
            ),
            ("context", lambda: context.close() if context else None),
            ("browser", lambda: browser.close() if browser else None),
            ("playwright", lambda: playwright.stop() if playwright else None),
        ):
            try:
                action()
            except Exception as cleanup_error:
                result[label + "_cleanup_error"] = str(cleanup_error)
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:
                process.wait(timeout=40)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        log.close()
        (OUTPUT / "result.json").write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        (OUTPUT / "network.json").write_text(
            json.dumps(events, indent=2) + "\n", encoding="utf-8", newline="\n"
        )


if __name__ == "__main__":
    main()
