import asyncio
import json
import logging
import threading
from datetime import datetime
from typing import Optional, Dict, Any, Tuple

import aiohttp
import websockets

logger = logging.getLogger(__name__)

GATEWAY_URL = "wss://gateway.discord.gg/?v=9&encoding=json"
REST_CHANNEL_URL = "https://discord.com/api/v9/channels/{channel_id}"
REST_USER_URL = "https://discord.com/api/v9/users/@me"

DEFAULT_PROPERTIES = {
    "$os": "linux",
    "$browser": "chrome",
    "$device": "desktop"
}

_session: Optional[aiohttp.ClientSession] = None

async def get_session() -> aiohttp.ClientSession:
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession()
    return _session

class VoiceHangService:
    def __init__(self, token: str, channel_id: str, mute: bool = True, deaf: bool = True, stream: bool = False):
        self.token = token.strip()
        self.channel_id = str(channel_id)
        self.mute = bool(mute)
        self.deaf = bool(deaf)
        self.stream = bool(stream)
        self.guild_id: Optional[str] = None
        self.user_id: Optional[str] = None
        self.user_name: Optional[str] = None
        self.avatar_hash: Optional[str] = None
        self.ws: Optional[websockets.WebSocketClientProtocol] = None
        self.heartbeat_task: Optional[asyncio.Task] = None
        self.should_reconnect = True
        self.is_running = False
        self.reconnect_delay = 1.0
        self.consecutive_errors = 0
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.thread: Optional[threading.Thread] = None
        self.created_at = datetime.now()

    def _log_prefix(self) -> str:
        name = self.user_name or f"Token:{self.token[:10]}..."
        return f"[{name}]"

    async def _fetch_user_info(self) -> Tuple[Optional[str], Optional[str]]:
        if self.user_id:
            return self.user_id, self.user_name
        headers = {"Authorization": self.token}
        try:
            session = await get_session()
            async with session.get(REST_USER_URL, headers=headers, timeout=10) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    self.user_id = data.get("id")
                    self.user_name = data.get("username", "Unknown")
                    self.avatar_hash = data.get("avatar")
                    logger.info(f"{self._log_prefix()} Identity verified: {self.user_name} ({self.user_id})")
                    return self.user_id, self.user_name
        except Exception as e:
            logger.error(f"{self._log_prefix()} Error fetching user info: {e}")
        return None, None

    async def _fetch_guild_id(self) -> Optional[str]:
        if self.guild_id:
            return self.guild_id
        headers = {"Authorization": self.token}
        try:
            session = await get_session()
            async with session.get(
                REST_CHANNEL_URL.format(channel_id=self.channel_id),
                headers=headers,
                timeout=10
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    self.guild_id = data.get("guild_id")
                    return self.guild_id
        except Exception as e:
            logger.error(f"{self._log_prefix()} Error fetching guild_id: {e}")
        return None

    async def _safe_send(self, payload: Any):
        if self.ws is None or self.ws.closed:
            raise RuntimeError("WebSocket is not connected")
        data = json.dumps(payload) if isinstance(payload, (dict, list)) else payload
        try:
            await self.ws.send(data)
        except Exception as e:
            logger.error(f"{self._log_prefix()} Send failure: {e}")
            raise

    async def _heartbeat_loop(self, interval_ms: float):
        interval = interval_ms / 1000.0
        try:
            await asyncio.sleep(interval * 0.1)
            while self.is_running and self.ws and not self.ws.closed:
                try:
                    await self._safe_send({"op": 1, "d": None})
                except Exception:
                    break
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error(f"{self._log_prefix()} Heartbeat loop exception: {e}")

    async def _join_voice(self):
        if not self.guild_id:
            self.guild_id = await self._fetch_guild_id()
            if not self.guild_id:
                return
        payload = {
            "op": 4,
            "d": {
                "guild_id": self.guild_id,
                "channel_id": self.channel_id,
                "self_mute": self.mute,
                "self_deaf": self.deaf,
                "self_video": self.stream,
                "self_stream": self.stream,
            },
        }
        await self._safe_send(payload)

    async def _handle_gateway_payload(self, data: Dict[str, Any]):
        op = data.get("op")
        t = data.get("t")
        d = data.get("d")
        if op == 10:
            interval = d.get("heartbeat_interval", 41250)
            if self.heartbeat_task:
                self.heartbeat_task.cancel()
            self.heartbeat_task = asyncio.create_task(self._heartbeat_loop(interval))
            await self._safe_send({
                "op": 2,
                "d": {
                    "token": self.token,
                    "properties": DEFAULT_PROPERTIES,
                    "presence": {"status": "online", "afk": False, "activities": []},
                    "intents": 641
                }
            })
        elif op == 0 and t == "READY":
            self.reconnect_delay = 1.0
            self.consecutive_errors = 0
            await self._fetch_user_info()
            await self._join_voice()
        elif op == 7:
            raise websockets.exceptions.ConnectionClosed(1001, "Server Reconnect Request")
        elif op == 9:
            await asyncio.sleep(5)
            raise websockets.exceptions.ConnectionClosed(4000, "Invalid Session")

    async def _listen(self):
        if not self.ws:
            return
        try:
            async for msg in self.ws:
                if not self.is_running:
                    break
                try:
                    data = json.loads(msg)
                    await self._handle_gateway_payload(data)
                except json.JSONDecodeError:
                    continue
                except websockets.exceptions.ConnectionClosed:
                    raise
                except Exception as e:
                    logger.debug(f"{self._log_prefix()} Event handling error: {e}")
        except websockets.exceptions.ConnectionClosed:
            raise

    async def _run_loop(self):
        self.is_running = True
        while self.should_reconnect and self.is_running:
            try:
                if not self.guild_id:
                    await self._fetch_guild_id()
                async with websockets.connect(
                    GATEWAY_URL, 
                    ping_interval=None, 
                    close_timeout=5,
                    max_size=None
                ) as ws:
                    self.ws = ws
                    await self._listen()
            except Exception as e:
                if not self.should_reconnect or not self.is_running:
                    break
                self.consecutive_errors += 1
                await asyncio.sleep(min(self.reconnect_delay * (1 + self.consecutive_errors * 0.1), 60))
                self.reconnect_delay = min(self.reconnect_delay * 1.5, 60.0)
        await self._shutdown()

    async def _shutdown(self):
        self.is_running = False
        if self.heartbeat_task:
            self.heartbeat_task.cancel()
            self.heartbeat_task = None
        if self.ws and not self.ws.closed:
            try:
                await self.ws.close()
            except Exception:
                pass
            finally:
                self.ws = None

    def start(self):
        if self.is_running:
            return
        self.should_reconnect = True
        self.consecutive_errors = 0
        self.thread = threading.Thread(target=self._thread_entry, daemon=True)
        self.thread.start()

    def _thread_entry(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._run_loop())
        except Exception as e:
            logger.error(f"Critical thread failure: {e}")
        finally:
            try:
                pending = asyncio.all_tasks(self.loop)
                for task in pending:
                    task.cancel()
                if pending:
                    self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            except Exception:
                pass
            finally:
                self.loop.close()

    def stop(self):
        self.should_reconnect = False
        self.is_running = False
        if self.loop and self.loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(self._shutdown(), self.loop)
                self.loop.call_later(0.5, self.loop.stop)
            except Exception:
                pass
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2)
            self.thread = None

    def get_status(self) -> dict:
        uptime = (datetime.now() - self.created_at).total_seconds()
        avatar_url = None
        if self.user_id and self.avatar_hash:
            avatar_url = f"https://cdn.discordapp.com/avatars/{self.user_id}/{self.avatar_hash}.png"
        return {
            "is_running": self.is_running,
            "user_id": self.user_id,
            "user_name": self.user_name,
            "avatar_url": avatar_url,
            "channel_id": self.channel_id,
            "guild_id": self.guild_id,
            "mute": self.mute,
            "deaf": self.deaf,
            "stream": self.stream,
            "uptime_seconds": int(uptime),
            "errors": self.consecutive_errors,
        }