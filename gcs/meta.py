"""Per-platform post text: title, description, hashtags, within each platform's limits."""
from __future__ import annotations

import re


def _dedupe(seq):
    seen, out = set(), []
    for s in seq:
        s = str(s).strip().lstrip("#").strip()
        k = s.lower().replace(" ", "")
        if s and k not in seen:
            seen.add(k)
            out.append(s)
    return out


def _tagify(s: str) -> str:
    """Hashtags can't contain spaces/punctuation on most platforms."""
    return re.sub(r"[\s·•,，.。!！?？/\\|｜\-–—'\"()（）]+", "", s)


def hashtags(job: dict, cfg: dict) -> dict[str, list[str]]:
    """Return {'zh': [...], 'en': [...]} hashtag lists (without '#')."""
    song, artist = job["song"], job["artist"]
    zh = _dedupe([*cfg["hashtags"]["base_zh"], artist, song, *job.get("tags_extra", []),
                  *cfg["hashtags"].get("fun_zh", [])])
    en_base = [*cfg["hashtags"]["base_en"]]
    # English names; for English-language songs the original names already are
    en_base.append(job.get("artist_en") or (job["artist"] if cfg.get("locale", "en") == "en" else ""))
    en_base.append(job.get("song_en") or (job["song"] if cfg.get("locale", "en") == "en" else ""))
    en = _dedupe([*en_base, *job.get("tags_extra_en", []), *cfg["hashtags"].get("fun_en", [])])
    return {"zh": [_tagify(t) for t in zh], "en": [_tagify(t) for t in en]}


def _hash_line(tags):
    return " ".join(f"#{t}" for t in tags)


def _localized(value, locale):
    if isinstance(value, dict) and value and set(value) <= {"en", "zh"}:
        return value.get(locale, value.get("en"))
    return value


def caption_title(job: dict, cfg: dict) -> str:
    cap = job.get("caption") or {}
    if cap.get("title"):
        return cap["title"].strip()
    tpl = _localized((cfg.get("caption") or {}).get("title"), cfg.get("locale", "en")) or "{song} - {artist}"
    return tpl.format(song=job["song"], artist=job["artist"], song_en=job.get("song_en", job["song"]),
                      artist_en=job.get("artist_en", job["artist"])).strip()


def _words_upto(text: str, limit: int) -> str:
    """text cut to `limit` characters at a word boundary (CJK text: anywhere)."""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut and not re.search(r"[一-鿿]", cut[-1] + text[limit:limit + 1]):
        cut = cut[:cut.rfind(" ")]
    return cut.strip(" -｜|")


def _short_title(title: str, job: dict, limit: int) -> str:
    """A title within `limit` characters: the whole one, else the part before ｜ / " - ",
    else the song with 🎸, else the song cut at a word."""
    if len(title) <= limit:
        return title
    for part in (title.split("｜")[0].strip(), title.split(" - ")[0].strip(), f"{job['song']}🎸", job["song"]):
        if part and len(part) <= limit:
            return part
    return _words_upto(job["song"], limit)


def posts(job: dict, cfg: dict) -> dict[str, dict]:
    locale = cfg.get("locale", "en")
    cap = job.get("caption") or {}
    title, body = caption_title(job, cfg), cap.get("body", "").strip()
    tags = hashtags(job, cfg)
    zh, en = tags["zh"], tags["en"]
    # zh: an English line for YouTube search, unless the names already are English
    english_already = (job.get("song_en", job["song"]) == job["song"]
                       and job.get("artist_en", job["artist"]) == job["artist"])
    yt_title_extra = job.get("youtube_title_suffix") or (
        f" | {job['song_en']} - {job.get('artist_en', '')} Guitar Solo"
        if job.get("song_en") and locale == "zh" and not english_already else "")
    out = {}

    # 小红书: title <= 20 chars, <= 10 topics
    out["xiaohongshu"] = {
        "title": job.get("xiaohongshu_title") or _short_title(title, job, 20),
        "body": body,
        "topics": zh[:10],
    }
    # 视频号: description with inline #topics, short title 6-16 chars
    short = job.get("short_title") or re.sub(r"[^\w一-鿿 ]", " ", f"{job['song']} {job['artist']} 吉他solo")
    out["channels"] = {
        "short_title": _words_upto(short, 16),
        "description": f"{title}\n{body}\n\n{_hash_line(zh[:10])}".strip(),
    }
    # Bilibili: title <= 80, tags <= 10 (each <= 20 chars), 演奏 zone
    out["bilibili"] = {
        "title": title[:80],
        "description": f"{body}\n\n{_hash_line(zh[:8])}".strip(),
        "tags": [t[:20] for t in zh[:10]],
        "zone": cfg["platforms"]["bilibili"].get("zone", "音乐区/演奏"),
    }
    # YouTube: title <= 100, first 3 hashtags in the description show above title
    yt_tags = _dedupe([*zh[:6], *en]) if locale == "zh" else en
    yt_title = (title + yt_title_extra).strip()
    if len(yt_title) > 100:
        yt_title = title[:100]
    out["youtube"] = {
        "title": yt_title,
        "description": "\n".join([
            *filter(None, [title, body, job.get("description_en", "")]), "",
            _hash_line(first := ([*en[:2], *zh[:1]] if locale == "zh" else en[:3])),
            _hash_line([t for t in _dedupe(zh[1:8] + en[2:8] if locale == "zh" else en[3:12])
                        if t.lower() not in {f.lower() for f in first}]),
        ]),
        "tags": _trim_yt_tags(yt_tags),
        "visibility": cfg["platforms"]["youtube"].get("visibility", "public"),
    }
    # Instagram: caption <= 2200 chars, <= 30 hashtags
    ig = (_dedupe([*en[:12], *zh[:10]]) if locale == "zh" else en)[:30]
    out["instagram"] = {
        "caption": f"{title}\n{body}\n{job.get('description_en', '')}\n.\n{_hash_line(ig)}".replace("\n\n", "\n"),
    }
    # Any other platform in the config (e.g. your own uploader): a generic post
    tags_all = zh if locale == "zh" else en
    for name, pc in (cfg.get("platforms") or {}).items():
        if name != "order" and isinstance(pc, dict) and name not in out:
            n = int(pc.get("max_tags", 10))
            out[name] = {"title": title[:int(pc.get("max_title", 100))],
                         "description": f"{body}\n\n{_hash_line(tags_all[:n])}".strip(),
                         "tags": tags_all[:n]}
    return out


def _trim_yt_tags(tags, limit=480):
    out, n = [], 0
    for t in tags:
        add = len(t) + (2 if " " in t else 0) + 1
        if n + add > limit:
            break
        out.append(t)
        n += add
    return out


def as_markdown(p: dict[str, dict], accounts: dict, locale: str = "en") -> str:
    zh = locale == "zh"
    names = {"xiaohongshu": "小红书" if zh else "Xiaohongshu (RED)", "channels": "视频号" if zh else "WeChat Channels",
             "bilibili": "哔哩哔哩" if zh else "Bilibili", "youtube": "YouTube", "instagram": "Instagram"}
    lines = ["# 各平台发布文案" if zh else "# Post text per platform", ""]
    for k, v in p.items():
        lines.append(f"## {names.get(k, k)}  ({'账号' if zh else 'account'}: {accounts.get(k, '?')})")
        for f, val in v.items():
            if isinstance(val, list):
                val = " ".join(f"#{x}" for x in val) if f in ("topics",) else ", ".join(val)
            lines.append(f"**{f}**:\n```\n{val}\n```")
        lines.append("")
    return "\n".join(lines)
