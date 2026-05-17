import sqlite3
import uuid
import hashlib
import json
import os
from datetime import datetime, timedelta
from typing import Optional, Dict, Tuple, List
import logging

logger = logging.getLogger(__name__)

USER_DB = "users.db"
SESSION_EXPIRY_HOURS = 24 * 7 

TIER_LIMITS = {
    "free": {
        "name": "Free",
        "max_tasks_per_day": 5,
        "max_tokens": 2,
        "color": "#94a3b8"
    },
    "bro": {
        "name": "Bro",
        "max_tasks_per_day": 50,
        "max_tokens": 20,
        "color": "#3b82f6"
    },
    "vip": {
        "name": "VIP",
        "max_tasks_per_day": 500,
        "max_tokens": 100,
        "color": "#a855f7"
    },
    "enterprise": {
        "name": "Enterprise",
        "max_tasks_per_day": 9999,
        "max_tokens": 9999,
        "color": "#f59e0b"
    }
}


def hash_password(password: str) -> str:
    salt = os.getenv("PASSWORD_SALT", "minato_voice_hang_2025")
    return hashlib.sha256(f"{salt}{password}".encode()).hexdigest()


class UserManager:
    def __init__(self, db_file: str = USER_DB):
        self.db_file = db_file
        self.init_db()

    def init_db(self):
        conn = sqlite3.connect(self.db_file)
        c = conn.cursor()

        c.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                api_key TEXT,
                tier TEXT DEFAULT 'free',
                tasks_today INTEGER DEFAULT 0,
                task_reset_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_login TIMESTAMP,
                notes TEXT
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP NOT NULL,
                ip_address TEXT,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        ''')

        conn.commit()
        conn.close()

        os.makedirs("user_tokens", exist_ok=True)
        os.makedirs("logs", exist_ok=True)
        logger.info("User database initialized")

    def _log_session(self, user_id: str, username: str, session_token: str, created_at: str, expires_at: str, ip_address: str = None):
        try:
            user_folder = os.path.join("user_tokens", user_id)
            os.makedirs(user_folder, exist_ok=True)
            session_log_file = os.path.join(user_folder, "sessions.jsonl")
            log_entry = {
                "token": session_token,
                "username": username,
                "user_id": user_id,
                "created_at": created_at,
                "expires_at": expires_at,
                "ip_address": ip_address
            }
            with open(session_log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")
            logger.info(f"Session logged: {username} ({user_id})")
        except Exception as e:
            logger.error(f"_log_session error: {e}")

    def register(self, username: str, password: str) -> Tuple[bool, str, Optional[Dict]]:
        username = username.strip().lower()
        if len(username) < 3:
            return False, "Tên đăng nhập phải có ít nhất 3 ký tự", None
        if len(username) > 30:
            return False, "Tên đăng nhập tối đa 30 ký tự", None
        if not username.replace("_", "").replace(".", "").isalnum():
            return False, "Tên đăng nhập chỉ được dùng chữ, số, _ và .", None
        if len(password) < 6:
            return False, "Mật khẩu phải có ít nhất 6 ký tự", None

        user_id = str(uuid.uuid4())
        password_hash = hash_password(password)

        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('''
                INSERT INTO users (id, username, password_hash, task_reset_at)
                VALUES (?, ?, ?, ?)
            ''', (user_id, username, password_hash, datetime.now().isoformat()))
            conn.commit()
            conn.close()

            user_folder = os.path.join("user_tokens", user_id)
            os.makedirs(user_folder, exist_ok=True)

            logger.info(f"New user registered: {username} ({user_id})")
            user_data = {
                "id": user_id,
                "username": username,
                "tier": "free",
                "tasks_today": 0
            }
            return True, "Đăng ký thành công", user_data

        except sqlite3.IntegrityError:
            return False, "Tên đăng nhập đã tồn tại", None
        except Exception as e:
            logger.error(f"Register error: {e}")
            return False, "Lỗi hệ thống", None

    def login(self, username: str, password: str, ip_address: str = None) -> Tuple[bool, str, Optional[str]]:
        username = username.strip().lower()
        password_hash = hash_password(password)
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT id, username, tier FROM users WHERE username = ? AND password_hash = ?',
                      (username, password_hash))
            row = c.fetchone()
            if not row:
                conn.close()
                return False, "Sai tên đăng nhập hoặc mật khẩu", None

            user_id, uname, tier = row

            session_token = str(uuid.uuid4()) + str(uuid.uuid4()).replace("-", "")
            expires_at = datetime.now() + timedelta(hours=SESSION_EXPIRY_HOURS)

            c.execute('''
                INSERT INTO sessions (token, user_id, expires_at, ip_address)
                VALUES (?, ?, ?, ?)
            ''', (session_token, user_id, expires_at.isoformat(), ip_address))

            c.execute('UPDATE users SET last_login = ? WHERE id = ?',
                      (datetime.now().isoformat(), user_id))

            conn.commit()
            conn.close()

            self._log_session(user_id, uname, session_token, datetime.now().isoformat(), expires_at.isoformat(), ip_address)

            logger.info(f"User logged in: {uname}")
            return True, "Đăng nhập thành công", session_token

        except Exception as e:
            logger.error(f"Login error: {e}")
            return False, "Lỗi hệ thống", None

    def verify_session(self, session_token: str) -> Optional[Dict]:
        if not session_token:
            return None
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('''
                SELECT s.user_id, s.expires_at, u.username, u.tier, u.api_key,
                       u.tasks_today, u.task_reset_at, u.created_at
                FROM sessions s
                JOIN users u ON s.user_id = u.id
                WHERE s.token = ?
            ''', (session_token,))
            row = c.fetchone()
            conn.close()

            if not row:
                return None

            user_id, expires_at_str, username, tier, api_key, tasks_today, task_reset_at, created_at = row

            expires_at = datetime.fromisoformat(expires_at_str)
            if datetime.now() > expires_at:
                return None

            return {
                "id": user_id,
                "username": username,
                "tier": tier,
                "api_key": api_key,
                "tasks_today": tasks_today,
                "task_reset_at": task_reset_at,
                "created_at": created_at
            }
        except Exception as e:
            logger.error(f"Session verify error: {e}")
            return None

    def logout(self, session_token: str):
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('DELETE FROM sessions WHERE token = ?', (session_token,))
            conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"Logout error: {e}")

    def link_api_key(self, user_id: str, api_key: str) -> Tuple[bool, str]:
        from key_manager import key_manager, PACKAGES
        valid, key_data = key_manager.validate_key(api_key)
        if not valid:
            return False, key_data.get("error", "API key không hợp lệ")

        package = key_data.get("package", "basic")
        tier_map = {
            "basic": "bro",
            "bro": "bro",
            "vip": "vip",
            "enterprise": "enterprise"
        }
        tier = tier_map.get(package, "bro")

        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('UPDATE users SET api_key = ?, tier = ? WHERE id = ?',
                      (api_key, tier, user_id))
            conn.commit()
            conn.close()
            return True, f"Đã nâng cấp lên tier {tier.upper()}"
        except Exception as e:
            logger.error(f"Link key error: {e}")
            return False, "Lỗi hệ thống"

    def get_tier_limits(self, tier: str) -> Dict:
        return TIER_LIMITS.get(tier, TIER_LIMITS["free"])

    def check_and_increment_task(self, user_id: str, tier: str) -> Tuple[bool, str]:
        limits = self.get_tier_limits(tier)
        max_tasks = limits["max_tasks_per_day"]

        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT tasks_today, task_reset_at FROM users WHERE id = ?', (user_id,))
            row = c.fetchone()
            if not row:
                conn.close()
                return False, "User không tồn tại"

            tasks_today, task_reset_at_str = row
            now = datetime.now()

            if task_reset_at_str:
                reset_at = datetime.fromisoformat(task_reset_at_str)
                if now.date() > reset_at.date():
                    tasks_today = 0
                    c.execute('UPDATE users SET tasks_today = 0, task_reset_at = ? WHERE id = ?',
                              (now.isoformat(), user_id))

            if tasks_today >= max_tasks:
                conn.close()
                return False, f"Đã đạt giới hạn {max_tasks} tasks/ngày (Tier {tier.upper()})"

            c.execute('UPDATE users SET tasks_today = tasks_today + 1 WHERE id = ?', (user_id,))
            conn.commit()
            conn.close()
            return True, "OK"

        except Exception as e:
            logger.error(f"Task limit check error: {e}")
            return False, "System error checking task limit"

    def get_user_token_count(self, user_id: str) -> int:
        try:
            conn = sqlite3.connect("tokens.db")
            c = conn.cursor()
            c.execute('SELECT COUNT(*) FROM tokens WHERE owner_user_id = ?', (user_id,))
            count = c.fetchone()[0]
            conn.close()
            return count
        except Exception as e:
            logger.error(f"Count tokens error: {e}")
            return 0

    def get_user_stats(self, user_id: str, tier: str) -> Dict:
        limits = self.get_tier_limits(tier)
        token_count = self.get_user_token_count(user_id)
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT tasks_today, task_reset_at FROM users WHERE id = ?', (user_id,))
            row = c.fetchone()
            conn.close()
            tasks_today = 0
            if row:
                tasks_today_raw, reset_at_str = row
                if reset_at_str:
                    reset_at = datetime.fromisoformat(reset_at_str)
                    if datetime.now().date() <= reset_at.date():
                        tasks_today = tasks_today_raw
            return {
                "tasks_today": tasks_today,
                "max_tasks": limits["max_tasks_per_day"],
                "token_count": token_count,
                "max_tokens": limits["max_tokens"],
                "tier": tier,
                "tier_name": limits["name"],
                "tier_color": limits["color"]
            }
        except Exception as e:
            logger.error(f"Get stats error: {e}")
            return {}

    def get_all_users(self, limit: int = 100) -> List[Dict]:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('''
                SELECT id, username, tier, api_key, tasks_today, created_at, last_login
                FROM users
                ORDER BY created_at DESC LIMIT ?
            ''', (limit,))
            rows = c.fetchall()
            conn.close()
            return [
                {
                    "id": r[0], "username": r[1], "tier": r[2],
                    "api_key": r[3], "tasks_today": r[4],
                    "created_at": r[5], "last_login": r[6]
                }
                for r in rows
            ]
        except Exception as e:
            logger.error(f"Get all users error: {e}")
            return []

    def revoke_api_key(self, user_id: str) -> tuple[bool, str]:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT api_key FROM users WHERE id = ?', (user_id,))
            row = c.fetchone()
            if not row:
                conn.close()
                return False, "User not found"
            
            c.execute("UPDATE users SET api_key = NULL, tier = 'free' WHERE id = ?", (user_id,))
            conn.commit()
            conn.close()
            logger.info(f"Revoked API Key and reset tier for user {user_id}")
            return True, "Successfully revoked API key & reset tier."
        except Exception as e:
            logger.error(f"Revoke API key error: {e}")
            return False, f"Database error: {e}"

    def delete_account(self, user_id: str) -> bool:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('DELETE FROM sessions WHERE user_id = ?', (user_id,))
            c.execute('DELETE FROM users WHERE id = ?', (user_id,))
            conn.commit()
            conn.close()
            import shutil
            folder = os.path.join("user_tokens", user_id)
            if os.path.exists(folder):
                shutil.rmtree(folder, ignore_errors=True)
            logger.info(f"Account deleted: {user_id}")
            return True
        except Exception as e:
            logger.error(f"Delete account error: {e}")
            return False

user_manager = UserManager()