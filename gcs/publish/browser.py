"""A dedicated, normal Chrome (not an automation build) that stays logged in.

Google/WeChat/小红书 often refuse logins in automation browsers. So we start a
regular Chrome with its own profile and a debugging port, log in by hand once,
and Playwright attaches to it over CDP for every upload.
"""
from __future__ import annotations

import subprocess
import time
import urllib.request
from pathlib import Path

LOGIN_PAGES = {
    "bilibili": "https://passport.bilibili.com/login",
    "youtube": "https://studio.youtube.com/",
    "xiaohongshu": "https://creator.xiaohongshu.com/login",
    "channels": "https://channels.weixin.qq.com/login.html",
    "instagram": "https://www.instagram.com/accounts/login/",
}


def _alive(port: int) -> bool:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1)
        return True
    except Exception:
        return False


def start_chrome(bcfg: dict) -> str:
    port = int(bcfg.get("port", 9222))
    url = f"http://127.0.0.1:{port}"
    if _alive(port):
        return url
    profile = Path(bcfg["profile"]).expanduser()
    profile.mkdir(parents=True, exist_ok=True)
    subprocess.Popen([bcfg["chrome"], f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
                      "--no-first-run", "--no-default-browser-check"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        if _alive(port):
            return url
        time.sleep(0.5)
    raise RuntimeError("Chrome did not start with remote debugging")


def open_logins(bcfg: dict):
    pw, browser, ctx = connect(bcfg)
    for name, url in LOGIN_PAGES.items():
        page = ctx.new_page()
        page.goto(url)
    print("Log in to every tab (scan QR codes etc.). The profile remembers it; you can close Chrome after.")


def connect(bcfg: dict):
    from playwright.sync_api import sync_playwright
    url = start_chrome(bcfg)
    pw = sync_playwright().start()
    browser = pw.chromium.connect_over_cdp(url)
    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
    return pw, browser, ctx
