"""사진 찾기·넣기 공용 모듈 (위키미디어 공용, CC 라이선스만, 출처 표기)."""
import re
import html
import time
import base64

import requests
import anthropic

UA = {"User-Agent": "EverydayKoreaNotesBot/1.1 (https://everydaykoreanote.blogspot.com; personal blog, low volume) python-requests"}
client = anthropic.Anthropic()
_last = [0.0]


def _text(value):
    return " ".join(re.sub(r"<[^>]+>", " ", str(value or "")).split())


def _get(url, params=None, tries=4):
    """위키미디어 요청: 최소 1.5초 간격, 실패하면 3·6·12초 쉬고 재시도."""
    for n in range(tries):
        wait = _last[0] + 1.5 - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            r = requests.get(url, params=params, headers=UA, timeout=30)
            if r.status_code == 200:
                return r
            print("위키미디어 응답", r.status_code, "- 잠시 후 재시도", flush=True)
        except Exception as e:
            print("위키미디어 요청 오류:", str(e)[:100], flush=True)
        time.sleep(3 * (2 ** n))
    return None


def search_commons(query, limit=20):
    r = _get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": limit,
            "gsrsearch": query, "prop": "imageinfo",
            "iiprop": "url|extmetadata|size|mime", "iiurlwidth": 960,
        },
    )
    if r is None:
        return []
    try:
        pages = (r.json().get("query") or {}).get("pages") or {}
    except Exception:
        print("위키미디어 응답이 JSON이 아님:", r.text[:80].replace(chr(10), " "), flush=True)
        return []
    cands = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 99)):
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = _text((meta.get("LicenseShortName") or {}).get("value"))
        up = lic.upper()
        allowed = (up.startswith("CC BY") or up.startswith("CC0") or up.startswith("PUBLIC DOMAIN") or up.startswith("CC-BY")) and "NC" not in up and "ND" not in up
        if not allowed or info.get("mime") not in ("image/jpeg", "image/png"):
            continue
        if int(info.get("width") or 0) < 640 or int(info.get("height") or 0) < 400 or not info.get("thumburl"):
            continue
        cands.append({
            "thumb": info["thumburl"].split("?")[0], "page": info.get("descriptionurl", ""), "mime": info["mime"], "license": lic,
            "license_url": _text((meta.get("LicenseUrl") or {}).get("value")),
            "artist": _text((meta.get("Artist") or {}).get("value"))[:60] or "Unknown author",
        })
        if len(cands) == 6:
            break
    return cands


def find_photo(query, caption):
    cands = []
    words = query.replace("filetype:bitmap", "").split()
    tries = [query, " ".join(words[:3]) + " Korea", " ".join(words[:2]) + " Seoul"]
    seen = set()
    for q in tries:
        if q in seen:
            continue
        seen.add(q)
        cands = search_commons(q)
        if cands:
            break
    if not cands:
        print("사진 후보 없음:", query, flush=True)
        return None
    content = []
    kept = []
    for c in cands:
        img = _get(c["thumb"], tries=2)
        if img is None or len(img.content) > 4_500_000:
            continue
        content.append({"type": "image", "source": {"type": "base64", "media_type": c["mime"], "data": base64.b64encode(img.content).decode()}})
        kept.append(c)
    if not kept:
        return None
    content.append({"type": "text", "text": "These are candidate photos, numbered 1 to " + str(len(kept)) + " in order, for a travel blog post about Korea. Wanted: " + query + ". Caption: " + caption + ". Pick the photo that fits best. It does not have to be perfect: a related place, object or scene in Korea is fine. Only reject (answer 0) if every photo is clearly unrelated, is a scanned document, a map, a drawing, a logo, or a close-up portrait of a person's face. Answer with only the number."})
    try:
        msg = client.messages.create(model="claude-sonnet-5-5", max_tokens=50, messages=[{"role": "user", "content": content}])
        answer = "".join(b.text for b in msg.content if b.type == "text")
        digits = [ch for ch in answer if ch.isdigit()]
        pick = int(digits[-1]) if digits else 1
    except Exception as e:
        print("사진 고르기 오류:", e, flush=True)
        pick = 1
    if pick < 1 or pick > len(kept):
        print("사진 후보 " + str(len(kept)) + "장 모두 부적합 판정:", query, flush=True)
        return None
    return kept[pick - 1]


def photo_html(c, caption):
    lic = html.escape(c["license"])
    if c["license_url"].startswith("http"):
        lic = "<a href='" + html.escape(c["license_url"], quote=True) + "' rel='nofollow'>" + lic + "</a>"
    return (
        "<div class='separator' style='clear:both;text-align:center;'><a href='" + html.escape(c["page"], quote=True) + "' rel='nofollow' style='margin-left:0;margin-right:0;'>"
        + "<img src='" + html.escape(c["thumb"], quote=True) + "' alt='" + html.escape(caption, quote=True) + "' width='960' style='max-width:100%;height:auto;' /></a></div>"
        + "<p style='text-align:center;font-size:0.85em;color:#666;'>" + html.escape(caption) + " Photo: " + html.escape(c["artist"]) + ", " + lic + ", via Wikimedia Commons.</p>"
    )


def plan_photos(title, body_html, count=3):
    """글 제목과 소제목으로 사진 검색어 count개를 만든다. 반환: [(query, caption), ...]"""
    heads = re.findall(r"<h2[^>]*>(.*?)</h2>", body_html, flags=re.S)
    heads = [_text(h) for h in heads][:8]
    prompt = (
        "A travel blog post about Korea has the title: " + title + "\nSection headings: " + " / ".join(heads)
        + "\nSuggest " + str(count) + " photos from Wikimedia Commons that would illustrate this post, in order of importance (the first is the main photo). "
        "Use short, generic search terms that Wikimedia Commons is likely to have many photos for (2-4 words: a famous place, a landmark, a dish, a station, a street, a market, a festival). Avoid rare or very specific items. "
        "Answer with exactly " + str(count) + " lines, each: <search terms> | <one-sentence English caption>. No numbering, nothing else."
    )
    try:
        msg = client.messages.create(model="claude-sonnet-5-5", max_tokens=400, messages=[{"role": "user", "content": prompt}])
        text = "".join(b.text for b in msg.content if b.type == "text")
    except Exception as e:
        print("사진 계획 오류:", e, flush=True)
        text = title + " | " + title
    out = []
    for line in text.splitlines():
        if "|" in line:
            q, _, cap = line.partition("|")
            q = q.strip().lstrip("0123456789.-) ").strip()
            if q:
                out.append((q, cap.strip() or title))
    return out[:count] or [(title, title)]


def insert_photos(body_html, blocks):
    """blocks: 사진 HTML 목록. 1장은 첫 문단 뒤, 2장은 2번째 소제목 다음 문단 뒤, 3장은 4번째 소제목 다음 문단 뒤."""
    if not blocks:
        return body_html
    paras = [m.end() for m in re.finditer(r"</p>", body_html)]
    h2s = [m.start() for m in re.finditer(r"<h2", body_html)]
    spots = []
    if paras:
        spots.append(paras[0])
    for idx in (1, 3):
        if len(h2s) > idx:
            after = [p for p in paras if p > h2s[idx]]
            if after:
                spots.append(after[0])
    spots = sorted(set(spots))[:len(blocks)]
    out = body_html
    for pos, block in sorted(zip(spots, blocks), reverse=True):
        out = out[:pos] + block + out[pos:]
    return out


def add_photos(title, body_html, count=3):
    """사진이 없는 본문에 사진을 찾아 넣는다. 반환: (새 본문, 넣은 장수)"""
    blocks = []
    used = set()
    for query, caption in plan_photos(title, body_html, count):
        print("사진 찾기:", query, flush=True)
        c = find_photo(query, caption)
        if c and c["thumb"] not in used:
            used.add(c["thumb"])
            blocks.append(photo_html(c, caption))
    if not blocks:
        print("예비 검색:", title, flush=True)
        c = find_photo(" ".join(re.findall(r"[A-Za-z]+", title)[:3]) + " Korea", title)
        if c:
            blocks.append(photo_html(c, title))
    return insert_photos(body_html, blocks), len(blocks)
