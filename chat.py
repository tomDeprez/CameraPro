"""Chat and viewer counts of the live platforms, merged into one feed.

Twitch and Kick offer no read-only API for this without registering an application,
so this uses the public endpoints their own web pages use. They are undocumented:
when one changes, that platform's two functions here are what needs updating.
"""
import asyncio
import contextlib
import json
import random
import re
import ssl
from collections import deque
from urllib.parse import quote

import aiohttp

BROWSER = {"Accept": "application/json", "User-Agent": (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")}
TWITCH_WEB_CLIENT = "kimne78kx3ncx6brgo4mv6wki5h1ko"  # public id of twitch.tv's own web player
KICK_PUSHER = "wss://ws-us2.pusher.com/app/32cbd69e4b950bf97679?protocol=7&client=js&version=8.4.0"
QUICK = aiohttp.ClientTimeout(total=10)
FAILURES = (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, KeyError, TypeError)


def parse_twitch(line):
    """(user, text) of an IRC chat line, None for anything else."""
    tags = ""
    if line.startswith("@"):
        tags, _, line = line[1:].partition(" ")
    parts = line.split(" ", 3)
    if len(parts) < 4 or parts[1] != "PRIVMSG":
        return None
    named = dict(tag.partition("=")[::2] for tag in tags.split(";")).get("display-name")
    return named or parts[0][1:].split("!")[0], parts[3][1:]


assert parse_twitch("@badges=;display-name=Bob;x=1 :bob!bob@bob.tmi.twitch.tv PRIVMSG #chan :salut :) vous") == (
    "Bob", "salut :) vous")
assert parse_twitch(":bob!bob@bob.tmi.twitch.tv PRIVMSG #chan :yo") == ("bob", "yo")
assert parse_twitch(":tmi.twitch.tv 001 justinfan1 :Welcome, GLHF!") is None


def twitch_event(line):
    """(kind, name, detail) of an IRC line announcing a subscription, a gift, a raid or a cheer; else None.

    Follows are not announced in Twitch's chat: they need a signed-in connection this does not have.
    """
    if not line.startswith("@"):
        return None
    tags, _, rest = line[1:].partition(" ")
    parts = rest.split(" ", 3)
    tag = dict(item.partition("=")[::2] for item in tags.split(";"))
    name = tag.get("display-name") or tag.get("login") or "?"
    if len(parts) > 1 and parts[1] == "PRIVMSG" and tag.get("bits", "").isdigit():
        return "bits", name, f"{tag['bits']} bits"
    if len(parts) < 2 or parts[1] != "USERNOTICE":
        return None
    kind = tag.get("msg-id")
    if kind in ("sub", "resub"):
        months = tag.get("msg-param-cumulative-months", "")
        return "sub", name, f"{months} mois" if months.isdigit() and int(months) > 1 else ""
    if kind in ("submysterygift", "anonsubmysterygift"):
        return "gift", name, f"{tag.get('msg-param-mass-gift-count', '?')} abonnements"
    # each gift of a batch is also announced on its own: the batch's line above already covers them
    if kind in ("subgift", "anonsubgift") and "msg-param-community-gift-id" not in tag:
        return "gift", name, f"pour {tag.get('msg-param-recipient-display-name') or 'un viewer'}"
    if kind == "raid":
        return "raid", tag.get("msg-param-displayName") or name, f"{tag.get('msg-param-viewerCount', '?')} viewers"
    return None


_host = ":tmi.twitch.tv USERNOTICE #chan"
assert twitch_event(f"@display-name=Bob;msg-id=resub;msg-param-cumulative-months=3 {_host} :gg") == ("sub", "Bob", "3 mois")
assert twitch_event(f"@display-name=Bob;msg-id=sub;msg-param-cumulative-months=1 {_host}") == ("sub", "Bob", "")
assert twitch_event(f"@login=ann;msg-id=submysterygift;msg-param-mass-gift-count=5 {_host}") == ("gift", "ann", "5 abonnements")
assert twitch_event(f"@login=ann;msg-id=subgift;msg-param-community-gift-id=9;msg-param-recipient-display-name=Zed {_host}") is None
assert twitch_event(f"@login=ann;msg-id=subgift;msg-param-recipient-display-name=Zed {_host}") == ("gift", "ann", "pour Zed")
assert twitch_event(f"@msg-id=raid;msg-param-displayName=Raider;msg-param-viewerCount=42 {_host}") == ("raid", "Raider", "42 viewers")
assert twitch_event("@bits=100;display-name=Bob :bob!bob@bob.tmi.twitch.tv PRIVMSG #chan :cheer100") == ("bits", "Bob", "100 bits")
assert twitch_event("@display-name=Bob :bob!bob@bob.tmi.twitch.tv PRIVMSG #chan :salut") is None


async def twitch_listen(chat, session, channel):
    async with session.ws_connect("wss://irc-ws.chat.twitch.tv:443", heartbeat=30) as ws:
        # "justinfan" + digits is Twitch's anonymous, read-only login
        for line in ("CAP REQ :twitch.tv/tags", f"NICK justinfan{random.randint(10000, 99999)}", f"JOIN #{channel}"):
            await ws.send_str(line)
        async for message in ws:
            if message.type != aiohttp.WSMsgType.TEXT:
                continue
            for line in message.data.split("\r\n"):
                if line.startswith("PING"):
                    await ws.send_str("PONG :tmi.twitch.tv")
                elif parsed := parse_twitch(line):
                    chat.add("Twitch", *parsed)
                if event := twitch_event(line):
                    chat.event("Twitch", *event)


async def twitch_viewers(session, channel):
    query = {"query": "query($login:String!){user(login:$login){stream{viewersCount}}}",
             "variables": {"login": channel}}
    async with session.post("https://gql.twitch.tv/gql", json=query, timeout=QUICK,
                            headers={"Client-ID": TWITCH_WEB_CLIENT}) as response:
        stream = ((await response.json())["data"]["user"] or {}).get("stream")
    return stream["viewersCount"] if stream else None


async def kick_channel(session, channel):
    async with session.get(f"https://kick.com/api/v2/channels/{quote(channel)}", headers=BROWSER,
                           timeout=QUICK) as response:
        response.raise_for_status()
        return await response.json()


async def kick_listen(chat, session, channel):
    info = await kick_channel(session, channel)
    room, followers = info["chatroom"]["id"], None
    async with session.ws_connect(KICK_PUSHER, heartbeat=30) as ws:
        for name in (f"chatrooms.{room}.v2", f"channel.{info['id']}"):  # the chat, and the channel's own events
            await ws.send_json({"event": "pusher:subscribe", "data": {"auth": "", "channel": name}})
        async for message in ws:
            if message.type != aiohttp.WSMsgType.TEXT:
                continue
            event = json.loads(message.data)
            name = str(event.get("event", ""))
            data = json.loads(event["data"]) if isinstance(event.get("data"), str) else {}
            if name == "pusher:ping":
                await ws.send_json({"event": "pusher:pong", "data": {}})
            elif name.endswith("ChatMessageEvent"):
                text = re.sub(r"\[emote:\d+:([^\]]*)\]", r"\1", data["content"])  # emotes by name
                chat.add("Kick", data["sender"]["username"], text)
            # shortcut: the four events below are named from Kick's web page and were never seen
            # live here; if alerts stay silent on Kick, log `name` and correct them.
            elif name.endswith("SubscriptionEvent"):
                months = data.get("months")
                chat.event("Kick", "sub", data.get("username", "?"), f"{months} mois" if months and months > 1 else "")
            elif name.endswith("GiftedSubscriptionsEvent"):
                chat.event("Kick", "gift", data.get("gifter_username", "?"),
                           f"{len(data.get('gifted_usernames', []))} abonnements")
            elif name.endswith("StreamHostEvent"):
                chat.event("Kick", "raid", data.get("host_username", "?"), f"{data.get('number_viewers', '?')} viewers")
            elif name.endswith("FollowersUpdated"):  # Kick only says how many followers there are now
                count = data.get("followersCount")
                if isinstance(count, int) and followers is not None and count > followers:
                    chat.event("Kick", "follow", "Nouveau follower", f"{count} au total")
                followers = count if isinstance(count, int) else followers


async def kick_viewers(session, channel):
    live = (await kick_channel(session, channel)).get("livestream")
    return live["viewer_count"] if live else None


_tiktok_viewers = {}  # channel -> viewers of its live, told by TikTok on the same connection as the chat


async def tiktok_listen(chat, session, channel):
    """Chat, follows, gifts and subscriptions of a TikTok live, read with the TikTokLive library.

    Unofficial: the library reads a live's public chat from the user name alone, without
    signing in. Its connection is signed by a third-party service (Euler Stream), which
    receives that name and limits how often a free user may connect.
    """
    client = None
    try:
        from TikTokLive import TikTokLiveClient
        from TikTokLive.events import CommentEvent, FollowEvent, GiftEvent, RoomUserSeqEvent, SubNotifyEvent

        # Windows' own certificates, like the rest of the program: the library's bundled list
        # does not know the certificate of a company or antivirus proxy.
        client = TikTokLiveClient(unique_id=channel, web_kwargs={"httpx_kwargs": {"verify": ssl.create_default_context()}})

        def name(event):
            return getattr(event.user, "nickname", "") or getattr(event.user, "unique_id", "") or "?"

        @client.on(CommentEvent)
        async def comment(event):
            chat.add("TikTok", name(event), event.comment)

        @client.on(FollowEvent)
        async def follow(event):
            chat.event("TikTok", "follow", name(event))

        @client.on(SubNotifyEvent)
        async def subscription(event):
            chat.event("TikTok", "sub", name(event), f"{event.sub_month} mois" if (event.sub_month or 0) > 1 else "")

        @client.on(GiftEvent)
        async def gift(event):
            if not event.streaking:  # a combo is announced once, when it ends, with its count
                chat.event("TikTok", "present", name(event),
                           f"{event.repeat_count or 1} × {getattr(event.gift, 'name', '') or 'cadeau'}")

        @client.on(RoomUserSeqEvent)
        async def audience(event):
            _tiktok_viewers[channel] = event.total

        await (await client.start())  # start() gives the task that ends with the live or the connection
    except asyncio.CancelledError:
        raise
    except Exception:  # the library's errors are not all documented: offline, unknown name, quota, network
        await asyncio.sleep(55)  # with the caller's own pause: one try a minute, to spare the signing service's quota
    finally:
        _tiktok_viewers.pop(channel, None)
        if client:
            with contextlib.suppress(Exception):
                await client.disconnect()


async def tiktok_viewers(session, channel):
    return _tiktok_viewers.get(channel)


# name -> (chat listener, viewer counter, allowed channel names)
PLATFORMS = {
    "Twitch": (twitch_listen, twitch_viewers, r"[a-z0-9_]{1,25}"),
    "Kick": (kick_listen, kick_viewers, r"[a-z0-9_-]{1,40}"),
    "TikTok": (tiktok_listen, tiktok_viewers, r"[a-z0-9_.]{2,24}"),
}


class Chat:
    def __init__(self):
        self.messages, self.count, self.sources, self.session = deque(maxlen=500), 0, {}, None
        self.on_event = None  # on_event(platform, kind, name, detail): a subscription, a gift, a raid...

    def event(self, platform, kind, name, detail=""):
        if self.on_event:
            self.on_event(platform, kind, name, detail)

    def add(self, platform, user, text):
        self.count += 1
        self.messages.append({"n": self.count, "platform": platform, "user": user, "text": text})

    def since(self, after):
        return [message for message in self.messages if message["n"] > after]

    def summary(self):
        return [{"name": source["name"], "platform": source["platform"], "viewers": source["viewers"],
                 "note": source["note"]} for source in self.sources.values()]

    def follow(self, confs):
        """Match the running connectors to the lives: one per live that has a channel name.

        Each conf needs "id", "name", "platform" and "channel"; several lives may be on one platform.
        """
        if self.session is None:
            self.session = aiohttp.ClientSession()
        wanted = {conf["id"]: conf for conf in confs}
        for key in list(self.sources):
            conf, current = wanted.get(key), self.sources[key]
            if conf and (current["channel"], current["platform"]) == (conf.get("channel", ""), conf["platform"]):
                current["name"] = conf["name"]  # only renamed: the connection stays
                del wanted[key]
            else:
                for task in current["tasks"]:
                    task.cancel()
                del self.sources[key]
        for key, conf in wanted.items():
            channel, platform = conf.get("channel", ""), conf["platform"]
            if not channel:
                continue
            source = self.sources[key] = {"name": conf["name"], "platform": platform, "channel": channel,
                                          "viewers": None, "note": "connexion…", "tasks": []}
            if platform not in PLATFORMS:
                source["note"] = "chat non disponible pour cette plateforme"
            elif not re.fullmatch(PLATFORMS[platform][2], channel):
                source["note"] = "nom de chaîne invalide"
            else:
                listen, viewers, _ = PLATFORMS[platform]
                source["tasks"] = [asyncio.create_task(self._listen(source, listen)),
                                   asyncio.create_task(self._count(source, viewers))]

    async def _listen(self, source, listen):
        while True:
            try:
                await listen(self, self.session, source["channel"])
            except FAILURES:
                pass
            await asyncio.sleep(5)  # connection lost or refused: try again

    async def _count(self, source, viewers):
        while True:
            try:
                source["viewers"] = await viewers(self.session, source["channel"])
                source["note"] = "spectateurs" if source["viewers"] is not None else "hors ligne"
            except FAILURES:
                source["viewers"], source["note"] = None, "plateforme injoignable"
            await asyncio.sleep(30)
