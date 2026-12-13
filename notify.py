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

Env:
  FIREBASE_SERVICE_ACCOUNT  service-account JSON (GitHub secret)
  DRY_RUN=1                 detect + print, never send, never write state
"""
import json
import os
import re
import sys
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


def send_fcm(title, body, url):
    if DRY_RUN:
        print(f"[dry-run] would send: {title} | {body} | {url}")
        return
    import requests
    from google.oauth2 import service_account
    import google.auth.transport.requests

    info = json.loads(os.environ["FIREBASE_SERVICE_ACCOUNT"])
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/firebase.messaging"])
    creds.refresh(google.auth.transport.requests.Request())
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


def main():
    first_run = not STATE_PATH.exists()
    state = {"lastVideoId": None, "articles": []}
    if not first_run:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))

    vid, vtitle = latest_video()
    routes = article_routes()
    print(f"latest video: {vid} {vtitle!r}; articles in sitemap: {len(routes)}")

    if first_run:
        state = {"lastVideoId": vid, "articles": routes}
        print("first run: state seeded, nothing sent")
    else:
        if vid and vid != state.get("lastVideoId"):
            send_fcm("নতুন ভিডিও এসেছে 🎬", vtitle,
                     f"https://www.youtube.com/watch?v={vid}")
            state["lastVideoId"] = vid
        known = set(state.get("articles", []))
        for route in routes:
            if route not in known:
                send_fcm("নতুন আর্টিকেল এসেছে 📖", page_title(route),
                         SITE + route)
                known.add(route)
        state["articles"] = sorted(known)

    if DRY_RUN:
        print("[dry-run] state not written")
    else:
        STATE_PATH.write_text(
            json.dumps(state, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
