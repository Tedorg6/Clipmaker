"""The sandbox check of real posting (brief section 19). You run this yourself; the tests never do.

For each platform you have connected in ClipMaker, it asks you first, then uploads a 3-second grey test video
that nobody else can see:

- YouTube: uploaded as private. ClipMaker can't delete videos (it only asks to upload and read), so delete it
  in YouTube Studio afterwards.
- Instagram: uploaded but never published. Instagram deletes unpublished uploads by itself after 24 hours.
- Facebook Page: uploaded but never published, then deleted.
- TikTok: skipped. ClipMaker doesn't upload to TikTok (you post there yourself).

Close ClipMaker first, so the two don't use the sign-ins at the same time. Then, from the ClipMaker folder:

    uv run python scripts/sandbox_post.py              # ClipMaker run from this folder (its data folder)
    uv run python scripts/sandbox_post.py --desktop    # the desktop app's data folder
    uv run python scripts/sandbox_post.py --data PATH  # another data folder
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

NAMES = {"youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = ap.add_mutually_exclusive_group()
    where.add_argument("--desktop", action="store_true", help="use the desktop app's data folder")
    where.add_argument("--data", type=Path, help="use this data folder")
    ap.add_argument("--only", choices=sorted(NAMES), help="test one platform only")
    args = ap.parse_args()

    if not sys.stdin.isatty():
        print("Run this yourself in a terminal: it asks before each upload.")
        return 2
    if args.data:
        os.environ["CLIPMAKER_DATA"] = str(args.data.resolve())
    elif args.desktop:
        os.environ["CLIPMAKER_DESKTOP"] = "1"

    from backend import config, db
    from backend.services import posting
    from backend.services.accounts import core

    if core.test_base():
        print(f"Note: {core.TEST_BASE_ENV} is set, so this talks to the fake platforms at {core.test_base()}, "
              "not the real ones.")
    if not config.DB_PATH.exists():
        print(f"No ClipMaker data in {config.DATA_DIR}. Use --desktop or --data to point at the right folder.")
        return 2
    db.migrate()
    print(f"Using the ClipMaker data in {config.DATA_DIR}\n")

    tried = failed = 0
    for pid, name in NAMES.items():
        if args.only and pid != args.only:
            continue
        rec = core.record(pid)
        if rec["status"] != "connected":
            state = "needs reconnecting" if rec["status"] == "reconnect" else "isn't connected"
            print(f"{name}: skipped ({state} in ClipMaker).")
            continue
        who = rec.get("account_name") or "your account"
        what = {
            "youtube": f"a private 3-second test video to {who} (only you can see it; delete it in YouTube Studio)",
            "instagram": f"a 3-second test video to {who}, never published (Instagram deletes it after 24 hours)",
            "facebook": f"a 3-second test video to {who}, never published, then deleted",
        }[pid]
        answer = input(f"{name}: upload {what}? Type yes to go ahead: ").strip().lower()
        if answer != "yes":
            print(f"{name}: skipped.")
            continue
        tried += 1
        try:
            print(f"{name}: {posting.test_upload(pid)}")
        except posting.PostError as exc:
            failed += 1
            print(f"{name}: didn't work. {exc.message}")
        except core.AccountError as exc:
            failed += 1
            print(f"{name}: didn't work. {exc.friendly.title} {exc.friendly.message}")
    print("\nTikTok: skipped (ClipMaker doesn't upload to TikTok; you post there yourself).")
    if not tried:
        print("Nothing was uploaded.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
