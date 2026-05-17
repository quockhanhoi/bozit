import sqlite3
import re
import requests
import random
import logging
import os
import uuid
from typing import Optional, List, Dict, Tuple
from datetime import datetime

logger = logging.getLogger(__name__)

USER_AGENTS = [
    "Mozilla/5.0 (Linux; Android 11; RMX2185) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.6167.140 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 12; Redmi Note 11) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.6099.129 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; Pixel 6a) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.6261.68 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 10; Redmi Note 8) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/108.0.0.0 Mobile Safari/537.36 Via/4.8.2",
    "Mozilla/5.0 (Linux; Android 11; V2109) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/112.0.5615.138 Mobile Safari/537.36 Via/4.9.0",
]


class FBManager:
    def __init__(self, db_file: str = "users.db"):
        self.db_file = db_file
        self.init_db()

    def init_db(self):
        conn = sqlite3.connect(self.db_file)
        c = conn.cursor()

        c.execute('''
            CREATE TABLE IF NOT EXISTS fb_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_user_id TEXT NOT NULL,
                cookie TEXT NOT NULL,
                uid TEXT NOT NULL,
                name TEXT,
                avatar_url TEXT,
                status TEXT DEFAULT 'live',
                last_check TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS fb_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_user_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                original_name TEXT NOT NULL,
                file_path TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS fb_cookie_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_user_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                file_path TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        try:
            c.execute("SELECT filename FROM fb_cookie_batches LIMIT 1")
        except sqlite3.OperationalError:
            try:
                c.execute("ALTER TABLE fb_cookie_batches ADD COLUMN filename TEXT DEFAULT 'batch.txt'")
                logger.info("Added filename column to fb_cookie_batches")
            except Exception as e:
                logger.warning(f"Could not add filename column: {e}")

        try:
            c.execute("SELECT avatar_url FROM fb_accounts LIMIT 1")
        except sqlite3.OperationalError:
            try:
                c.execute("ALTER TABLE fb_accounts ADD COLUMN avatar_url TEXT")
                logger.info("Added avatar_url column to fb_accounts")
            except Exception as e:
                logger.warning(f"Could not add avatar_url column: {e}")

        conn.commit()
        conn.close()

        os.makedirs("user_data/fb_files", exist_ok=True)
        os.makedirs("user_data/fb_cookies", exist_ok=True)

    def extract_uid(self, cookie: str) -> Optional[str]:
        m = re.search(r"c_user=(\d+)", cookie)
        return m.group(1) if m else None

    def _get_info_via_api(self, uid: str) -> dict:
        fb_avatar = f"https://graph.facebook.com/{uid}/picture?height=720&width=720&access_token=6628568379|c1e620fa708a1d5696fb991c1bde5662"
        result = {'name': None, 'avatar_url': fb_avatar}
        try:
            import serpapi
            client = serpapi.Client(api_key="9ff48a2c3d1e6ce8126d308175f007bc38847a24ce94b3ae66c445d11d7b228d")
            results = client.search({
                "engine": "facebook_profile",
                "profile_id": uid
            })
            profile = results.get("profile_results", {})
            result['name'] = profile.get("name")
            pic = profile.get("profile_picture")
            if pic and isinstance(pic, str):
                result['avatar_url'] = pic
        except Exception as e:
            logger.warning(f"serpapi get_fb_entity_info failed for {uid}: {e}")
        if not result.get('name') or result.get('name') in ('', 'Unknown'):
            try:
                import requests
                r = requests.get(f"https://graph.facebook.com/{uid}?access_token=6628568379|c1e620fa708a1d5696fb991c1bde5662", timeout=5)
                if r.status_code == 200:
                    data = r.json()
                    name = data.get("name")
                    if name:
                        result['name'] = name
            except Exception as e:
                logger.warning(f"graph api name fetch failed for {uid}: {e}")
        return result

    def _get_name_via_api(self, uid: str) -> Optional[str]:
        return self._get_info_via_api(uid)['name']

    def check_live(self, cookie: str) -> Tuple[bool, Optional[str], Optional[str]]:
        import concurrent.futures

        uid = self.extract_uid(cookie)
        req_headers = {
            "Cookie": cookie,
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
            "Upgrade-Insecure-Requests": "1",
        }

        def _check_mbasic():
            try:
                return requests.get(
                    "https://mbasic.facebook.com/profile.php",
                    headers=req_headers, timeout=10
                )
            except Exception as e:
                logger.warning(f"mbasic request failed: {e}")
                return None

        def _get_info():
            if uid:
                return self._get_info_via_api(uid)
            return {'name': None, 'avatar_url': None}
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                f_mbasic = ex.submit(_check_mbasic)
                f_info   = ex.submit(_get_info)
                res  = f_mbasic.result(timeout=12)
                info = f_info.result(timeout=12)
        except Exception as e:
            logger.warning(f"check_live parallel error: {e}")
            return False, None, None

        if res is None:
            return False, None, None

        text = res.text
        if any(k in text for k in ["login_form", "checkpoint", "xc_message"]):
            return False, None, None
        if 'name="fb_dtsg"' not in text and '"token":"' not in text:
            return False, None, None

        name_m = re.search(r"<title>(.*?)</title>", text)
        scraped_name = name_m.group(1).strip() if name_m else ""

        api_name   = info.get('name')
        avatar_url = info.get('avatar_url') or (
            f"https://graph.facebook.com/{uid}/picture?height=720&width=720&access_token=6628568379|c1e620fa708a1d5696fb991c1bde5662" if uid else None
        )

        BAD_NAMES = {"Facebook", "Messenger", "Unknown", "Error", "Lỗi", ""}
        final_name = api_name if api_name and api_name not in BAD_NAMES else None
        if not final_name:
            final_name = scraped_name if scraped_name not in BAD_NAMES else (uid or "Unknown")

        return True, final_name, avatar_url

    def add_account(self, owner_user_id: str, cookie: str) -> Tuple[bool, str]:
        uid = self.extract_uid(cookie)
        if not uid:
            return False, "Cookie không hợp lệ (thiếu c_user)"

        is_live, name, avatar_url = self.check_live(cookie)
        if not is_live:
            return False, "Cookie đã hết hạn hoặc bị checkpoint"

        if not avatar_url:
            avatar_url = f"https://graph.facebook.com/{uid}/picture?height=720&width=720&access_token=6628568379|c1e620fa708a1d5696fb991c1bde5662"

        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute(
                "SELECT id FROM fb_accounts WHERE owner_user_id = ? AND uid = ?",
                (owner_user_id, uid),
            )
            row = c.fetchone()
            if row:
                c.execute(
                    "UPDATE fb_accounts SET cookie=?, name=?, avatar_url=?, status='live', last_check=CURRENT_TIMESTAMP WHERE id=?",
                    (cookie, name, avatar_url, row[0]),
                )
            else:
                c.execute(
                    "INSERT INTO fb_accounts (owner_user_id, cookie, uid, name, avatar_url) VALUES (?,?,?,?,?)",
                    (owner_user_id, cookie, uid, name, avatar_url),
                )
            conn.commit()
            conn.close()
            return True, "Đã thêm tài khoản thành công"
        except Exception as e:
            logger.error(f"add_account DB error: {e}")
            return False, f"Lỗi Database: {e}"

    def update_status_by_cookie(self, owner_user_id: str, cookie: str, status: str) -> bool:
        uid = self.extract_uid(cookie)
        if not uid:
            return False
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute(
                "UPDATE fb_accounts SET status = ?, last_check = CURRENT_TIMESTAMP WHERE owner_user_id = ? AND uid = ?",
                (status, owner_user_id, uid)
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.error(f"update_status_by_cookie error: {e}")
            return False

    def refresh_account_info(self, owner_user_id: str) -> int:
        import concurrent.futures
        BAD_NAMES = ('', 'Unknown', 'Error', 'Lỗi', 'Facebook', 'Messenger', None)
        updated = 0
        try:
            conn = sqlite3.connect(self.db_file)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute(
                """SELECT id, uid FROM fb_accounts
                   WHERE owner_user_id = ?
                   AND (
                       name IS NULL OR name = '' OR name = 'Unknown' OR name = 'Error'
                       OR name = 'Lỗi' OR name = 'Facebook' OR name = 'Messenger'
                       OR avatar_url IS NULL OR avatar_url = ''
                   )""",
                (owner_user_id,)
            )
            rows = c.fetchall()
            conn.close()

            if not rows:
                return 0

            def fetch_and_update(row_data):
                acc_id, uid = row_data

                info = self._get_info_via_api(uid)
                name = info.get('name') or uid
                avatar_url = info.get('avatar_url') or f"https://graph.facebook.com/{uid}/picture?height=720&width=720&access_token=6628568379|c1e620fa708a1d5696fb991c1bde5662"
                try:
                    conn2 = sqlite3.connect(self.db_file)
                    c2 = conn2.cursor()
                    c2.execute(
                        "UPDATE fb_accounts SET name=?, avatar_url=? WHERE id=?",
                        (name, avatar_url, acc_id)
                    )
                    conn2.commit()
                    conn2.close()
                    return 1
                except Exception as e:
                    logger.warning(f"refresh update failed for id={acc_id}: {e}")
                    return 0

            with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(rows), 10)) as ex:
                futures = [ex.submit(fetch_and_update, (row['id'], row['uid'])) for row in rows]
                updated = sum(f.result() for f in concurrent.futures.as_completed(futures))

        except Exception as e:
            logger.error(f"refresh_account_info error: {e}")
        return updated

    def get_accounts(self, owner_user_id: str) -> List[Dict]:
        try:
            conn = sqlite3.connect(self.db_file)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute(
                "SELECT * FROM fb_accounts WHERE owner_user_id = ? ORDER BY created_at DESC",
                (owner_user_id,),
            )
            rows = c.fetchall()
            conn.close()

            result = []
            for row in rows:
                d = dict(row)
                uid = d["uid"]
                if not d.get("avatar_url"):
                    d["avatar_url"] = f"https://graph.facebook.com/{uid}/picture?height=720&width=720&access_token=6628568379|c1e620fa708a1d5696fb991c1bde5662"
                result.append(d)
            return result
        except Exception as e:
            logger.error(f"get_accounts error: {e}")
            return []

    def delete_account(self, owner_user_id: str, account_id: int) -> bool:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute(
                "DELETE FROM fb_accounts WHERE id=? AND owner_user_id=?",
                (account_id, owner_user_id),
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.error(f"delete_account error: {e}")
            return False
    def get_user_files(self, owner_user_id: str) -> List[Dict]:
        try:
            conn = sqlite3.connect(self.db_file)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute(
                "SELECT * FROM fb_files WHERE owner_user_id=? ORDER BY created_at DESC",
                (owner_user_id,),
            )
            rows = c.fetchall()
            conn.close()
            return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"get_user_files error: {e}")
            return []

    def add_file(self, owner_user_id: str, original_name: str, content: str) -> Tuple[bool, str]:
        files = self.get_user_files(owner_user_id)
        if len(files) >= 50:
            return False, "Đã đạt giới hạn 50 file. Xoá bớt file cũ trước khi upload thêm."

        user_dir = os.path.join("user_data", "fb_files", owner_user_id)
        os.makedirs(user_dir, exist_ok=True)
        safe_name = f"{uuid.uuid4().hex}.txt"
        file_path = os.path.join(user_dir, safe_name)

        try:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(content)

            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute(
                "INSERT INTO fb_files (owner_user_id, filename, original_name, file_path) VALUES (?,?,?,?)",
                (owner_user_id, safe_name, original_name, file_path),
            )
            conn.commit()
            conn.close()
            return True, "Upload file thành công"
        except Exception as e:
            logger.error(f"add_file error: {e}")
            return False, f"Lỗi lưu file: {e}"

    def delete_file(self, owner_user_id: str, file_id: int) -> bool:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute(
                "SELECT file_path FROM fb_files WHERE id=? AND owner_user_id=?",
                (file_id, owner_user_id),
            )
            row = c.fetchone()
            if row:
                fp = row[0]
                if os.path.exists(fp):
                    os.remove(fp)
                c.execute(
                    "DELETE FROM fb_files WHERE id=? AND owner_user_id=?",
                    (file_id, owner_user_id),
                )
                conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.error(f"delete_file error: {e}")
            return False
    def get_cookie_batches(self, owner_user_id: str) -> List[Dict]:
        try:
            conn = sqlite3.connect(self.db_file)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute(
                "SELECT id, filename, file_path, created_at FROM fb_cookie_batches WHERE owner_user_id=? ORDER BY created_at DESC",
                (owner_user_id,),
            )
            rows = c.fetchall()
            conn.close()
            return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"get_cookie_batches error: {e}")
            return []

    def add_cookie_batch(self, owner_user_id: str, filename: str, content: str) -> Tuple[bool, str, Optional[int]]:
        try:
            user_dir = os.path.join("user_data", "fb_cookies", owner_user_id)
            os.makedirs(user_dir, exist_ok=True)
            safe_name = f"{uuid.uuid4().hex}.txt"
            file_path = os.path.join(user_dir, safe_name)
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(content)
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute(
                "INSERT INTO fb_cookie_batches (owner_user_id, filename, file_path) VALUES (?,?,?)",
                (owner_user_id, filename, file_path),
            )
            batch_id = c.lastrowid
            conn.commit()
            conn.close()
            return True, "Cookie batch uploaded successfully", batch_id
        except Exception as e:
            logger.error(f"add_cookie_batch error: {e}")
            return False, f"Error uploading batch: {e}", None

    def delete_cookie_batch(self, owner_user_id: str, batch_id: int) -> bool:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute(
                "SELECT file_path FROM fb_cookie_batches WHERE id=? AND owner_user_id=?",
                (batch_id, owner_user_id),
            )
            row = c.fetchone()
            if row:
                file_path = row[0]
                if os.path.exists(file_path):
                    os.remove(file_path)
                c.execute(
                    "DELETE FROM fb_cookie_batches WHERE id=? AND owner_user_id=?",
                    (batch_id, owner_user_id),
                )
                conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.error(f"delete_cookie_batch error: {e}")
            return False