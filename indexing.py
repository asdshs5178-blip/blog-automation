"""구글 색인 요청 (Indexing API). 1순위: 블로그 소유자 계정의 OAuth 토큰(INDEXING_REFRESH_TOKEN 또는 BLOGGER_REFRESH_TOKEN), 2순위: 서비스 계정 키."""
import os
import json
import time
import base64

import requests

API = "https://indexing.googleapis.com/v3/urlNotifications:publish"


def _oauth_token():
    cid = os.environ.get("BLOGGER_CLIENT_ID", "")
    secret = os.environ.get("BLOGGER_CLIENT_SECRET", "")
    refresh = os.environ.get("INDEXING_REFRESH_TOKEN", "") or os.environ.get("BLOGGER_REFRESH_TOKEN", "")
    if not (cid and secret and refresh):
        return None, "OAuth 정보 없음"
    tok = requests.post("https://oauth2.googleapis.com/token", data={"client_id": cid, "client_secret": secret, "refresh_token": refresh, "grant_type": "refresh_token"}, timeout=30).json()
    if "access_token" not in tok:
        return None, "OAuth 토큰 오류: " + json.dumps(tok)[:120]
    if "indexing" not in tok.get("scope", ""):
        return None, "OAuth 토큰에 색인 권한(indexing scope) 없음"
    return tok["access_token"], ""


def _sa_token():
    sa_json = os.environ.get("GOOGLE_INDEXING_SA", "")
    if not sa_json:
        return None, "서비스 계정 키 없음"
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    sa = json.loads(sa_json)
    now = int(time.time())

    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).rstrip(b"=").decode()

    claim = {"iss": sa["client_email"], "scope": "https://www.googleapis.com/auth/indexing", "aud": "https://oauth2.googleapis.com/token", "iat": now, "exp": now + 3600}
    signing = (b64({"alg": "RS256", "typ": "JWT"}) + "." + b64(claim)).encode()
    key = serialization.load_pem_private_key(sa["private_key"].encode(), password=None)
    sig = key.sign(signing, padding.PKCS1v15(), hashes.SHA256())
    jwt = signing.decode() + "." + base64.urlsafe_b64encode(sig).rstrip(b"=").decode()
    tok = requests.post("https://oauth2.googleapis.com/token", data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt}, timeout=30).json()
    if "access_token" not in tok:
        return None, "서비스 계정 토큰 오류: " + json.dumps(tok)[:120]
    return tok["access_token"], ""


def request_index(url):
    """색인 요청을 보내고 한국어 결과 문장을 돌려준다."""
    notes = []
    for name, getter in (("소유자 계정", _oauth_token), ("서비스 계정", _sa_token)):
        try:
            token, why = getter()
        except Exception as e:
            token, why = None, str(e)[:120]
        if not token:
            notes.append(name + ": " + why)
            continue
        try:
            r = requests.post(API, headers={"Authorization": "Bearer " + token}, json={"url": url, "type": "URL_UPDATED"}, timeout=30)
        except Exception as e:
            notes.append(name + ": 요청 오류 " + str(e)[:100])
            continue
        if r.status_code == 200:
            return "구글 색인 요청 보냄 (" + name + ")"
        try:
            msg = r.json().get("error", {}).get("message", "")[:120]
        except Exception:
            msg = r.text[:120]
        notes.append(name + ": 실패 " + str(r.status_code) + " " + msg)
    return "색인 요청 못 함 — " + " / ".join(notes)


def ping_sitemap(blog_url):
    try:
        requests.get("https://www.google.com/ping", params={"sitemap": blog_url + "/sitemap.xml"}, timeout=20)
    except Exception:
        pass
