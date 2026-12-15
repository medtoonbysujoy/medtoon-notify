#!/usr/bin/env python3
"""MedToon push-notification automation (GitHub Actions).

Checks every run:
  1. YouTube channel RSS for a new upload (excluding one old video).
  2. The site sitemap for new /article/ routes.
New items -> FCM HTTP v1 push to topic "medtoon_all" with a `url`
data field so tapping the notification opens that video/article.

State lives in state.json next to this script; the workflow commits it
back after each run. First run (no state.json) only seeds state and
sends nothing.

Also builds videos.json (shared video list for the app/site, so every
phone does not call YouTube separately): all uploads via YouTube Data
API playlistItems + videos.list durations.

Env:
  FIREBASE_SERVICE_ACCOUNT  service-account JSON (GitHub secret)
  YOUTUBE_API_KEY           YouTube Data API v3 key (GitHub secret);
                            without it videos.json is skipped gracefully
  DRY_RUN=1                 detect + print, never send, never write files
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

CHANNEL_ID = "UCooOR36JFFxGp_2_7RpKLVg"
EXCLUDE_VIDEO = "tJWwnwJNZF4"
RSS_URL = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
SITEMAP_URL = "https://medtoonsujoy.web.app/sitemap.xml"
SITE = "https://medtoonsujoy.web.app"
TOPIC = "medtoon_all"
STATE_PATH = Path(__file__).parent / "state.json"
VIDEOS_PATH = Path(__file__).parent / "videos.json"
UPLOADS_PLAYLIST = "UUooOR36JFFxGp_2_7RpKLVg"
DRY_RUN = os.environ.get("DRY_RUN") == "1"
UA = {"User-Agent": "MedToonNotify/1.0 (+https://medtoonsujoy.web.app)"}


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def latest_video():
    """(video_id, title) of newest upload, or (None, None)."""
    root = ET.fromstring(fetch(RSS_URL))
    ns = {"a": "http://www.w3.org/2005/Atom",
          "yt": "http://www.youtube.com/xml/schemas/2015"}
    for entry in root.findall("a:entry", ns):
        vid = entry.findtext("yt:videoId", namespaces=ns)
        title = entry.findtext("a:title", namespaces=ns) or ""
        if vid and vid != EXCLUDE_VIDEO:
            return vid, title.strip()
    return None, None


def article_routes():
    root = ET.fromstring(fetch(SITEMAP_URL))
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    routes = []
    for loc in root.findall(".//s:loc", ns):
        url = (loc.text or "").strip()
        if url.startswith(SITE + "/article/"):
            routes.append(url[len(SITE):])
    return sorted(routes)


def page_title(route):
    try:
        html = fetch(SITE + route).decode("utf-8", "replace")
        m = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
        if m:
            t = re.sub(r"\s+", " ", m.group(1)).strip()
            t = re.sub(r"\s*[|—-]\s*MedToon by SUJOY.*$", "", t).strip()
            if t:
                return t
    except Exception as e:
        print(f"title fetch failed for {route}: {e}")
    return "MedToon by SUJOY"


def _creds(scopes):
    from google.oauth2 import service_account
    import google.auth.transport.requests
    info = json.loads(os.environ["FIREBASE_SERVICE_ACCOUNT"])
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=scopes)
    creds.refresh(google.auth.transport.requests.Request())
    return info, creds


def write_notification(ntype, title_bn, title_en, body, url):
    """Broadcast doc in Firestore `notifications` (uid='all') so the
    in-app bell shows it too. Same schema as the site's
    createNotification(). Failure is logged, never raised: the push
    still counts."""
    try:
        import requests
        from datetime import datetime, timezone
        info, creds = _creds(["https://www.googleapis.com/auth/datastore"])
        project = info["project_id"]
        s = lambda v: {"stringValue": v}
        fields = {
            "uid": s("all"),
            "type": s(ntype),
            "title": s(title_bn),
            "titleBn": s(title_bn),
            "titleEn": s(title_en),
            "body": s(body),
            "bodyBn": s(body),
            "bodyEn": s(body),
            "url": s(url),
            "read": {"booleanValue": False},
            "readBy": {"arrayValue": {"values": []}},
            "createdAt": {"timestampValue": datetime.now(timezone.utc)
                          .strftime("%Y-%m-%dT%H:%M:%SZ")},
        }
        r = requests.post(
            f"https://firestore.googleapis.com/v1/projects/{project}"
            "/databases/(default)/documents/notifications",
            headers={"Authorization": f"Bearer {creds.token}",
                     "Content-Type": "application/json"},
            json={"fields": fields}, timeout=30)
        print(f"Firestore notification {r.status_code}")
        r.raise_for_status()
    except Exception as e:
        print(f"Firestore notification failed (push unaffected): {e}")


def send_fcm(title, body, url, ntype="broadcast", title_en=None):
    if DRY_RUN:
        print(f"[dry-run] would send: {title} | {body} | {url}")
        print(f"[dry-run] would write Firestore notifications doc: "
              f"uid=all type={ntype} titleBn={title!r} "
              f"titleEn={title_en or title!r} bodyBn/bodyEn={body!r} url={url}")
        return
    import requests
    info, creds = _creds(
        ["https://www.googleapis.com/auth/firebase.messaging"])
    project = info["project_id"]
    payload = {"message": {
        "topic": TOPIC,
        "notification": {"title": title, "body": body},
        "data": {"url": url},
        "android": {"priority": "high",
                    "notification": {"click_action": "FLUTTER_NOTIFICATION_CLICK"}},
    }}
    r = requests.post(
        f"https://fcm.googleapis.com/v1/projects/{project}/messages:send",
        headers={"Authorization": f"Bearer {creds.token}",
                 "Content-Type": "application/json"},
        json=payload, timeout=30)
    print(f"FCM {r.status_code}: {r.text[:200]}")
    r.raise_for_status()
    write_notification(ntype, title, title_en or title, body, url)


def _api(path, params):
    params = dict(params, key=os.environ["YOUTUBE_API_KEY"])
    url = "https://www.googleapis.com/youtube/v3/" + path + "?" + urllib.parse.urlencode(params)
    return json.loads(fetch(url).decode("utf-8"))


def _duration_sec(iso):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    h, mi, sec = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + sec


def build_videos():
    """videos.json content dict, or None when no API key / on failure."""
    if not os.environ.get("YOUTUBE_API_KEY"):
        print("YOUTUBE_API_KEY not set: skipping videos.json")
        return None
    try:
        items, token = [], None
        while True:
            params = {"part": "snippet,contentDetails", "playlistId": UPLOADS_PLAYLIST,
                      "maxResults": 50}
            if token:
                params["pageToken"] = token
            data = _api("playlistItems", params)
            for it in data.get("items", []):
                sn = it.get("snippet", {})
                vid = (it.get("contentDetails") or {}).get("videoId") or \
                    (sn.get("resourceId") or {}).get("videoId")
                if not vid or vid == EXCLUDE_VIDEO:
                    continue
                thumbs = sn.get("thumbnails") or {}
                thumb = ((thumbs.get("high") or thumbs.get("medium") or
                          thumbs.get("default") or {}).get("url")
                         or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")
                items.append({
                    "id": vid,
                    "title": (sn.get("title") or "").strip(),
                    "publishedAt": (it.get("contentDetails") or {}).get("videoPublishedAt")
                                   or sn.get("publishedAt") or "",
                    "durationSec": 0,
                    "thumbnail": thumb,
                })
            token = data.get("nextPageToken")
            if not token:
                break
        # durations in batches of 50
        by_id = {v["id"]: v for v in items}
        ids = list(by_id)
        for i in range(0, len(ids), 50):
            data = _api("videos", {"part": "contentDetails",
                                   "id": ",".join(ids[i:i + 50])})
            for it in data.get("items", []):
                if it.get("id") in by_id:
                    by_id[it["id"]]["durationSec"] = _duration_sec(
                        (it.get("contentDetails") or {}).get("duration"))
        items.sort(key=lambda v: v["publishedAt"], reverse=True)
        # keep old updatedAt when the list is unchanged, so the workflow
        # does not commit every 10 minutes for nothing
        if VIDEOS_PATH.exists():
            try:
                old = json.loads(VIDEOS_PATH.read_text(encoding="utf-8"))
                if old.get("videos") == items:
                    return old
            except Exception:
                pass
        from datetime import datetime, timezone
        return {"updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "videos": items}
    except Exception as e:
        print(f"videos.json build failed (keeping old file): {e}")
        return None


def main():
    first_run = not STATE_PATH.exists()
    state = {"lastVideoId": None, "articles": []}
    if not first_run:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))

    try:
        vid, vtitle = latest_video()
    except Exception as e:
        print(f"video check failed, will retry next run: {e}")
        vid, vtitle = None, ""
    try:
        routes = article_routes()
    except Exception as e:
        print(f"article check failed, will retry next run: {e}")
        routes = None
    print(f"latest video: {vid} {vtitle!r}; articles in sitemap: {len(routes) if routes is not None else 'unknown'}")

    if first_run:
        state = {"lastVideoId": vid, "articles": routes if routes is not None else []}
        print("first run: state seeded, nothing sent")
    else:
        if vid and vid != state.get("lastVideoId"):
            send_fcm("নতুন ভিডিও এসেছে 🎬", vtitle,
                     f"https://www.youtube.com/watch?v={vid}",
                     ntype="video", title_en="New video is here 🎬")
            state["lastVideoId"] = vid
        if routes is not None:
            known = set(state.get("articles", []))
            for route in routes:
                if route not in known:
                    send_fcm("নতুন আর্টিকেল এসেছে 📖", page_title(route),
                             SITE + route,
                             ntype="article", title_en="New article is here 📖")
                    known.add(route)
            state["articles"] = sorted(known)

    videos = build_videos()
    if videos is not None:
        print(f"videos.json: {len(videos['videos'])} videos")
    if DRY_RUN:
        print("[dry-run] state/videos not written")
    else:
        if videos is not None:
            VIDEOS_PATH.write_text(
                json.dumps(videos, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8")
        STATE_PATH.write_text(
            json.dumps(state, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
