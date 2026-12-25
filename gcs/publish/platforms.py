"""Browser uploaders for 哔哩哔哩 / YouTube / 小红书 / 视频号 / Instagram.

Every uploader:
  1. opens the platform's upload page in the dedicated Chrome,
  2. waits for you to log in if needed,
  3. CHECKS THE LOGGED-IN ACCOUNT NAME against config `accounts` and aborts on
     a mismatch,
  4. uploads the video, fills title / text / tags (and cover where possible),
  5. without --submit: stops and leaves the tab open for you to check and press
     publish yourself; with --submit: presses publish and waits for success.

Web UIs change. Selectors are kept text-based where possible and every step
logs what it does, so a broken step is easy to spot and fix here.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse


class AccountMismatch(RuntimeError):
    pass


def norm(s: str | None) -> str:
    return re.sub(r"[\s@_\-·]", "", (s or "")).lower()


def goto(page, url):
    """Open url; don't wait for every tracker to finish ('load' can take > 30 s on rednote)."""
    page.goto(url, wait_until="domcontentloaded", timeout=60000)


def first(page, selectors, timeout=15000):
    """First selector that becomes visible."""
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        for s in selectors:
            loc = page.locator(s).first
            try:
                if loc.count() and loc.is_visible():
                    return loc
            except Exception:
                pass
        page.wait_for_timeout(300)
    raise TimeoutError(f"none of {selectors} appeared")


def fetch_json(page, url, headers=None):
    js = """async ([url, headers]) => {
        const r = await fetch(url, {credentials: 'include', headers: headers || {}});
        return await r.text();
    }"""
    try:
        return json.loads(page.evaluate(js, [url, headers or {}]))
    except Exception:
        return None


def type_rich(page, loc, text):
    """Type into a contenteditable editor line by line."""
    loc.click()
    for i, line in enumerate(text.split("\n")):
        if i:
            page.keyboard.press("Enter")
        if line:
            page.keyboard.insert_text(line)


class Uploader:
    name = ""
    label = ""
    upload_url = ""
    home_url = ""
    login_markers = ("login", "passport", "signin", "accounts/login")

    def __init__(self, ctx, post: dict, video: Path, cover: Path | None, expected: str):
        self.ctx, self.post, self.video, self.cover, self.expected = ctx, post, video, cover, expected

    def log(self, msg):
        print(f"[{self.label}] {msg}", flush=True)

    # -- login / account ---------------------------------------------------
    def wait_login(self, page, timeout=300):
        t0 = time.time()
        warned = False
        while any(m in page.url for m in self.login_markers) or not self.logged_in(page):
            if not warned:
                self.log("not logged in: please log in in the Chrome window (waiting up to 5 min)")
                warned = True
            if time.time() - t0 > timeout:
                raise TimeoutError("login timed out")
            page.wait_for_timeout(2000)
            if self.upload_url not in page.url and not any(m in page.url for m in self.login_markers):
                goto(page, self.upload_url)

    def logged_in(self, page) -> bool:
        return True

    def account(self, page) -> str | None:
        """Logged-in account name (platform specific); None if unknown."""
        return None

    def verify_account(self, page):
        found = self.account(page)
        if found is None:
            # fallback: the expected name must be visible on the creator home page
            if self.home_url:
                goto(page, self.home_url)
                page.wait_for_timeout(4000)
            body = page.inner_text("body")
            if norm(self.expected) in norm(body):
                found = self.expected
        if norm(found) != norm(self.expected):
            raise AccountMismatch(f"logged in as {found!r}, expected {self.expected!r}: NOT uploading")
        self.log(f"account OK: {found}")

    # -- flow ------------------------------------------------------------------
    def run(self, submit: bool, check_only: bool = False) -> str:
        page = self.ctx.new_page()
        goto(page, self.upload_url)
        page.wait_for_load_state("domcontentloaded")
        self.wait_login(page)
        self.verify_account(page)
        if check_only:
            page.close()
            return "account-ok"
        if self.upload_url not in page.url:
            goto(page, self.upload_url)
            page.wait_for_load_state("domcontentloaded")
        self.fill(page)
        if not submit:
            self.log("everything is filled in. Check the tab and press publish yourself.")
            return "filled"
        self.submit(page)
        self.log("published")
        return "published"

    def upload_file(self, page, accept_hint="video"):
        inp = page.locator("input[type=file]").first
        inp.wait_for(state="attached", timeout=30000)
        inp.set_input_files(str(self.video))
        self.log(f"uploading {self.video.name}")

    def fill(self, page):
        raise NotImplementedError

    def submit(self, page):
        raise NotImplementedError


# ---------------------------------------------------------------------------
class Bilibili(Uploader):
    name, label = "bilibili", "哔哩哔哩"
    upload_url = "https://member.bilibili.com/platform/upload/video/frame"

    def account(self, page):
        j = fetch_json(page, "https://api.bilibili.com/x/web-interface/nav")
        if j and j.get("data", {}).get("isLogin"):
            return j["data"]["uname"]
        return None

    def logged_in(self, page):
        j = fetch_json(page, "https://api.bilibili.com/x/web-interface/nav")
        return bool(j and j.get("data", {}).get("isLogin"))

    def fill(self, page):
        p = self.post
        self.upload_file(page)
        title = first(page, ["input[placeholder*='标题']", ".video-title input"], 120000)
        title.fill(p["title"])
        # tags: remove auto-suggested ones? keep; add ours
        tag = first(page, ["input[placeholder*='回车']", ".tag-input input", "input[placeholder*='标签']"])
        for t in p["tags"]:
            tag.fill(t)
            tag.press("Enter")
            page.wait_for_timeout(250)
        desc = first(page, [".ql-editor", "div[contenteditable=true][data-placeholder*='简介']",
                            "textarea[placeholder*='简介']"])
        type_rich(page, desc, p["description"])
        if self.cover:
            try:
                page.get_by_text("更换封面").first.click(timeout=5000)
                page.locator("input[type=file][accept*='image']").last.set_input_files(str(self.cover))
                page.wait_for_timeout(2000)
                first(page, ["button:has-text('完成')", "span:has-text('完成')"], 10000).click()
                self.log("cover set")
            except Exception as e:
                self.log(f"cover not set automatically ({e.__class__.__name__}); set it by hand")
        self.log(f"zone: please make sure it is {p['zone']}")
        # wait for upload to finish
        page.wait_for_selector("text=上传完成", timeout=30 * 60 * 1000)

    def submit(self, page):
        first(page, ["span:has-text('立即投稿')", "button:has-text('立即投稿')"]).click()
        page.wait_for_selector("text=稿件投递成功", timeout=120000)


# ---------------------------------------------------------------------------
class YouTube(Uploader):
    name, label = "youtube", "YouTube"
    upload_url = "https://www.youtube.com/upload"
    home_url = "https://studio.youtube.com/"
    login_markers = ("accounts.google.com",)

    def account(self, page):
        if "studio.youtube.com" not in page.url:
            goto(page, self.home_url)
        try:
            name = page.locator("#entity-name").first.inner_text(timeout=15000).strip()
        except Exception:
            name = None
        if name and norm(name) == norm(self.expected):
            return name
        # handle (@...) as alternative
        try:
            page.locator("#avatar-btn").first.click(timeout=5000)
            handle = page.locator("#channel-handle, yt-formatted-string#channel-handle").first.inner_text(timeout=5000)
            page.keyboard.press("Escape")
            if norm(handle) == norm(self.expected):
                return handle
        except Exception:
            pass
        return name

    def fill(self, page):
        p = self.post
        if "studio.youtube.com" not in page.url or "upload" not in page.url:
            goto(page, self.upload_url)
        page.locator("input[type=file]").first.set_input_files(str(self.video))
        self.log(f"uploading {self.video.name}")
        title = first(page, ["#title-textarea #textbox", "ytcp-social-suggestions-textbox#title-textarea div#textbox"], 120000)
        title.click()
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.insert_text(p["title"])
        desc = first(page, ["#description-textarea #textbox"])
        type_rich(page, desc, p["description"])
        if self.cover:
            try:
                page.locator("input#file-loader, input[type=file][accept*='image']").first.set_input_files(str(self.cover))
                self.log("thumbnail set")
            except Exception:
                self.log("thumbnail not set (channel may need verification); set it by hand")
        page.locator("tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']").click()
        try:
            page.locator("#toggle-button").click(timeout=5000)   # "Show more"
            tags = first(page, ["#tags-container input", "input[aria-label='Tags']"])
            tags.fill(",".join(p["tags"]) + ",")
        except Exception:
            self.log("tags field not found; skipped")
        for _ in range(3):
            page.locator("#next-button").click()
            page.wait_for_timeout(1200)
        vis = {"public": "PUBLIC", "unlisted": "UNLISTED", "private": "PRIVATE"}[p.get("visibility", "public")]
        page.locator(f"tp-yt-paper-radio-button[name='{vis}']").click()

    def submit(self, page):
        page.wait_for_function(
            "() => !document.querySelector('#done-button')?.hasAttribute('disabled')", timeout=30 * 60 * 1000)
        page.locator("#done-button").click()
        page.wait_for_selector("ytcp-video-share-dialog, text=Video published", timeout=30 * 60 * 1000)


# ---------------------------------------------------------------------------
class Xiaohongshu(Uploader):
    name, label = "xiaohongshu", "小红书"
    # Same accounts on both: logins from abroad often land on the international rednote.com.
    hosts = ("creator.xiaohongshu.com", "creator.rednote.com")
    upload_path, home_path = "/publish/publish?source=official", "/new/home"
    upload_url = "https://creator.xiaohongshu.com" + upload_path
    home_url = "https://creator.xiaohongshu.com" + home_path

    def account(self, page):
        host = urlparse(page.url).netloc or self.hosts[0]
        for path in ("/api/galaxy/creator/home/personal_info", "/api/galaxy/user/info"):
            j = fetch_json(page, f"https://{host}{path}")
            d = j.get("data") if isinstance(j, dict) else None
            if not isinstance(d, dict):     # logged out: data is an error id string
                continue
            for k in ("name", "nickname", "userName"):
                if d.get(k):
                    return d[k]
        return None

    def use_host(self, host):
        self.upload_url = f"https://{host}{self.upload_path}"
        self.home_url = f"https://{host}{self.home_path}"

    def pick_host(self):
        """Upload on whichever creator site the account is logged in on."""
        page = self.ctx.new_page()
        try:
            for host in self.hosts:
                goto(page, f"https://{host}{self.home_path}")
                page.wait_for_load_state("domcontentloaded")
                page.wait_for_timeout(1500)
                if self.account(page):
                    self.use_host(host)
                    self.log(f"logged in on {host}")
                    return host
        finally:
            page.close()
        return None

    def run(self, submit, check_only=False):
        self.pick_host()
        return super().run(submit, check_only)

    def fill(self, page):
        p = self.post
        try:
            page.get_by_text("上传视频").first.click(timeout=5000)
        except Exception:
            pass
        self.upload_file(page)
        title = first(page, ["input[placeholder*='标题']", "input.d-text"], 180000)
        title.fill(p["title"])
        editor = first(page, ["#post-textarea", ".ql-editor", "div[contenteditable=true]"])
        type_rich(page, editor, p["body"])
        page.keyboard.press("Enter")
        for t in p["topics"]:
            page.keyboard.insert_text(f"#{t}")
            page.wait_for_timeout(1500)
            try:   # pick the matching topic from the suggestion list
                sug = page.locator("#creator-editor-topic-container .item, .publish-topic-item, [class*=topic] li").first
                sug.click(timeout=3000)
            except Exception:
                page.keyboard.insert_text(" ")
            page.wait_for_timeout(300)
        if self.cover:
            try:
                page.get_by_text(re.compile("设置封面|修改封面|编辑封面")).first.click(timeout=8000)
                page.locator("input[type=file][accept*='image']").last.set_input_files(str(self.cover))
                page.wait_for_timeout(2500)
                first(page, ["button:has-text('确定')", "button:has-text('完成')"], 10000).click()
                self.log("cover set")
            except Exception as e:
                self.log(f"cover not set automatically ({e.__class__.__name__}); set it by hand")
        page.wait_for_selector("text=上传成功", timeout=30 * 60 * 1000)

    def submit(self, page):
        first(page, ["button:has-text('发布')", "span:has-text('发布')"]).click()
        page.wait_for_selector("text=发布成功", timeout=120000)


# ---------------------------------------------------------------------------
class Channels(Uploader):
    name, label = "channels", "视频号"
    upload_url = "https://channels.weixin.qq.com/platform/post/create"
    home_url = "https://channels.weixin.qq.com/platform"
    login_markers = ("login.html",)

    def account(self, page):
        if "/platform" not in page.url:
            goto(page, self.home_url)
        try:
            return page.locator(".finder-nickname, .account-info .name, [class*=nickname]").first.inner_text(
                timeout=15000).strip()
        except Exception:
            return None

    def fill(self, page):
        p = self.post
        self.upload_file(page)
        desc = first(page, [".input-editor", "div[contenteditable][data-placeholder]", "div[contenteditable=true]"], 60000)
        type_rich(page, desc, p["description"])
        try:
            st = first(page, ["input[placeholder*='6-16']", "input[placeholder*='短标题']"], 8000)
            st.fill(p["short_title"])
        except Exception:
            self.log("short title field not found; skipped")
        if self.cover:
            try:
                page.get_by_text(re.compile("更换封面|编辑封面")).first.click(timeout=8000)
                page.locator("input[type=file][accept*='image']").last.set_input_files(str(self.cover))
                page.wait_for_timeout(2500)
                first(page, ["button:has-text('确认')", "button:has-text('确定')"], 10000).click()
                self.log("cover set")
            except Exception as e:
                self.log(f"cover not set automatically ({e.__class__.__name__}); set it by hand")
        page.wait_for_function(
            "() => [...document.querySelectorAll('button')].some(b => b.innerText.trim()==='发表' && !b.disabled"
            " && !b.className.includes('disabled'))", timeout=30 * 60 * 1000)

    def submit(self, page):
        page.locator("button:has-text('发表')").last.click()
        page.wait_for_url(re.compile(r"post/list"), timeout=120000)


# ---------------------------------------------------------------------------
# The logged-in user's sidebar link: <a href="/<username>/"> with the avatar and a "Profile" label.
PROFILE_LINK_JS = """() => {
  const links = [...document.querySelectorAll('a[href]')]
    .filter(a => /^\\/[A-Za-z0-9._]+\\/$/.test(a.getAttribute('href')) && a.querySelector('img'));
  const labelled = links.find(a => [...a.querySelectorAll('span')]
    .some(s => ['Profile', '主页', '个人主页'].includes(s.innerText.trim())));
  const a = labelled || links.find(a => /profile picture|头像/.test(a.querySelector('img').alt || ''));
  return a ? a.getAttribute('href').slice(1, -1) : null;
}"""


class Instagram(Uploader):
    name, label = "instagram", "Instagram"
    upload_url = "https://www.instagram.com/"
    login_markers = ("accounts/login",)

    def account(self, page):
        j = fetch_json(page, "https://www.instagram.com/api/v1/accounts/current_user/?edit=true",
                       {"X-IG-App-ID": "936619743392459"})
        if isinstance(j, dict) and j.get("user"):
            return j["user"].get("username")
        # the API now often answers with the HTML app: read the sidebar's own profile link instead
        try:
            return page.evaluate(PROFILE_LINK_JS)
        except Exception:
            return None

    def logged_in(self, page):
        return "accounts/login" not in page.url and bool(self.account(page))

    def fill(self, page):
        p = self.post
        first(page, ["svg[aria-label='New post']", "svg[aria-label='Create']", "svg[aria-label='新帖子']",
                     "svg[aria-label='创建']"]).click()
        try:
            first(page, ["text=Post", "text=帖子"], 4000).click()
        except Exception:
            pass
        with page.expect_file_chooser() as fc:
            first(page, ["button:has-text('Select from computer')", "button:has-text('从电脑中选择')"]).click()
        fc.value.set_files(str(self.video))
        self.log(f"uploading {self.video.name}")
        try:
            first(page, ["button:has-text('OK')", "button:has-text('确定')"], 6000).click()  # "videos are reels" notice
        except Exception:
            pass
        try:  # keep original 9:16 framing
            first(page, ["svg[aria-label='Select crop']", "svg[aria-label='选择裁剪']"], 8000).click()
            first(page, ["text=Original", "text=原始"], 4000).click()
        except Exception:
            pass
        for _ in range(2):
            first(page, ["div[role=button]:has-text('Next')", "div[role=button]:has-text('下一步')"], 60000).click()
            page.wait_for_timeout(1500)
        if self.cover:
            self.log("Instagram: pick the cover frame by hand if you want (web upload can't take a file)")
        cap = first(page, ["div[aria-label='Write a caption...']", "div[aria-label^='Write a caption']",
                           "div[aria-label^='添加说明']", "div[contenteditable=true]"])
        type_rich(page, cap, p["caption"])

    def submit(self, page):
        first(page, ["div[role=button]:has-text('Share')", "div[role=button]:has-text('分享')"]).click()
        page.wait_for_selector("text=/Your reel has been shared|Your post has been shared|已分享/",
                               timeout=30 * 60 * 1000)


UPLOADERS = {c.name: c for c in (Bilibili, YouTube, Xiaohongshu, Channels, Instagram)}
