"""Publishing entry point. Refuses to run unless the render was approved."""
from __future__ import annotations

import json
from pathlib import Path

from ..pipeline import check_approved, load_job, output_dir


def run(job_path, platforms=None, submit=False, check_only=False) -> int:
    job, cfg = load_job(job_path)
    out = output_dir(job, Path(job["rpp"]).expanduser().parent)
    if not check_only:
        st = check_approved(job_path)
        files = st["report"]["files"]
    else:
        files = {}
    posts = json.loads((out / "posts.json").read_text(encoding="utf-8")) if (out / "posts.json").exists() else {}

    from .browser import connect
    from .platforms import UPLOADERS, AccountMismatch

    order = platforms or cfg["platforms"]["order"]
    pw, browser, ctx = connect(cfg["browser"])
    results, failed = {}, 0
    try:
        for name in order:
            pc = cfg["platforms"][name]
            expected = (cfg.get("accounts") or {}).get(name)
            if not expected:
                results[name] = "NO ACCOUNT: set accounts.%s in config/local.yaml" % name
                failed += 1
                print(f"  -> {name}: {results[name]}")
                continue
            up = UPLOADERS[name](ctx, posts.get(name, {}),
                                 Path(files.get(pc["variant"], "")) if files else None,
                                 (out / pc["cover"]) if pc.get("cover") and (out / pc["cover"]).exists() else None,
                                 expected)
            try:
                results[name] = up.run(submit=submit, check_only=check_only)
            except AccountMismatch as e:
                results[name] = f"ACCOUNT MISMATCH: {e}"
                failed += 1
            except Exception as e:      # keep going with the other platforms
                results[name] = f"FAILED: {e.__class__.__name__}: {e}"
                failed += 1
            print(f"  -> {name}: {results[name]}")
    finally:
        if not submit and not check_only:
            input("Tabs stay open for review. Press Enter here when done ... ")
        pw.stop()
    (out / "publish_log.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if failed else 0
