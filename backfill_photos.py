"""기존 글 중 사진이 없는 글에 사진을 넣고(위키미디어 공용, 출처 표기), 색인 요청을 보낸다. GitHub Actions에서 수동 실행."""
import os
import re

import requests

from photos import add_photos
from indexing import request_index, ping_sitemap

BLOG_ID = "6291295349653158917"
BLOG_URL = "https://everydaykoreanote.blogspot.com"
NL = chr(10)

cid = os.environ.get("BLOGGER_CLIENT_ID", "")
secret = os.environ.get("BLOGGER_CLIENT_SECRET", "")
refresh = os.environ.get("BLOGGER_REFRESH_TOKEN", "")
if not (cid and secret and refresh):
    raise SystemExit("구글 연결 정보(BLOGGER_*)가 없습니다.")
tok = requests.post("https://oauth2.googleapis.com/token", data={"client_id": cid, "client_secret": secret, "refresh_token": refresh, "grant_type": "refresh_token"}, timeout=30).json()
auth = {"Authorization": "Bearer " + tok["access_token"]}
api = "https://www.googleapis.com/blogger/v3/blogs/" + BLOG_ID + "/posts"

do_index = os.environ.get("BACKFILL_INDEX", "true") == "true"
limit = int(os.environ.get("BACKFILL_LIMIT", "50"))

posts = []
token = ""
while True:
    params = {"maxResults": 50, "status": "LIVE", "fetchBodies": "true"}
    if token:
        params["pageToken"] = token
    r = requests.get(api, params=params, headers=auth, timeout=60)
    r.raise_for_status()
    data = r.json()
    posts += data.get("items", [])
    token = data.get("nextPageToken", "")
    if not token:
        break
print("발행 글", len(posts), "편", flush=True)

report = []
done = 0
for p in posts:
    if done >= limit:
        break
    title = p["title"]
    body = p.get("content", "")
    has_img = bool(re.search(r"<img\b", body, flags=re.I))
    line = "- " + title + ": "
    if has_img:
        line += "사진 있음"
    else:
        print("사진 넣기:", title, flush=True)
        new_body, n = add_photos(title, body, 3)
        if n:
            u = requests.patch(api + "/" + p["id"], headers=auth, json={"content": new_body}, timeout=60)
            line += ("사진 " + str(n) + "장 넣음") if u.status_code < 300 else ("수정 실패 " + str(u.status_code))
        else:
            line += "맞는 사진을 못 찾음"
        done += 1
    if do_index and p.get("url"):
        line += " / " + request_index(p["url"])
    print(line, flush=True)
    report.append(line)
if do_index:
    ping_sitemap(BLOG_URL)

os.makedirs("blogger", exist_ok=True)
with open("blogger/backfill-report.txt", "w", encoding="utf-8") as f:
    f.write(NL.join(report) + NL)
print("완료", flush=True)
