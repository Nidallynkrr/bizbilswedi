"""Publish the next post to the Facebook Page and its Instagram account.

Runs from GitHub Actions a few times a day; it only publishes when the
Stockholm clock is inside one of the slots in config.json (12:00 and 20:00),
and never twice for the same slot.

Environment:
  META_PAGE_TOKEN  long-lived Page access token (pages_manage_posts,
                   pages_read_engagement, instagram_basic, instagram_content_publish)
  FB_PAGE_ID       numeric id of the Facebook Page
  IG_USER_ID       id of the Instagram professional account linked to the Page
  FORCE_SLOT       optional "12:00"/"20:00" – post now for that slot
  DRY_RUN          "1"/"true" – render and print, do not call Meta
"""
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from render import load_posts, render

ROOT = Path(__file__).parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
STATE = ROOT / "state" / "posted.json"
GRAPH = f"https://graph.facebook.com/{CONFIG['graph_api_version']}"


def truthy(v):
    return str(v).strip().lower() in {"1", "true", "yes", "on"}


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"log": []}


def save_state(state):
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def current_slot(now):
    forced = os.getenv("FORCE_SLOT", "").strip()
    if forced:
        return forced
    early = timedelta(minutes=CONFIG["early_tolerance_minutes"])
    late = timedelta(minutes=CONFIG["late_tolerance_minutes"])
    for slot in CONFIG["slots"]:
        hh, mm = map(int, slot.split(":"))
        target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if target - early <= now <= target + late:
            return slot
    return None


def pick_post(posts, state, today):
    done = {e["post_id"] for e in state["log"] if e.get("fb_id")}
    for p in posts:
        if p["id"] in done:
            continue
        if p.get("expires") and today > p["expires"]:
            continue
        return p
    return None


def build_caption(post):
    parts = [post["caption"].strip(), f"📌 المصدر: {post['source']}",
             CONFIG["disclaimer"], CONFIG["hashtags"]]
    return "\n\n".join(parts)


def graph(method, path, **kwargs):
    r = requests.request(method, f"{GRAPH}/{path}", timeout=120, **kwargs)
    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text}
    if r.status_code >= 400 or "error" in data:
        raise RuntimeError(f"{method} {path} -> {r.status_code}: {data}")
    return data


def post_facebook(token, page_id, image_path, caption):
    with open(image_path, "rb") as fh:
        data = graph("POST", f"{page_id}/photos",
                     data={"message": caption, "access_token": token, "published": "true"},
                     files={"source": ("post.jpg", fh, "image/jpeg")})
    photo_id = data["id"]
    info = graph("GET", photo_id, params={"fields": "images", "access_token": token})
    images = sorted(info.get("images", []), key=lambda i: i.get("width", 0), reverse=True)
    url = images[0]["source"] if images else None
    return data.get("post_id", photo_id), url


def post_instagram(token, ig_id, image_url, caption):
    c = graph("POST", f"{ig_id}/media",
              data={"image_url": image_url, "caption": caption, "access_token": token})
    container = c["id"]
    for _ in range(30):
        s = graph("GET", container, params={"fields": "status_code", "access_token": token})
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") in {"ERROR", "EXPIRED"}:
            raise RuntimeError(f"Instagram container {container}: {s}")
        time.sleep(4)
    pub = graph("POST", f"{ig_id}/media_publish",
                data={"creation_id": container, "access_token": token})
    return pub["id"]


def main():
    tz = ZoneInfo(CONFIG["timezone"])
    now = datetime.now(tz)
    dry = truthy(os.getenv("DRY_RUN", ""))
    slot = current_slot(now)
    if not slot:
        print(f"{now:%Y-%m-%d %H:%M} Stockholm: not inside a posting window – nothing to do.")
        return 0
    slot_key = f"{now:%Y-%m-%d} {slot}"
    state = load_state()
    entry = next((e for e in state["log"] if e["slot"] == slot_key), None)

    if entry and entry.get("fb_id") and entry.get("ig_id"):
        print(f"Slot {slot_key} already published (post {entry['post_id']}).")
        return 0

    posts = load_posts()
    if entry:  # Facebook went out earlier, Instagram failed – retry Instagram only
        post = next(p for p in posts if p["id"] == entry["post_id"])
    else:
        post = pick_post(posts, state, now.strftime("%Y-%m-%d"))
        if not post:
            print("::error::All posts in content/posts.json have been published. Add new posts.")
            return 1

    remaining = len([p for p in posts if p["id"] not in
                     {e['post_id'] for e in state['log'] if e.get('fb_id')}]) - (0 if entry else 1)
    caption = build_caption(post)
    tmp = Path(tempfile.gettempdir()) / f"post_{post['id']}.jpg"
    render(post, tmp)
    print(f"Slot {slot_key}: post #{post['id']} – {post['title']}  ({remaining} left after this)")

    if dry:
        print("DRY RUN – caption:\n" + caption)
        return 0

    token = os.environ["META_PAGE_TOKEN"]
    page_id = os.environ["FB_PAGE_ID"]
    ig_id = os.getenv("IG_USER_ID", "").strip()

    if not entry:
        entry = {"slot": slot_key, "post_id": post["id"],
                 "at": now.isoformat(timespec="seconds")}
        state["log"].append(entry)
    errors = []
    if not entry.get("fb_id"):
        try:
            entry["fb_id"], entry["image_url"] = post_facebook(token, page_id, tmp, caption)
            print("Facebook OK:", entry["fb_id"])
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Facebook: {exc}")
    if ig_id and entry.get("fb_id") and not entry.get("ig_id"):
        try:
            entry["ig_id"] = post_instagram(token, ig_id, entry["image_url"], caption)
            print("Instagram OK:", entry["ig_id"])
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Instagram: {exc}")
    elif not ig_id:
        entry["ig_id"] = "skipped"

    if not entry.get("fb_id"):
        state["log"].remove(entry)
    save_state(state)
    if remaining <= 6:
        print(f"::warning::Only {remaining} unpublished posts left – add more to content/posts.json.")
    for e in errors:
        print("::error::" + e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
