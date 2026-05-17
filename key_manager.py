import sqlite3
import uuid
import json
import hashlib
import hmac
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
import logging

logger = logging.getLogger(__name__)

KEY_SALT = "Minato_api_v1.0"
RATE_LIMIT_PER_IP = 100
IP_RATE_LIMIT_WINDOW = 60

PACKAGES = {
    "free": {
        "name": "Free",
        "max_tasks_per_day": 5,
        "max_tokens": 2,
        "price": "Miễn phí"
    },
    "basic": {
        "name": "Basic",
        "max_tasks_per_day": 20,
        "max_tokens": 10,
        "price": "Liên hệ"
    },
    "bro": {
        "name": "Bro",
        "max_tasks_per_day": 50,
        "max_tokens": 30,
        "price": "Liên hệ"
    },
    "vip": {
        "name": "VIP",
        "max_tasks_per_day": 500,
        "max_tokens": 100,
        "price": "Liên hệ"
    },
    "enterprise": {
        "name": "Enterprise",
        "max_tasks_per_day": 9999,
        "max_tokens": 9999,
        "price": "Custom"
    }
}

class KeyManager:
    def __init__(self, db_file: str = "api_keys.db"):
        self.db_file = db_file
        self.init_db()

    @staticmethod
    def hash_key(key: str) -> str:
        return key

    @staticmethod
    def mask_key(key: str) -> str:
        return key

    def check_ip_rate_limit(self, ip_address: str) -> Tuple[bool, str]:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            now = datetime.now()
            c.execute('SELECT request_count, window_start FROM ip_rate_limits WHERE ip_address = ?', (ip_address,))
            result = c.fetchone()
            if not result:
                c.execute('INSERT INTO ip_rate_limits (ip_address, request_count, window_start) VALUES (?, 1, ?)', (ip_address, now.isoformat()))
                conn.commit()
                conn.close()
                return True, "OK"
            request_count, window_start_str = result
            window_start = datetime.fromisoformat(window_start_str)
            elapsed = (now - window_start).total_seconds()
            if elapsed > IP_RATE_LIMIT_WINDOW:
                c.execute('UPDATE ip_rate_limits SET request_count = 1, window_start = ? WHERE ip_address = ?', (now.isoformat(), ip_address))
                conn.commit()
                conn.close()
                return True, "OK"
            if request_count >= RATE_LIMIT_PER_IP:
                conn.close()
                return False, f"Rate limit exceeded. Max {RATE_LIMIT_PER_IP} requests per minute"
            c.execute('UPDATE ip_rate_limits SET request_count = request_count + 1, updated_at = ? WHERE ip_address = ?', (now.isoformat(), ip_address))
            conn.commit()
            conn.close()
            return True, "OK"
        except Exception as e:
            logger.warning(f"Rate limit check error: {e}")
            return True, "OK"

    def init_db(self):
        conn = sqlite3.connect(self.db_file)
        c = conn.cursor()
        c.execute('''
            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                package TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP,
                created_by TEXT,
                status TEXT DEFAULT 'active',
                max_tasks_per_day INTEGER,
                current_tasks_today INTEGER DEFAULT 0,
                task_reset_at TIMESTAMP,
                activated_ips TEXT DEFAULT '[]',
                max_ips INTEGER DEFAULT 1,
                email TEXT,
                notes TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                max_tokens INTEGER DEFAULT 10,
                activated_by TEXT
            )
        ''')
        for col_def in [
            "ALTER TABLE api_keys ADD COLUMN max_tokens INTEGER DEFAULT 10",
            "ALTER TABLE api_keys ADD COLUMN activated_by TEXT",
        ]:
            try:
                c.execute(col_def)
            except sqlite3.OperationalError:
                pass
        c.execute('''
            CREATE TABLE IF NOT EXISTS packages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                max_tasks_per_day INTEGER NOT NULL DEFAULT 50,
                max_tokens INTEGER NOT NULL DEFAULT 10,
                max_ips INTEGER NOT NULL DEFAULT 5,
                price TEXT DEFAULT 'Liên hệ',
                description TEXT DEFAULT '',
                color TEXT DEFAULT '#7c5cff',
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        c.execute('''
            CREATE TABLE IF NOT EXISTS key_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                ip_address TEXT,
                user_agent TEXT,
                status_code INTEGER,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                details TEXT,
                FOREIGN KEY(key_id) REFERENCES api_keys(id)
            )
        ''')
        c.execute('''
            CREATE TABLE IF NOT EXISTS ip_rate_limits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip_address TEXT UNIQUE NOT NULL,
                request_count INTEGER DEFAULT 1,
                window_start TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        conn.commit()
        conn.close()
        logger.info("Key database initialized")

    def get_all_packages(self) -> Dict:
        result = dict(PACKAGES)
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT slug, name, max_tasks_per_day, max_tokens, max_ips, price, description, color FROM packages WHERE is_active = 1')
            for row in c.fetchall():
                slug, name, max_tasks, max_tokens, max_ips, price, desc, color = row
                result[slug] = {
                    "name": name,
                    "max_tasks_per_day": max_tasks,
                    "max_tokens": max_tokens,
                    "max_ips": max_ips,
                    "price": price or "Liên hệ",
                    "description": desc or "",
                    "color": color or "#7c5cff",
                    "custom": True
                }
            conn.close()
        except Exception as e:
            logger.error(f"get_all_packages error: {e}")
        return result

    def create_package(self, slug: str, name: str, max_tasks: int, max_tokens: int,
                       max_ips: int = 5, price: str = "Liên hệ",
                       description: str = "", color: str = "#7c5cff") -> Tuple[bool, str]:
        slug = slug.strip().lower().replace(" ", "_")
        if not slug or not name:
            return False, "Slug và tên không được trống"
        if slug in PACKAGES:
            return False, f"Slug '{slug}' đã tồn tại trong gói cứng"
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('''
                INSERT INTO packages (slug, name, max_tasks_per_day, max_tokens, max_ips, price, description, color)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (slug, name, max_tasks, max_tokens, max_ips, price, description, color))
            conn.commit()
            conn.close()
            return True, f"Đã tạo gói '{name}'"
        except sqlite3.IntegrityError:
            return False, f"Slug '{slug}' đã tồn tại"
        except Exception as e:
            logger.error(f"Create package error: {e}")
            return False, "Lỗi hệ thống"

    def delete_package(self, slug: str) -> Tuple[bool, str]:
        if slug in PACKAGES:
            return False, "Không thể xóa gói built-in"
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('DELETE FROM packages WHERE slug = ?', (slug,))
            conn.commit()
            conn.close()
            return True, "Đã xóa gói"
        except Exception as e:
            logger.error(f"Delete package error: {e}")
            return False, "Lỗi hệ thống"

    def list_custom_packages(self) -> List[Dict]:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT id, slug, name, max_tasks_per_day, max_tokens, max_ips, price, description, color, is_active, created_at FROM packages ORDER BY created_at DESC')
            rows = c.fetchall()
            conn.close()
            return [
                {
                    "id": r[0], "slug": r[1], "name": r[2],
                    "max_tasks_per_day": r[3], "max_tokens": r[4],
                    "max_ips": r[5], "price": r[6], "description": r[7],
                    "color": r[8], "is_active": bool(r[9]), "created_at": r[10]
                }
                for r in rows
            ]
        except Exception as e:
            logger.error(f"List packages error: {e}")
            return []

    def create_key(self, name: str, package: str, expires_days: int = 30, email: str = None, 
                   created_by: str = "admin", custom_max_tasks: int = None, 
                   custom_max_tokens: int = None, custom_max_ips: int = None, 
                   status: str = 'active') -> Tuple[bool, str, Optional[str]]:
        if package not in self.get_all_packages():
            return False, "Invalid package", None
        try:
            suffix = str(uuid.uuid4().hex)[:16]
            key = f"Minato • {suffix}"
            pkg = self.get_all_packages().get(package, PACKAGES["free"])
            expires_at = datetime.now() + timedelta(days=expires_days)
            max_tasks = custom_max_tasks if custom_max_tasks is not None else pkg["max_tasks_per_day"]
            max_tokens = custom_max_tokens if custom_max_tokens is not None else pkg.get("max_tokens", 10)
            max_ips = custom_max_ips if custom_max_ips is not None else pkg.get("max_ips", 5)
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('''
                INSERT INTO api_keys
                (key, name, package, expires_at, created_by, max_tasks_per_day,
                 max_ips, activated_ips, email, task_reset_at, max_tokens, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (key, name, package, expires_at.isoformat(), created_by,
                  max_tasks, max_ips, json.dumps([]), email,
                  datetime.now().isoformat(), max_tokens, status))
            conn.commit()
            conn.close()
            return True, f"Key '{name}' created successfully.", key
        except Exception as e:
            logger.error(f"Error creating key: {e}")
            return False, "Error creating key", None

    def get_key_by_value(self, key: str) -> Optional[Dict]:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT * FROM api_keys WHERE key = ?', (key,))
            row = c.fetchone()
            conn.close()
            if not row: return None
            data = self.row_to_dict(row)
            data["activated_ips"] = json.loads(data.get("activated_ips", "[]"))
            return data
        except Exception as e:
            logger.error(f"Get key error: {e}")
            return None

    def activate_key(self, key: str, user_id: str) -> Tuple[bool, str]:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT id, status, activated_by FROM api_keys WHERE key = ?', (key,))
            row = c.fetchone()
            if not row:
                conn.close()
                return False, "Key không tồn tại"
            key_id, status, activated_by = row
            if status == 'expired': return False, "Key đã hết hạn"
            if activated_by and activated_by != user_id:
                conn.close()
                return False, "Key này đã được dùng bởi người khác"
            c.execute('UPDATE api_keys SET status = "active", activated_by = ?, updated_at = ? WHERE id = ?',
                      (user_id, datetime.now().isoformat(), key_id))
            conn.commit()
            conn.close()
            return True, "Thành công"
        except Exception as e:
            logger.error(f"Activate key error: {e}")
            return False, "Lỗi DB"

    def revoke_key_by_user(self, user_id: str) -> bool:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('DELETE FROM api_keys WHERE activated_by = ?', (user_id,))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            logger.error(f"Revoke key error: {e}")
            return False

    def validate_key(self, key: str, ip_address: str = None) -> Tuple[bool, Dict]:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT * FROM api_keys WHERE key = ?', (key,))
            row = c.fetchone()
            if not row: return False, {"error": "Invalid API key"}
            key_data = self.row_to_dict(row)
            if key_data["status"] != "active": return False, {"error": f"Key {key_data['status']}"}
            key_data["activated_ips"] = json.loads(key_data.get("activated_ips", "[]"))
            conn.close()
            return True, key_data
        except Exception as e:
            logger.error(f"Validate key error: {e}")
            return False, {"error": "Auth failed"}

    def check_rate_limit(self, key_id: int, max_tasks: int) -> bool:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            today = datetime.now().date()
            c.execute('SELECT COUNT(*) FROM key_usage WHERE key_id = ? AND action = "task_start" AND DATE(timestamp) = ?', (key_id, today))
            count = c.fetchone()[0]
            conn.close()
            return count >= max_tasks
        except Exception as e:
            logger.error(f"Rate limit error: {e}")
            return True

    def log_usage(self, key: str, action: str, ip_address: str = None, details: str = None):
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT id FROM api_keys WHERE key = ?', (key,))
            row = c.fetchone()
            if row:
                c.execute('INSERT INTO key_usage (key_id, action, ip_address, details) VALUES (?, ?, ?, ?)', (row[0], action, ip_address, details))
                conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"Log usage error: {e}")

    def get_keys(self, limit: int = 100, status: str = None) -> List[Dict]:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            if status: c.execute('SELECT * FROM api_keys WHERE status = ? LIMIT ?', (status, limit))
            else: c.execute('SELECT * FROM api_keys LIMIT ?', (limit,))
            rows = c.fetchall()
            conn.close()
            return [self.row_to_dict(r) for r in rows]
        except Exception as e:
            logger.error(f"Get keys error: {e}")
            return []

    def delete_key(self, key_id: int) -> Tuple[bool, str]:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('DELETE FROM api_keys WHERE id = ?', (key_id,))
            conn.commit()
            conn.close()
            return True, "Key deleted"
        except Exception as e:
            return False, str(e)

    def update_key(self, key_id: int, **kwargs) -> Tuple[bool, str]:
        try:
            allowed = ['name', 'status', 'notes', 'max_tasks_per_day']
            updates = {k: v for k, v in kwargs.items() if k in allowed}
            if not updates: return False, "No fields"
            set_clause = ', '.join([f"{k} = ?" for k in updates.keys()])
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute(f'UPDATE api_keys SET {set_clause} WHERE id = ?', list(updates.values()) + [key_id])
            conn.commit()
            conn.close()
            return True, "Updated"
        except Exception as e:
            return False, str(e)

    def get_key_stats(self) -> Dict:
        try:
            conn = sqlite3.connect(self.db_file)
            c = conn.cursor()
            c.execute('SELECT COUNT(*) FROM api_keys')
            total = c.fetchone()[0]
            c.execute("SELECT package, COUNT(*) FROM api_keys GROUP BY package")
            by_package = dict(c.fetchall())
            conn.close()
            return { "total": total, "by_package": by_package, "packages": self.get_all_packages() }
        except Exception as e:
            return {}

    @staticmethod
    def row_to_dict(row) -> Dict:
        fields = ["id", "key", "name", "package", "created_at", "expires_at", "created_by", "status", 
                  "max_tasks_per_day", "current_tasks_today", "task_reset_at", "activated_ips", 
                  "max_ips", "email", "notes", "updated_at", "max_tokens", "activated_by"]
        result = {}
        for i, field in enumerate(fields):
            try: result[field] = row[i]
            except IndexError: result[field] = None
        return result

key_manager = KeyManager()