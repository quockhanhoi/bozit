import json
import os
import sqlite3
import discord
from discord.ext import commands
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple
import aiohttp
import asyncio
import logging
from logging.handlers import RotatingFileHandler

log_dir = "logs"
os.makedirs(log_dir, exist_ok=True)

logger = logging.getLogger("TokenManager")
logger.setLevel(logging.DEBUG)

handler = RotatingFileHandler(
    os.path.join(log_dir, "token_manager.log"),
    maxBytes=10*1024*1024,
    backupCount=5
)
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
handler.setFormatter(formatter)
logger.addHandler(handler)

class TokenManager:
    def __init__(self, db_path: str = "tokens.db"):
        self.db_path = db_path
        self._http_session: Optional[aiohttp.ClientSession] = None
        self.init_db()

    def set_http_session(self, session: aiohttp.ClientSession):
        """Accept a shared aiohttp session created at app startup."""
        self._http_session = session

    def init_db(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS tokens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token TEXT UNIQUE NOT NULL,
                user_id TEXT,
                user_name TEXT,
                global_name TEXT,
                avatar_hash TEXT,
                bio TEXT,
                status TEXT DEFAULT 'pending',
                presence_status TEXT DEFAULT 'online',
                last_check TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                note TEXT,
                owner_user_id TEXT
            )
        """)
        for col_def in [
            "ALTER TABLE tokens ADD COLUMN global_name TEXT",
            "ALTER TABLE tokens ADD COLUMN bio TEXT",
            "ALTER TABLE tokens ADD COLUMN owner_user_id TEXT",
            "ALTER TABLE tokens ADD COLUMN presence_status TEXT DEFAULT 'online'",
        ]:
            try:
                cursor.execute(col_def)
            except sqlite3.OperationalError:
                pass
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS task_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token TEXT,
                user_id TEXT,
                action TEXT,
                session_id TEXT,
                channel_id TEXT,
                ip_address TEXT,
                status TEXT,
                details TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS session_activity (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                token TEXT,
                user_id TEXT,
                ip_address TEXT,
                channel_id TEXT,
                action TEXT,
                uptime_seconds INTEGER,
                errors INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()
        conn.close()

    def add_tokens(self, tokens: List[str], owner_user_id: str = None) -> Dict:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        added = 0
        duplicate = 0
        for token in tokens:
            token = token.strip()
            if not token:
                continue
            try:
                cursor.execute(
                    "INSERT INTO tokens (token, status, owner_user_id) VALUES (?, ?, ?)",
                    (token, "pending", owner_user_id)
                )
                added += 1
                logger.info(f"Token added: {token[:20]}...")
            except sqlite3.IntegrityError:
                duplicate += 1
        conn.commit()
        conn.close()
        return {"added": added, "duplicate": duplicate}

    def add_tokens_for_user(self, user_id: str, tokens: List[str], max_tokens: int) -> Dict:
        current_count = self.get_user_token_count(user_id)
        remaining = max_tokens - current_count
        if remaining <= 0:
            return {"added": 0, "duplicate": 0, "error": f"Đã đạt giới hạn {max_tokens} tokens", "limit_reached": True}

        tokens_to_add = tokens[:remaining]
        result = self.add_tokens(tokens_to_add, owner_user_id=user_id)
        result["limit_reached"] = (current_count + result["added"]) >= max_tokens
        result["skipped"] = len(tokens) - len(tokens_to_add)
        return result

    def get_user_token_count(self, user_id: str) -> int:
        try:
            conn = sqlite3.connect(self.db_path)
            c = conn.cursor()
            c.execute('SELECT COUNT(*) FROM tokens WHERE owner_user_id = ?', (user_id,))
            count = c.fetchone()[0]
            conn.close()
            return count
        except Exception:
            return 0

    def get_tokens_by_user(self, user_id: str, limit: int = 100) -> List[Dict]:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, token, user_id, user_name, global_name, avatar_hash, bio, status, presence_status, last_check
            FROM tokens
            WHERE owner_user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (user_id, limit))
        rows = cursor.fetchall()
        conn.close()
        return [
            {
                "id": row[0],
                "token": row[1],
                "user_id": row[2],
                "user_name": row[3],
                "global_name": row[4],
                "avatar_url": row[5],
                "bio": row[6],
                "status": row[7],
                "presence_status": row[8],
                "last_check": row[9] or "Never"
            }
            for row in rows
        ]

    async def validate_and_refresh_token(self, token_id: int) -> Tuple[bool, Optional[Dict]]:
        try:
            conn = sqlite3.connect(self.db_path)
            c = conn.cursor()
            c.execute('SELECT token FROM tokens WHERE id = ?', (token_id,))
            row = c.fetchone()
            conn.close()
            if not row:
                return False, None
            return await self.validate_token(row[0])
        except Exception as e:
            logger.error(f"Refresh token error: {e}")
            return False, None

    async def validate_token(self, token: str) -> Tuple[bool, Optional[Dict]]:
        token = token.strip()
        url = "https://discord.com/api/v9/users/@me"
        headers = {
            "Authorization": token,
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        # Reuse shared session if available, else create a short-lived one
        session = self._http_session
        _owned = session is None
        if _owned:
            session = aiohttp.ClientSession()
        try:
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    user_info = {
                        "user_id": str(data.get("id")),
                        "user_name": data.get("username"),
                        "global_name": data.get("global_name") or data.get("display_name"),
                        "avatar_url": f"https://cdn.discordapp.com/avatars/{data['id']}/{data['avatar']}.png" if data.get('avatar') else None,
                        "bio": data.get("bio"),
                        "status": "live"
                    }
                    conn = sqlite3.connect(self.db_path)
                    cursor = conn.cursor()
                    cursor.execute("""
                        UPDATE tokens 
                        SET user_id = ?, user_name = ?, global_name = ?, avatar_hash = ?, bio = ?, status = ?, last_check = CURRENT_TIMESTAMP
                        WHERE token = ?
                    """, (user_info["user_id"], user_info["user_name"], user_info["global_name"], user_info["avatar_url"], user_info["bio"], "live", token))
                    conn.commit()
                    conn.close()
                    logger.info(f"Token LIVE: {user_info['user_name']} ({user_info['user_id']})")
                    return True, user_info
                elif resp.status in [401, 403]:
                    conn = sqlite3.connect(self.db_path)
                    cursor = conn.cursor()
                    cursor.execute("UPDATE tokens SET status = ?, last_check = CURRENT_TIMESTAMP WHERE token = ?", ("dead", token))
                    conn.commit()
                    conn.close()
                    logger.warning(f"Token DEAD: {token[:20]}... (Status {resp.status})")
                    return False, None
                else:
                    logger.error(f"Validation error for {token[:20]}: HTTP {resp.status}")
                    return False, None
        except Exception as e:
            logger.error(f"Validation exception: {e}")
            return False, None
        finally:
            if _owned:
                await session.close()

    async def validate_tokens_batch(self, limit: int = None) -> Dict:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        if limit:
            cursor.execute("SELECT token FROM tokens WHERE status = 'pending' LIMIT ?", (limit,))
        else:
            cursor.execute("SELECT token FROM tokens WHERE status = 'pending'")
        tokens = [row[0] for row in cursor.fetchall()]
        conn.close()
        if not tokens:
            return {"total": 0, "live": 0, "dead": 0}

        live = 0
        dead = 0
        for i in range(0, len(tokens), 20):
            batch = tokens[i:i+20]
            results = await asyncio.gather(*[self.validate_token(t) for t in batch], return_exceptions=True)
            for result in results:
                if isinstance(result, tuple) and result[0]:
                    live += 1
                else:
                    dead += 1
            if i + 20 < len(tokens):
                await asyncio.sleep(0.5)
        logger.info(f"Batch validation: {live} live, {dead} dead")
        return {"total": len(tokens), "live": live, "dead": dead}

    def get_tokens(self, status: str = None, limit: int = 100) -> List[Dict]:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        if status:
            cursor.execute("""
                SELECT id, token, user_id, user_name, global_name, avatar_hash, bio, status, last_check 
                FROM tokens 
                WHERE status = ? 
                ORDER BY last_check DESC
                LIMIT ?
            """, (status, limit))
        else:
            cursor.execute("""
                SELECT id, token, user_id, user_name, global_name, avatar_hash, bio, status, last_check 
                FROM tokens 
                ORDER BY created_at DESC
                LIMIT ?
            """, (limit,))
        rows = cursor.fetchall()
        conn.close()
        return [
            {
                "id": row[0],
                "token": row[1],
                "user_id": row[2],
                "user_name": row[3],
                "global_name": row[4],
                "avatar_url": row[5],
                "bio": row[6],
                "status": row[7],
                "last_check": row[8] or "Never"
            }
            for row in rows
        ]

    def delete_tokens_by_user(self, user_id: str, token_id: int) -> bool:
        try:
            conn = sqlite3.connect(self.db_path)
            c = conn.cursor()
            c.execute('DELETE FROM tokens WHERE id = ? AND owner_user_id = ?', (token_id, user_id))
            deleted = c.rowcount
            conn.commit()
            conn.close()
            return deleted > 0
        except Exception as e:
            logger.error(f"Delete token error: {e}")
            return False

    def delete_all_tokens_by_owner(self, user_id: str) -> int:
        try:
            conn = sqlite3.connect(self.db_path)
            c = conn.cursor()
            c.execute('DELETE FROM tokens WHERE owner_user_id = ?', (user_id,))
            deleted = c.rowcount
            conn.commit()
            conn.close()
            logger.info(f"Deleted {deleted} tokens for user {user_id}")
            return deleted
        except Exception as e:
            logger.error(f"Delete all tokens error: {e}")
            return 0

    def get_stats(self) -> Dict:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM tokens")
        total = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM tokens WHERE status = 'live'")
        live = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM tokens WHERE status = 'dead'")
        dead = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM tokens WHERE status = 'pending'")
        pending = cursor.fetchone()[0]
        conn.close()
        return {
            "total": total,
            "live": live,
            "dead": dead,
            "pending": pending,
            "live_percentage": round((live / total * 100) if total > 0 else 0, 1)
        }

    def log_task_activity(self, token: str, user_id: str, action: str, session_id: str, 
                         channel_id: str, ip_address: str, status: str, details: str = ""):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO task_logs (token, user_id, action, session_id, channel_id, ip_address, status, details)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (token[:20] if token else "unknown", user_id, action, session_id, channel_id, ip_address, status, details))
        conn.commit()
        conn.close()
        uid = str(user_id) if user_id else "N/A"
        cid = str(channel_id) if channel_id else "N/A"
        ip = str(ip_address) if ip_address else "unknown"
        log_msg = f"Task: {session_id[:4]} | {action.upper():7} | User: {uid:15} | Channel: {cid:15} | IP: {ip:15} | {status}"
        logger.info(log_msg)

    def get_activity_log(self, limit: int = 100, hours: int = 24) -> List[Dict]:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cutoff = datetime.now() - timedelta(hours=hours)
        cursor.execute("""
            SELECT token, user_id, action, session_id, channel_id, ip_address, status, details, created_at
            FROM task_logs
            WHERE created_at > ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (cutoff, limit))
        rows = cursor.fetchall()
        conn.close()
        return [
            {
                "token": row[0],
                "user_id": row[1],
                "action": row[2],
                "session_id": row[3],
                "channel_id": row[4],
                "ip_address": row[5],
                "status": row[6],
                "details": row[7],
                "created_at": row[8]
            }
            for row in rows
        ]

    def get_ip_stats(self) -> Dict:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT ip_address, COUNT(*) as count, COUNT(DISTINCT user_id) as users
            FROM task_logs
            WHERE created_at > datetime('now', '-24 hours')
            GROUP BY ip_address
            ORDER BY count DESC
        """)
        rows = cursor.fetchall()
        conn.close()
        return [
            {
                "ip_address": row[0],
                "sessions": row[1],
                "users": row[2]
            }
            for row in rows
        ]

    def cleanup_old_logs(self, days: int = 30):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cutoff = datetime.now() - timedelta(days=days)
        cursor.execute("DELETE FROM task_logs WHERE created_at < ?", (cutoff,))
        deleted = cursor.rowcount
        conn.commit()
        conn.close()
        logger.info(f"Cleaned {deleted} old log entries")
        return deleted

    def delete_token(self, token_id: int):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM tokens WHERE id = ?", (token_id,))
        conn.commit()
        conn.close()
        logger.info(f"Token deleted: ID {token_id}")

    def export_logs_to_file(self, filepath: str = "export_logs.json"):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT token, user_id, action, session_id, channel_id, ip_address, status, details, created_at
            FROM task_logs
            ORDER BY created_at DESC
        """)
        rows = cursor.fetchall()
        conn.close()
        data = [
            {
                "token": row[0],
                "user_id": row[1],
                "action": row[2],
                "session_id": row[3],
                "channel_id": row[4],
                "ip_address": row[5],
                "status": row[6],
                "details": row[7],
                "created_at": row[8]
            }
            for row in rows
        ]
        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2)
        logger.info(f"Logs exported: {filepath}")
        return len(data)

token_manager = TokenManager()