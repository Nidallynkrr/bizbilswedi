"""Publish the next post (or reel) to the Facebook Page and its Instagram account.

Runs from GitHub Actions a few times a day; it only publishes when the
Stockholm clock is inside one of the slots in config.json, and never twice for
the same slot:
  * "slots"       image posts from content/posts.json (every day 12:00 / 20:00)
  * "reel_slots"  video reels from content/reels.json (e.g. 21:00 Thu/Fri/Sun)

Environment:
  META_PAGE_TOKEN  long-lived Page access token (pages_manage_posts,
                   pages_read_engagement, instagram_basic, instagram_content_publish)
  FB_PAGE_ID       numeric id of the Facebook Page
  IG_USER_ID       id of the Instagram professional account linked to the Page
  FORCE_SLOT       optional "12:00"/"20:00"/"21:00" – post now for that slot
  DRY_RUN          "1"/"true" – render and print, do not call Meta
  SCHEDULE_REELS   "1"/"true" – schedule all remaining reels natively on the
                   Facebook Page (Instagram still goes out at slot time)
  REEL_TEST        "1"/"true" – upload the next reel to Facebook and Instagram
                   but do NOT publish it (checks token + permissions + video)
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
VER = CONFIG["graph_api_version"]
GRAPH = f"https://graph.facebook.com/{VER}"
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def truthy(v):
    return str(v).strip().lower() in {"1", "true", "yes", "on"}


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"log": []}


def save_state(state):
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def load_reels():
    p = ROOT / "content" / "reels.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def in_window(now, slot):
    early = timedelta(minutes=CONFIG["early_tolerance_minutes"])
    late = timedelta(minutes=CONFIG["late_tolerance_minutes"])
    hh, mm = map(int, slot.split(":"))
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return target - early <= now <= target + late


def due_slots(now):
    """[(slot, kind)] for every slot whose window is open right now."""
    reel_times = {r["time"] for r in CONFIG.get("reel_slots", [])}
    forced = os.getenv("FORCE_SLOT", "").strip()
    if forced:
        return [(forced, "reel" if forced in reel_times else "post")]
    out = [(s, "post") for s in CONFIG["slots"] if in_window(now, s)]
    today = DAYS[now.weekday()]
    for r in CONFIG.get("reel_slots", []):
        if today in r["days"] and in_window(now, r["time"]):
            out.append((r["time"], "reel"))
    return out


def pick_post(posts, state, today):
    done = {e.get("post_id") for e in state["log"] if e.get("fb_id")}
    for p in posts:
        if p["id"] in done:
            continue
        if p.get("expires") and today > p["expires"]:
            continue
        return p
    return None


def pick_reel(reels, state, today):
    done = {e.get("reel_id") for e in state["log"]
            if e.get("kind") == "reel" and (e.get("fb_id") or e.get("ig_id"))}
    for r in reels:
        if r["id"] in done:
            continue
        if r.get("expires") and today > r["expires"]:
            continue
        return r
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


def rupload(url, token, video):
    """Binary upload to Meta's resumable upload host (Facebook + Instagram)."""
    data = video.read_bytes()
    r = requests.post(url, data=data, timeout=600, headers={
        "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(data)),
        "Content-Type": "application/octet-stream"})
    try:
        body = r.json()
    except ValueError:
        body = {"raw": r.text[:500]}
    if r.status_code >= 400 or "error" in body or body.get("success") is False:
        raise RuntimeError(f"upload -> {r.status_code}: {body}")
    return body


# ---------------------------------------------------------------- image posts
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


def ig_wait(token, container, tries=30, pause=4):
    for _ in range(tries):
        s = graph("GET", container, params={"fields": "status_code,status", "access_token": token})
        if s.get("status_code") == "FINISHED":
            return
        if s.get("status_code") in {"ERROR", "EXPIRED"}:
            raise RuntimeError(f"Instagram container {container}: {s}")
        time.sleep(pause)
    raise RuntimeError(f"Instagram container {container} not ready after {tries * pause}s")


def post_instagram(token, ig_id, image_url, caption):
    c = graph("POST", f"{ig_id}/media",
              data={"image_url": image_url, "caption": caption, "access_token": token})
    ig_wait(token, c["id"])
    pub = graph("POST", f"{ig_id}/media_publish",
                data={"creation_id": c["id"], "access_token": token})
    return pub["id"]


# ---------------------------------------------------------------- reels
def fb_reel(token, page_id, video, caption, publish=True, schedule_at=None):
    start = graph("POST", f"{page_id}/video_reels",
                  data={"upload_phase": "start", "access_token": token})
    vid = start["video_id"]
    url = start.get("upload_url") or f"https://rupload.facebook.com/video-upload/{VER}/{vid}"
    rupload(url, token, video)
    if not publish:
        return vid
    finish = {"upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
              "description": caption, "access_token": token}
    if schedule_at:  # native Facebook scheduling (shows under "Scheduled" in Meta Business Suite)
        finish.update(video_state="SCHEDULED", scheduled_publish_time=str(int(schedule_at.timestamp())))
    graph("POST", f"{page_id}/video_reels", data=finish)
    # processing is asynchronous – watch it for a while so errors show up in the log
    for _ in range(36):
        st = graph("GET", vid, params={"fields": "status", "access_token": token}).get("status", {})
        phases = {k: (v or {}).get("status") for k, v in st.items() if isinstance(v, dict)}
        if "error" in phases.values() or st.get("video_status") == "error":
            raise RuntimeError(f"Facebook reel {vid} processing failed: {st}")
        if st.get("video_status") == "ready" or phases.get("publishing_phase") == "complete":
            break
        time.sleep(5)
    return vid


def fb_video_url(token, video_id, tries=24):
    """Public CDN URL of a video uploaded to the Page (used as Instagram fallback)."""
    for _ in range(tries):
        info = graph("GET", video_id, params={"fields": "source", "access_token": token})
        if info.get("source"):
            return info["source"]
        time.sleep(5)
    raise RuntimeError(f"Facebook video {video_id} has no source URL yet")


def ig_reel(token, ig_id, video, caption, publish=True, fb_video_id=None):
    """Upload the file directly (resumable). If Instagram rejects that, let it
    fetch the copy already uploaded to Facebook instead (video_url)."""
    base = {"media_type": "REELS", "caption": caption, "share_to_feed": "true",
            "access_token": token}
    try:
        c = graph("POST", f"{ig_id}/media", data={**base, "upload_type": "resumable"})
        cid = c["id"]
        url = c.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{VER}/{cid}"
        rupload(url, token, video)
    except Exception as exc:  # noqa: BLE001
        if not fb_video_id:
            raise
        print(f"Instagram direct upload failed ({exc}); using the Facebook copy instead")
        c = graph("POST", f"{ig_id}/media",
                  data={**base, "video_url": fb_video_url(token, fb_video_id)})
        cid = c["id"]
    ig_wait(token, cid, tries=60, pause=6)          # video processing: up to 6 min
    if not publish:
        return cid
    pub = graph("POST", f"{ig_id}/media_publish",
                data={"creation_id": cid, "access_token": token})
    return pub["id"]


def reel_video(reel):
    path = ROOT / "reels" / f"reel_{reel['id']:02d}.mp4"
    if not path.exists():                           # not pre-rendered: build it now
        from render_reel import render_reel
        path.parent.mkdir(exist_ok=True)
        render_reel(reel, path)
    return path


# ---------------------------------------------------------------- slot handlers
def handle_post(now, slot, state, dry):
    slot_key = f"{now:%Y-%m-%d} {slot}"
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

    done = {e.get("post_id") for e in state["log"] if e.get("fb_id")}
    remaining = len([p for p in posts if p["id"] not in done]) - (0 if entry else 1)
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


def handle_reel(now, slot, state, dry, test):
    slot_key = f"{now:%Y-%m-%d} {slot} reel"
    entry = next((e for e in state["log"] if e["slot"] == slot_key), None)
    if entry and entry.get("fb_id") and entry.get("ig_id") and not test:
        print(f"Slot {slot_key} already published (reel {entry['reel_id']}).")
        return 0

    reels = load_reels()
    if entry and not test:
        reel = next(r for r in reels if r["id"] == entry["reel_id"])
    else:
        reel = pick_reel(reels, state, now.strftime("%Y-%m-%d"))
        if not reel:
            print("::warning::No unpublished reels left in content/reels.json – reel slot skipped.")
            return 0

    caption = build_caption(reel)
    video = reel_video(reel)
    print(f"Slot {slot_key}: reel #{reel['id']} – {reel['hook']}  ({video.name}, "
          f"{video.stat().st_size / 1e6:.1f} MB)")
    if dry:
        print("DRY RUN – caption:\n" + caption)
        return 0

    token = os.environ["META_PAGE_TOKEN"]
    page_id = os.environ["FB_PAGE_ID"]
    ig_id = os.getenv("IG_USER_ID", "").strip()

    if test:
        errors, fb_vid = [], None
        try:
            fb_vid = fb_reel(token, page_id, video, caption, publish=False)
            print("REEL TEST Facebook OK: uploaded, NOT published")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"REEL TEST Facebook: {exc}")
        if ig_id:
            try:
                ig_reel(token, ig_id, video, caption, publish=False, fb_video_id=fb_vid)
                print("REEL TEST Instagram OK: uploaded and processed, NOT published")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"REEL TEST Instagram: {exc}")
        for e in errors:
            print("::error::" + e)
        return 1 if errors else 0

    if not entry:
        entry = {"slot": slot_key, "kind": "reel", "reel_id": reel["id"],
                 "at": now.isoformat(timespec="seconds")}
        state["log"].append(entry)
    errors = []
    if entry.get("fb_id") and entry.get("fb_scheduled"):
        print("Facebook reel OK (scheduled in advance on the Page):", entry["fb_id"])
    if not entry.get("fb_id"):
        try:
            entry["fb_id"] = fb_reel(token, page_id, video, caption)
            print("Facebook reel OK:", entry["fb_id"])
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Facebook reel: {exc}")
    if not ig_id:
        entry["ig_id"] = "skipped"
    elif not entry.get("ig_id"):
        try:
            entry["ig_id"] = ig_reel(token, ig_id, video, caption,
                                     fb_video_id=entry.get("fb_id"))
            print("Instagram reel OK:", entry["ig_id"])
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Instagram reel: {exc}")

    if not entry.get("fb_id") and entry.get("ig_id") in (None, "skipped"):
        state["log"].remove(entry)
    save_state(state)
    left = len([r for r in reels if r["id"] not in
                {e.get("reel_id") for e in state["log"] if e.get("kind") == "reel"}])
    print(f"{left} unpublished reels left.")
    if left == 0:
        print("::warning::That was the last reel in content/reels.json – add more reels.")
    for e in errors:
        print("::error::" + e)
    return 1 if errors else 0


def schedule_reels(now, state, dry):
    """Upload every remaining reel to Facebook as a natively scheduled reel, one per
    upcoming reel slot (config reel_slots). Each one is logged under its slot, so at
    slot time post.py only publishes it to Instagram (the IG API cannot schedule)."""
    reels = load_reels()
    taken = {e.get("reel_id") for e in state["log"] if e.get("kind") == "reel" and e.get("fb_id")}
    queue = [r for r in reels if r["id"] not in taken]
    token, page_id = os.getenv("META_PAGE_TOKEN"), os.getenv("FB_PAGE_ID")
    errors, day = [], now.date()
    while queue and (day - now.date()).days < 60:
        for rs in CONFIG.get("reel_slots", []):
            if DAYS[day.weekday()] not in rs["days"] or not queue:
                continue
            hh, mm = map(int, rs["time"].split(":"))
            when = datetime(day.year, day.month, day.day, hh, mm, tzinfo=now.tzinfo)
            if when < now + timedelta(minutes=30):
                continue
            slot_key = f"{day:%Y-%m-%d} {rs['time']} reel"
            if any(e["slot"] == slot_key for e in state["log"]):
                continue
            reel = queue.pop(0)
            if reel.get("expires") and f"{day:%Y-%m-%d}" > reel["expires"]:
                continue
            print(f"Scheduling reel #{reel['id']} – {reel['hook']} for {when:%a %Y-%m-%d %H:%M} Stockholm")
            if dry:
                continue
            try:
                vid = fb_reel(token, page_id, reel_video(reel), build_caption(reel), schedule_at=when)
                state["log"].append({"slot": slot_key, "kind": "reel", "reel_id": reel["id"],
                                     "at": now.isoformat(timespec="seconds"),
                                     "fb_id": vid, "fb_scheduled": when.isoformat()})
                save_state(state)
                print("Facebook reel SCHEDULED OK:", vid)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Facebook schedule reel #{reel['id']}: {exc}")
                queue.insert(0, reel)
                break
        if errors:
            break
        day += timedelta(days=1)
    for e in errors:
        print("::error::" + e)
    return 1 if errors else 0


def main():
    tz = ZoneInfo(CONFIG["timezone"])
    now = datetime.now(tz)
    dry = truthy(os.getenv("DRY_RUN", ""))
    test = truthy(os.getenv("REEL_TEST", ""))
    if truthy(os.getenv("SCHEDULE_REELS", "")):
        return schedule_reels(now, load_state(), dry)
    if test:
        reel_slot = (CONFIG.get("reel_slots") or [{"time": "21:00"}])[0]["time"]
        return handle_reel(now, reel_slot, load_state(), dry, test=True)
    slots = due_slots(now)
    if not slots:
        print(f"{now:%Y-%m-%d %H:%M} Stockholm: not inside a posting window – nothing to do.")
        return 0
    state = load_state()
    rc = 0
    for slot, kind in slots:
        if kind == "reel":
            rc |= handle_reel(now, slot, state, dry, test=False)
        else:
            rc |= handle_post(now, slot, state, dry)
    return rc


if __name__ == "__main__":
    sys.exit(main())
