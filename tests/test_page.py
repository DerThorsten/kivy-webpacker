"""Load a page written by kivy-webpacker in headless chromium, click and type
into it, fail on errors. The browser console is printed.

    pixi run -e test test
    python tests/test_page.py site --screenshot screenshot.png
"""

import argparse
import functools
import http.server
import sys
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

READY = "kivy running:"  # main.js logs it when the app runs


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve(directory):
    handler = functools.partial(QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}/"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("page", type=Path, help="the page directory")
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--hello", action="store_true",
                        help="the page is examples/hello: check the input")
    args = parser.parse_args()

    problems, ready, lines = [], [], []

    def on_console(message):
        print(f"   [{message.type}] {message.text}")
        lines.append(message.text)
        # (kivy logs to stderr: console errors are only a problem when they
        # are kivy's errors, or not kivy's at all)
        if message.type == "error" and (
                "[INFO" not in message.text and "[WARNING" not in message.text
                and "[DEBUG" not in message.text):
            problems.append(f"console error: {message.text}")
        if message.text.startswith(READY):
            ready.append(True)

    with sync_playwright() as p:
        # webgl without a gpu: swiftshader
        browser = p.chromium.launch(
            args=["--enable-unsafe-swiftshader", "--use-angle=swiftshader"])
        page = browser.new_context(
            viewport={"width": 800, "height": 600}).new_page()
        page.on("console", on_console)
        page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
        start = time.perf_counter()
        page.goto(serve(args.page))
        while not ready and not problems and (
                time.perf_counter() - start < args.timeout):
            page.wait_for_timeout(200)
        def wait_for(condition, seconds=10.0):
            '''until condition() holds (the app runs in its own time)'''
            end = time.perf_counter() + seconds
            while not condition() and time.perf_counter() < end:
                page.wait_for_timeout(100)
            return condition()

        if ready:
            # input reaches kivy (examples/hello: a text input above a
            # button, at the bottom; it prints what it gets), the window
            # follows the page's size
            box = page.locator("#canvas").bounding_box()
            x, bottom = box["x"] + box["width"] / 2, box["y"] + box["height"]
            page.mouse.click(x, bottom - 100)
            page.wait_for_timeout(500)  # the text input takes the focus
            page.keyboard.type("abc")
            if args.hello and not wait_for(lambda: "text: abc" in lines):
                problems.append("input lost: no 'text: abc'")
            page.mouse.click(x, bottom - 45)
            if args.hello:
                if not wait_for(lambda: "clicks: 1" in lines):
                    problems.append("input lost: no 'clicks: 1'")
            else:
                page.wait_for_timeout(500)
            page.set_viewport_size({"width": 1000, "height": 700})
            canvas_size = "[canvas.clientWidth, canvas.clientHeight]"
            if not wait_for(lambda: page.evaluate(canvas_size) == [1000, 700]):
                problems.append(f"canvas is {page.evaluate(canvas_size)}, "
                                "not the page's 1000x700")
        elif not problems:
            problems.append(
                f"not running after {args.timeout:.0f} s, status: "
                f"{page.inner_text('#status')!r}")
        if args.screenshot:
            args.screenshot.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(args.screenshot))
        browser.close()

    print(f"{time.perf_counter() - start:.1f} s{'' if problems else ', ok'}")
    for problem in problems:
        print(f"   {problem}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
