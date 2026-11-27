"""Chat and viewer counts of the live platforms, merged into one feed.

Twitch and Kick offer no read-only API for this without registering an application,
so this uses the public endpoints their own web pages use. They are undocumented:
when one changes, that platform's two functions here are what needs updating.
"""
import asyncio
import json
import random
import re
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
    room = (await kick_channel(session, channel))["chatroom"]["id"]
    async with session.ws_connect(KICK_PUSHER, heartbeat=30) as ws:
        await ws.send_json({"event": "pusher:subscribe", "data": {"auth": "", "channel": f"chatrooms.{room}.v2"}})
        async for message in ws:
            if message.type != aiohttp.WSMsgType.TEXT:
                continue
            event = json.loads(message.data)
            if event.get("event") == "pusher:ping":
                await ws.send_json({"event": "pusher:pong", "data": {}})
            elif str(event.get("event", "")).endswith("ChatMessageEvent"):
                data = json.loads(event["data"])
                text = re.sub(r"\[emote:\d+:([^\]]*)\]", r"\1", data["content"])  # emotes by name
                chat.add("Kick", data["sender"]["username"], text)


async def kick_viewers(session, channel):
    live = (await kick_channel(session, channel)).get("livestream")
    return live["viewer_count"] if live else None


# name -> (chat listener, viewer counter, allowed channel names)
PLATFORMS = {
    "Twitch": (twitch_listen, twitch_viewers, r"[a-z0-9_]{1,25}"),
    "Kick": (kick_listen, kick_viewers, r"[a-z0-9_-]{1,40}"),
}


class Chat:
    def __init__(self):
        self.messages, self.count, self.sources, self.session = deque(maxlen=500), 0, {}, None

    def add(self, platform, user, text):
        self.count += 1
        self.messages.append({"n": self.count, "platform": platform, "user": user, "text": text})

    def since(self, after):
        return [message for message in self.messages if message["n"] > after]

    def summary(self):
        return [{"name": name, "viewers": source["viewers"], "note": source["note"]}
                for name, source in self.sources.items()]

    def follow(self, confs):
        """Match the running connectors to the channel names set on the streams."""
        if self.session is None:
            self.session = aiohttp.ClientSession()
        for conf in confs:
            name, channel = conf["name"], conf.get("channel", "")
            current = self.sources.get(name)
            if current and current["channel"] == channel:
                continue
            if current:
                for task in current["tasks"]:
                    task.cancel()
                del self.sources[name]
            if not channel:
                continue
            source = self.sources[name] = {"channel": channel, "viewers": None, "note": "connexion…", "tasks": []}
            if name not in PLATFORMS:
                source["note"] = "chat pas encore branché"
            elif not re.fullmatch(PLATFORMS[name][2], channel):
                source["note"] = "nom de chaîne invalide"
            else:
                listen, viewers, _ = PLATFORMS[name]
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
