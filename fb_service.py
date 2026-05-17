
import threading
import time
import re
import requests
import json
import os
import random
import logging

from nenMqtt import MQTTThemeClient
from nhaynamebox import tenboxWithFbTools
from treosharecontactMqtt import create_share_contact_client
from nhaypoll import MessageSender, facebook, fbTools as PollFbTools
from nhaytagmqtt import FacebookMQTTClient, get_valid_mentions

from datetime import datetime
from typing import Optional, Dict, Union, List

logger = logging.getLogger(__name__)


def _parse_cookie_string(cookie_string: str) -> dict:
    try:
        return {k.strip(): v.strip() for k, v in (p.split('=', 1) for p in cookie_string.split(';') if '=' in p)}
    except Exception:
        return {}


def _fetch_fb_dtsg_and_jazoest(cookie: str) -> dict:
    headers = {
        'Cookie': cookie,
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9,vi;q=0.8',
        'Sec-Fetch-Dest': 'document',
        'Sec-Fetch-Mode': 'navigate',
        'Sec-Fetch-Site': 'none',
        'Sec-Fetch-User': '?1',
        'Upgrade-Insecure-Requests': '1',
    }

    urls = [
        'https://www.facebook.com',
        'https://mbasic.facebook.com',
        'https://m.facebook.com',
    ]

    result = {'fb_dtsg': None, 'jazoest': None, 'clientRevision': '1015919737'}

    for url in urls:
        try:
            r = requests.get(url, headers=headers, timeout=10)
            text = r.text

            if result['fb_dtsg'] is None:
                m = re.search(r'"token":"(.*?)"', text)
                if not m:
                    m = re.search(r'name="fb_dtsg" value="(.*?)"', text)
                if m:
                    result['fb_dtsg'] = m.group(1)

            if result['jazoest'] is None:
                m = re.search(r'jazoest\s*=\s*"?(\d+)"?', text)
                if m:
                    result['jazoest'] = m.group(1)

            if result['fb_dtsg'] and result['jazoest']:
                break
        except Exception:
            continue

    return result


def _set_thread_name(cookie: str, thread_id: str, new_name: str) -> dict:
    params = _fetch_fb_dtsg_and_jazoest(cookie)
    if not params.get('fb_dtsg') or not params.get('jazoest'):
        return {'success': False, 'error': 'Không lấy được fb_dtsg/jazoest (cookie die?)'}

    ts = int(time.time() * 1000)
    message_id = str(ts)

    data = {
        'client': 'mercury',
        'action_type': 'ma-type:log-message',
        'author': f"fbid:{_parse_cookie_string(cookie).get('c_user', '')}",
        'thread_id': str(thread_id),
        'timestamp': ts,
        'timestamp_relative': str(int(time.time())),
        'source': 'source:chat:web',
        'source_tags[0]': 'source:chat',
        'offline_threading_id': message_id,
        'message_id': message_id,
        'threading_id': message_id,
        'thread_fbid': str(thread_id),
        'thread_name': str(new_name),
        'log_message_type': 'log:thread-name',
        'fb_dtsg': params['fb_dtsg'],
        'jazoest': params['jazoest'],
        '__user': str(_parse_cookie_string(cookie).get('c_user', '')),
        '__a': '1',
        '__req': '1',
        '__rev': params.get('clientRevision', '1015919737'),
    }

    headers = {
        'Cookie': cookie,
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
        'Content-Type': 'application/x-www-form-urlencoded',
        'Referer': f'https://www.facebook.com/messages/t/{thread_id}',
    }

    try:
        r = requests.post('https://www.facebook.com/messaging/set_thread_name/', data=data, headers=headers, timeout=15)
        if r.status_code != 200:
            return {'success': False, 'error': f'HTTP {r.status_code}'}
        try:
            j = r.json()
            if j.get('error'):
                return {'success': False, 'error': j.get('error')}
        except Exception:
            pass
        return {'success': True}
    except Exception as e:
        return {'success': False, 'error': str(e)}


UA_KIWI = [
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.6422.113 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; Samsung Galaxy S23) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.6367.179 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 14; OnePlus 12) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.6422.76 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; Xiaomi 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.6367.171 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 14; Samsung Galaxy S24) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.6422.72 Mobile Safari/537.36",
]

UA_VIA = [
    "Mozilla/5.0 (Linux; Android 12; Redmi Note 11) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/120.0.6099.230 Mobile Safari/537.36 Via/5.3.1",
    "Mozilla/5.0 (Linux; Android 13; Samsung Galaxy A34) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/121.0.6167.164 Mobile Safari/537.36 Via/5.4.0",
    "Mozilla/5.0 (Linux; Android 14; Poco X6 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/122.0.6261.119 Mobile Safari/537.36 Via/5.5.0",
    "Mozilla/5.0 (Linux; Android 13; Vivo V29) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/121.0.6167.178 Mobile Safari/537.36 Via/5.4.2",
    "Mozilla/5.0 (Linux; Android 14; Realme GT 5) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/122.0.6261.112 Mobile Safari/537.36 Via/5.5.1",
]

USER_AGENTS = UA_KIWI + UA_VIA

class Messenger:
    def __init__(self, cookie: str):
        self.cookie = cookie
        self.user_id = self._extract_uid()
        self.user_agent = random.choice(USER_AGENTS)
        self.fb_dtsg: Optional[str] = None
        self.init_params()

    def _extract_uid(self) -> str:
        m = re.search(r"c_user=(\d+)", self.cookie)
        if not m:
            raise ValueError("Cookie không hợp lệ (thiếu c_user)")
        return m.group(1)

    def init_params(self):
        headers = {
            "Cookie": self.cookie,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
        }
        match = None
        try:
            r = requests.get("https://www.facebook.com", headers=headers, timeout=15)
            match = re.search(r'"token":"(.*?)"', r.text)

            if not match:
                r = requests.get("https://mbasic.facebook.com", headers=headers, timeout=15)
                match = re.search(r'name="fb_dtsg" value="(.*?)"', r.text)

            if not match:
                r = requests.get("https://m.facebook.com", headers=headers, timeout=15)
                match = re.search(r'name="fb_dtsg" value="(.*?)"', r.text)

        except Exception as e:
            raise ConnectionError(f"Lỗi kết nối Facebook: {e}")

        if match:
            self.fb_dtsg = match.group(1)
        else:
            raise RuntimeError("Không lấy được fb_dtsg – Cookie có thể đã die hoặc bị checkpoint")

    def gui_tn(self, recipient_id: str, message: str, max_retries: int = 3) -> dict:
        for attempt in range(max_retries):
            timestamp = int(time.time() * 1000)
            data = {
                "thread_fbid": recipient_id,
                "action_type": "ma-type:user-generated-message",
                "body": message,
                "client": "mercury",
                "author": f"fbid:{self.user_id}",
                "timestamp": timestamp,
                "source": "source:chat:web",
                "offline_threading_id": str(timestamp),
                "message_id": str(timestamp),
                "ephemeral_ttl_mode": "",
                "__user": self.user_id,
                "__a": "1",
                "__req": "1b",
                "__rev": "1015919737",
                "fb_dtsg": self.fb_dtsg,
            }
            headers = {
                "Cookie": self.cookie,
                "User-Agent": self.user_agent,
                "Accept": "*/*",
                "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "keep-alive",
                "Content-Type": "application/x-www-form-urlencoded",
                "Origin": "https://www.facebook.com",
                "Referer": f"https://www.facebook.com/messages/t/{recipient_id}",
                "Host": "www.facebook.com",
                "Sec-Fetch-Site": "same-origin",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Dest": "empty",
            }
            try:
                res = requests.post(
                    "https://www.facebook.com/messaging/send/",
                    data=data,
                    headers=headers,
                    timeout=20,
                )
                if res.status_code != 200:
                    return {"success": False, "error": f"HTTP {res.status_code}"}

                if "for (;;);" in res.text:
                    clean = res.text.replace("for (;;);", "")
                    try:
                        result = json.loads(clean)
                        if "error" in result:
                            return {
                                "success": False,
                                "error": result.get("error"),
                                "error_description": result.get("errorDescription", ""),
                            }
                        return {"success": True, "message_id": str(timestamp)}
                    except json.JSONDecodeError:
                        pass

                return {"success": True, "message_id": str(timestamp)}

            except Exception as e:
                logger.warning(f"gui_tn attempt {attempt+1} failed: {e}")
                time.sleep(2)

        return {"success": False, "error": "MAX_RETRIES", "error_description": "Hết retry"}


class FBTaskService:
    def __init__(
        self,
        user_id: str,
        idbox: str,
        cookie: Union[str, list],
        delay: int,
        mode: str,
        content: Optional[str] = None,
        file_path: Optional[str] = None,
    ):
        self.user_id = user_id
        self.idbox = idbox
        self.cookies = [cookie] if isinstance(cookie, str) else cookie
        self.delay = max(1, int(delay))
        self.mode = mode
        self.content = content
        self.file_path = file_path

        self.is_running = False
        self.should_stop = False
        self.thread: Optional[threading.Thread] = None
        self.created_at = datetime.now()
        self.messages_sent = 0
        self.last_error: Optional[str] = None
        self.main_uid = self._extract_first_uid()
        self.name_cache = {}
        self.fb_name: Optional[str] = None
    def _extract_first_uid(self) -> Optional[str]:
        if not self.cookies: return None
        m = re.search(r"c_user=(\d+)", self.cookies[0])
        return m.group(1) if m else None

    def get_user_name(self, uid: str) -> str:
        if uid in self.name_cache:
            return self.name_cache[uid]
        try:
            import serpapi
            client = serpapi.Client(api_key="9ff48a2c3d1e6ce8126d308175f007bc38847a24ce94b3ae66c445d11d7b228d")
            results = client.search({
                "engine": "facebook_profile",
                "profile_id": uid
            })
            profile = results.get("profile_results", {})
            name = profile.get("name")
            if name:
                self.name_cache[uid] = name
                if not self.fb_name:
                    self.fb_name = name
                return name
        except Exception as e:
            logger.warning(f"serpapi name fetch failed for {uid}: {e}")
        self.name_cache[uid] = f"UID:{uid}"
        return self.name_cache[uid]

    def _load_messages(self) -> list:
        if self.mode == "text":
            return [self.content] if self.content else ["..."]

        if self.mode == "treo_nen":
            return ['.']

        if self.mode == "nhay_name":
            if self.file_path and os.path.exists(self.file_path):
                try:
                    with open(self.file_path, "r", encoding="utf-8") as f:
                        lines = [l.strip() for l in f if l.strip()]
                    if lines:
                        return lines
                except Exception as e:
                    self.last_error = f"Lỗi đọc file tên: {e}"
            if self.content:
                lines = [l.strip() for l in self.content.splitlines() if l.strip()]
                if lines:
                    return lines
            return ["Nhây Name"]

        path = self.file_path
        if self.mode == "codelag" and (not path or not os.path.exists(path)):
            default_paths = ["fb/codelag.txt", "codelag.txt"]
            for dp in default_paths:
                if os.path.exists(dp):
                    path = dp
                    break

        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    lines = [l.strip() for l in f if l.strip()]
                if lines:
                    return lines
            except Exception as e:
                self.last_error = f"Lỗi đọc file: {e}"

        if self.mode == "codelag":
            return ["𝔻𝔼𝔸𝔻𝕃𝕐 ℂ𝕆𝔻𝔼𝕃𝔸𝔾 💀" * 15]

        self.last_error = "File không tồn tại"
        return ["[no content]"]

    def _run_loop(self):
        self.is_running = True
        logger.info(f"Task [{self.mode}] started: user={self.user_id} idbox={self.idbox} with {len(self.cookies)} cookies")

        if not self.cookies:
            self.last_error = "Không có cookie để chạy!"
            self.is_running = False
            return

        if self.mode == "treo_nen":
            if not self.cookies:
                self.last_error = "Không có cookie để chạy treo nền!"
                self.is_running = False
                return

            try:
                mqtt_client = MQTTThemeClient(self.cookies[0])
                mqtt_client.connect()
            except Exception as e:
                self.last_error = f"Lỗi khởi tạo treo nền: {e}"
                self.is_running = False
                return

            while not self.should_stop:
                try:
                    mqtt_client.set_theme(self.idbox)
                    self.messages_sent += 1
                    self.last_error = None
                except Exception as e:
                    self.last_error = f"Lỗi treo nền: {e}"
                    logger.warning(self.last_error)

                for _ in range(self.delay):
                    if self.should_stop:
                        break
                    time.sleep(1)

            try:
                mqtt_client.disconnect()
            except Exception:
                pass

            self.is_running = False
            logger.info(f"Task [treo_nen] stopped: sent={self.messages_sent}")
            return

        if self.mode == "nhay_name":
            if not self.cookies:
                self.last_error = "Không có cookie để chạy nhây name!"
                self.is_running = False
                return

            cookie_idx = 0
            names = self._load_messages()
            if not names:
                self.last_error = "Không có tên nào để nhây."
                self.is_running = False
                logger.info(f"Task [nhay_name] stopped: sent={self.messages_sent}")
                return

            while not self.should_stop:
                random.shuffle(names)
                for name in names:
                    if self.should_stop:
                        break
                    cookie = self.cookies[cookie_idx % len(self.cookies)]
                    result = tenboxWithFbTools(name, self.idbox, cookie)
                    if result.get("success"):
                        self.messages_sent += 1
                        self.last_error = None
                    else:
                        err = result.get("error") or "Unknown"
                        self.last_error = f"Lỗi nhây name: {err}"
                        logger.warning(self.last_error)

                    cookie_idx += 1

                    for _ in range(self.delay):
                        if self.should_stop:
                            break
                        time.sleep(1)

            self.is_running = False
            logger.info(f"Task [nhay_name] stopped: sent={self.messages_sent}")
            return
        if self.mode == "share_contact":
            if not self.cookies:
                self.last_error = "Không có cookie để chạy share_contact!"
                self.is_running = False
                return

            try:
                parts = (self.content or "").split("|", 1)
                contact_id = parts[0].strip()
                text_content = parts[1].strip() if len(parts) > 1 else ""
                if not contact_id:
                    self.last_error = "Không tìm thấy contact_id (UID cần share)!"
                    self.is_running = False
                    return

                client = create_share_contact_client(self.cookies[0])
            except Exception as e:
                self.last_error = f"Lỗi khởi tạo share_contact: {e}"
                self.is_running = False
                return

            def on_share_result(response, error):
                if error:
                    self.last_error = f"Lỗi share contact: {error}"
                    logger.warning(self.last_error)
                else:
                    self.messages_sent += 1
                    self.last_error = None

            while not self.should_stop:
                try:
                    if not client.connected:
                        client.connect()
                    client.share_contact(contact_id, self.idbox, text_content, on_share_result)
                except Exception as e:
                    self.last_error = f"Lỗi gửi contact: {e}"
                    logger.warning(self.last_error)

                for _ in range(self.delay):
                    if self.should_stop:
                        break
                    time.sleep(1)

            try:
                client.disconnect()
            except Exception:
                pass

            self.is_running = False
            logger.info(f"Task [share_contact] stopped: sent={self.messages_sent}")
            return
        if self.mode == "nhay_poll":
            if not self.cookies:
                self.last_error = "Không có cookie để chạy nhây poll!"
                self.is_running = False
                return

            options = self._load_messages()
            if not options or len(options) < 2:
                self.last_error = "Cần ít nhất 2 phương án để tạo poll."
                self.is_running = False
                return

            try:
                cookie = self.cookies[0]
                fb_api = facebook(cookie)
                if not fb_api.user_id or not fb_api.fb_dtsg:
                    self.last_error = "Lỗi khởi tạo FB API cho Poll."
                    self.is_running = False
                    return

                fb_tools_data = {
                    "FacebookID": fb_api.user_id,
                    "fb_dtsg": fb_api.fb_dtsg,
                    "clientRevision": fb_api.rev,
                    "jazoest": fb_api.jazoest,
                    "cookieFacebook": cookie
                }
                fb_tools_inst = PollFbTools(fb_tools_data)
                sender = MessageSender(fb_tools_inst, fb_api.dataFB, fb_api)

                if not sender.get_last_seq_id():
                    self.last_error = "Không lấy được sequence ID cho Poll."
                    self.is_running = False
                    return

                if not sender.connect_mqtt():
                    self.last_error = "Không thể kết nối MQTT cho Poll."
                    self.is_running = False
                    return
            except Exception as e:
                self.last_error = f"Lỗi khởi tạo nhây poll: {e}"
                self.is_running = False
                return

            while not self.should_stop:
                try:
                    title = random.choice(options)
                    available_options = [opt for opt in options if opt != title]
                    if not available_options:
                        poll_opts = [title, title]
                    else:
                        poll_opts = random.sample(available_options, min(2, len(available_options)))
                    if sender.send_poll(self.idbox, title, poll_opts):
                        self.messages_sent += 1
                        self.last_error = None
                    else:
                        self.last_error = "Lỗi gửi poll (MQTT)"
                except Exception as e:
                    self.last_error = f"Lỗi trong vòng lặp nhây poll: {e}"
                    logger.warning(self.last_error)

                for _ in range(self.delay):
                    if self.should_stop:
                        break
                    time.sleep(1)

            try:
                sender.stop()
            except Exception:
                pass

            self.is_running = False
            logger.info(f"Task [nhay_poll] stopped: sent={self.messages_sent}")
            return
        if self.mode == "nhay_tag":
            if not self.cookies:
                self.last_error = "Không có cookie để chạy nhây tag!"
                self.is_running = False
                return

            try:
                parts = (self.content or "").split("|", 1)
                uids_str = parts[0].strip()
                tag_text = parts[1].strip() if len(parts) > 1 else "Hello"
                if not uids_str:
                    self.last_error = "Không tìm thấy UID người cần tag!"
                    self.is_running = False
                    return

                uids = uids_str.split()
                client = FacebookMQTTClient(self.cookies[0])
                client.connect()
            except Exception as e:
                self.last_error = f"Lỗi khởi tạo nhây tag: {e}"
                self.is_running = False
                return

            def on_tag_result(mid_tid, error):
                if error:
                    self.last_error = f"Lỗi nhây tag: {error}"
                    logger.warning(self.last_error)
                else:
                    self.messages_sent += 1
                    self.last_error = None

            while not self.should_stop:
                try:
                    if not client.connected:
                        client.connect()
                    mentions = []
                    full_text = ""
                    mentions = []
                    for uid in uids[:5]:
                        if full_text: full_text += " "
                        offset = len(full_text)
                        tag = f"@{tag_text}"
                        full_text += tag
                        mentions.append({"id": uid, "tag": tag, "offset": offset})
                    client.send_message(
                        text=full_text,
                        mention=mentions,
                        thread_id=self.idbox,
                        callback=on_tag_result
                    )
                except Exception as e:
                    self.last_error = f"Lỗi gửi tin tag: {e}"
                    logger.warning(self.last_error)

                for _ in range(self.delay):
                    if self.should_stop:
                        break
                    time.sleep(1)

            try:
                client.disconnect()
            except Exception:
                pass

            self.is_running = False
            logger.info(f"Task [nhay_tag] stopped: sent={self.messages_sent}")
            return

        messages = self._load_messages()
        msg_idx = 0
        cookie_idx = 0
        messengers_cache = {}

        while not self.should_stop:
            if not self.cookies:
                self.last_error = "Toàn bộ cookie đã chết hoặc bị xoá."
                break
            ck = self.cookies[cookie_idx % len(self.cookies)]
            if ck not in messengers_cache:
                try:
                    messengers_cache[ck] = Messenger(ck)
                except Exception as e:
                    logger.warning(f"Init messenger failed for a cookie: {e}")
                    self.cookies.remove(ck)
                    continue
            msgr = messengers_cache[ck]
            msg = messages[msg_idx % len(messages)]
            result = msgr.gui_tn(self.idbox, msg)

            if result.get("success"):
                self.messages_sent += 1
                self.last_error = None
            else:
                err = result.get("error_description") or result.get("error", "Unknown")
                self.last_error = f"Lỗi ({self.get_user_name(msgr.user_id)}): {err}"
                logger.warning(f"Send failed: {err}")
                time.sleep(min(self.delay * 2, 60))

            msg_idx += 1
            cookie_idx += 1

            for _ in range(self.delay):
                if self.should_stop:
                    break
                time.sleep(1)

        self.is_running = False
        logger.info(f"Task [{self.mode}] stopped: sent={self.messages_sent}")

    def start(self):
        if self.is_running:
            return
        self.should_stop = False
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.should_stop = True

    def get_status(self) -> dict:
        uid_text = f"{self.main_uid} (+{len(self.cookies)-1} acc)" if len(self.cookies) > 1 else self.main_uid
        avatar_url = None
        if self.main_uid:
            avatar_url = f"https://graph.facebook.com/{self.main_uid}/picture?height=720&width=720&access_token=6628568379|c1e620fa708a1d5696fb991c1bde5662"
        display_name = self.fb_name or self.name_cache.get(self.main_uid or "") or uid_text

        uptime = int((datetime.now() - self.created_at).total_seconds())
        return {
            "is_running": self.is_running,
            "mode": self.mode,
            "idbox": self.idbox,
            "fb_uid": uid_text,
            "fb_name": display_name,
            "messages_sent": self.messages_sent,
            "last_error": self.last_error,
            "avatar_url": avatar_url,
            "uptime": uptime,
        }


class FBServiceManager:
    def __init__(self):
        self.tasks: Dict[str, FBTaskService] = {}

    def start_task(
        self,
        user_id: str,
        idbox: str,
        cookie: str,
        delay: int,
        mode: str,
        content: str = None,
        file_path: str = None,
    ):
        key = f"{user_id}_{idbox}_{mode}"
        if key in self.tasks and self.tasks[key].is_running:
            return False, "Task này cho ID Box này đang chạy rồi"

        task = FBTaskService(user_id, idbox, cookie, delay, mode, content, file_path)
        task.start()
        self.tasks[key] = task
        return True, "Đã bắt đầu task"

    def stop_task(self, user_id: str, idbox: str, mode: str) -> bool:
        key = f"{user_id}_{idbox}_{mode}"
        if key in self.tasks:
            self.tasks[key].stop()
            del self.tasks[key]
            return True
        return False

    def get_user_tasks(self, user_id: str) -> List[dict]:
        results = []
        to_clean = []
        for key, task in self.tasks.items():
            if not key.startswith(f"{user_id}_"):
                continue
            if not task.is_running and (datetime.now() - task.created_at).total_seconds() > 300:
                to_clean.append(key)
                continue
            results.append(task.get_status())

        for k in to_clean:
            del self.tasks[k]

        return results


fb_service = FBServiceManager()