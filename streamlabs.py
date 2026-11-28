"""A TikTok live opened through Streamlabs, which answers with the server and key to send it to.

Streamlabs is TikTok's partner for this: an account that has been given "TikTok LIVE access"
through Streamlabs can go live from a computer without TikTok LIVE Studio. These are the calls
Streamlabs Desktop makes; they are not documented, and were taken from the open-source
StreamLabsTikTokStreamKeyGenerator. If Streamlabs changes them, this file is what needs updating.
"""
import base64
import hashlib
import os
from urllib.parse import parse_qsl, urlencode

import aiohttp

API = "https://streamlabs.com/api/v5/slobs"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "StreamlabsDesktop/1.20.4 Chrome/122.0.6261.156 Electron/29.3.1 Safari/537.36"}
QUICK = aiohttp.ClientTimeout(total=20)


def challenge():
    """(verifier, challenge) for the sign-in: the verifier stays here, its hash goes in the sign-in page's address."""
    verifier = os.urandom(64).hex()
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def login_url(code_challenge, port):
    """Streamlabs' sign-in page; once signed in with TikTok it sends the browser to 127.0.0.1:port with a code."""
    return ("https://streamlabs.com/slobs/login?skip_splash=true&external=electron&tiktok&force_verify&origin=slobs"
            f"&port={port}&code_challenge={code_challenge}&code_flow=true")


async def token(session, verifier, code):
    """The access token for the code the sign-in page handed back. Raises ValueError if Streamlabs refuses."""
    async with session.get(f"{API}/auth/data", params={"code_verifier": verifier, "code": code},
                           headers=HEADERS, timeout=QUICK) as response:
        answer = await response.json(content_type=None)
    if not answer.get("success") or not (answer.get("data") or {}).get("oauth_token"):
        raise ValueError(str(answer)[:200])
    return answer["data"]["oauth_token"]


def push_key(key):
    """The key as TikTok's servers read it: Streamlabs now names its signature `sign` and `expire`,
    TikTok still expects `volcSecret` and `volcTime`."""
    base, _, query = key.partition("?")
    params = dict(parse_qsl(query, keep_blank_values=True))
    for theirs, tiktoks in (("sign", "volcSecret"), ("expire", "volcTime")):
        if theirs in params:
            params.setdefault(tiktoks, params[theirs])
    return base + ("?" + urlencode(params) if params else "")


assert push_key("abc?sign=S&expire=9") == "abc?sign=S&expire=9&volcSecret=S&volcTime=9"
assert push_key("abc?volcSecret=X&sign=S") == "abc?volcSecret=X&sign=S" and push_key("abc") == "abc"


async def start(session, access, title, category):
    """Opens a TikTok live. Returns (server URL, key, id to end it with); raises ValueError with Streamlabs' answer."""
    headers = {**HEADERS, "Authorization": f"Bearer {access}"}
    game = ""
    if category:  # the name typed by the user -> TikTok's id for the closest category; longer names make the API fail
        async with session.get(f"{API}/tiktok/info", params={"category": category[:25]}, headers=headers,
                               timeout=QUICK) as response:
            found = (await response.json(content_type=None)).get("categories") or []
        game = found[0].get("game_mask_id", "") if found else ""
    form = aiohttp.FormData(default_to_multipart=True)
    for name, value in (("title", title), ("device_platform", "win32"), ("category", game), ("audience_type", "0")):
        form.add_field(name, value)
    async with session.post(f"{API}/tiktok/stream/start", data=form, headers=headers, timeout=QUICK) as response:
        answer = await response.json(content_type=None)
    if not isinstance(answer, dict) or not all(answer.get(k) for k in ("rtmp", "key", "id")):
        raise ValueError(str(answer)[:300])
    return answer["rtmp"], push_key(answer["key"]), answer["id"]


async def end(session, access, live_id):
    async with session.post(f"{API}/tiktok/stream/{live_id}/end", headers={**HEADERS, "Authorization": f"Bearer {access}"},
                            timeout=QUICK) as response:
        await response.read()
