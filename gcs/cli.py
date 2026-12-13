"""Command line: gcs inspect | make | edit-template | approve | publish | posts | browser"""
from __future__ import annotations

import argparse
import json
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gcs", description="DAW recording (REAPER project or stems) + phone video -> finished guitar video")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("inspect", help="list tracks/items of an RPP or a song yaml")
    p.add_argument("rpp", help="a .RPP file, or a song yaml (rpp: or stems:)")

    p = sub.add_parser("make", help="render videos for a song yaml")
    p.add_argument("job")
    p.add_argument("--no-reaper", action="store_true", help="skip REAPER, use raw media mix (preview only)")
    p.add_argument("--mix", help="use this already-rendered mix instead of rendering")
    p.add_argument("--audio-only", action="store_true")

    p = sub.add_parser("edit-template", help="print an `edit:` skeleton with cuts on the guitar's phrases")
    p.add_argument("job")

    p = sub.add_parser("posts", help="print the per-platform captions/hashtags")
    p.add_argument("job")

    p = sub.add_parser("approve", help="mark the rendered videos as reviewed (unlocks publishing)")
    p.add_argument("job")

    p = sub.add_parser("browser", help="start the dedicated Chrome used for publishing (log in once)")
    p.add_argument("--login", action="store_true", help="open every platform's login page")

    p = sub.add_parser("publish", help="upload to platforms (requires approve)")
    p.add_argument("job")
    p.add_argument("--platform", "-p", action="append",
                   help="bilibili|youtube|xiaohongshu|channels|instagram (repeatable; default all)")
    p.add_argument("--submit", action="store_true",
                   help="actually press the publish button (default: fill everything, then stop for review)")
    p.add_argument("--check-accounts", action="store_true", help="only verify the logged-in accounts")

    a = ap.parse_args(argv)

    if a.cmd == "inspect":
        if a.rpp.endswith((".yaml", ".yml")):
            from .pipeline import load_job, load_project
            print(load_project(load_job(a.rpp)[0]).summary())
        else:
            from .rpp import Project
            print(Project(a.rpp).summary())
    elif a.cmd == "make":
        from .pipeline import make
        rep = make(a.job, no_reaper=a.no_reaper, mix_file=a.mix, only_audio=a.audio_only)
        print(json.dumps(rep, ensure_ascii=False, indent=2, default=str))
    elif a.cmd == "edit-template":
        from .pipeline import edit_template
        print(edit_template(a.job), end="")
    elif a.cmd == "posts":
        from .meta import as_markdown, posts
        from .pipeline import load_job
        job, cfg = load_job(a.job)
        print(as_markdown(posts(job, cfg), cfg["accounts"], cfg["locale"]))
    elif a.cmd == "approve":
        from .pipeline import approve
        st = approve(a.job)
        print(f"approved at {st['approved_at']}: {list(st['report']['files'].values())}")
    elif a.cmd == "browser":
        from .publish.browser import start_chrome, open_logins
        cfg = _defaults()
        start_chrome(cfg["browser"])
        if a.login:
            open_logins(cfg["browser"])
    elif a.cmd == "publish":
        from .publish import run
        sys.exit(run(a.job, a.platform, submit=a.submit, check_only=a.check_accounts))


def _defaults():
    import yaml
    from .pipeline import REPO, deep_merge
    cfg = yaml.safe_load((REPO / "config" / "defaults.yaml").read_text(encoding="utf-8"))
    local = REPO / "config" / "local.yaml"
    if local.exists():
        cfg = deep_merge(cfg, yaml.safe_load(local.read_text(encoding="utf-8")) or {})
    return cfg


if __name__ == "__main__":
    main()
