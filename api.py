import random
import string
import time
from fastapi import FastAPI, HTTPException, UploadFile, File, Request, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from pydantic import BaseModel
import uvicorn
from voice_service import VoiceHangService
from token_manager import token_manager
from key_manager import key_manager, PACKAGES
from user_manager import user_manager, TIER_LIMITS
from typing import Dict, Optional, List
import os
import asyncio
import discord
import aiohttp
from datetime import datetime, timedelta
import secrets
import hashlib
from fb_manager import FBManager
from fb_service import fb_service

fb_manager = FBManager()

from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _http_session, _cleanup_task
    connector = aiohttp.TCPConnector(limit=50, ttl_dns_cache=300)
    _http_session = aiohttp.ClientSession(connector=connector)
    token_manager.set_http_session(_http_session)
    _cleanup_task = asyncio.create_task(_periodic_cleanup())
    yield
    if _cleanup_task:
        _cleanup_task.cancel()
    if _http_session and not _http_session.closed:
        await _http_session.close()

app = FastAPI(title="Minato API", version="2.1", lifespan=lifespan)

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["Server"] = "Service"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdnjs.cloudflare.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com; "
            "font-src 'self' https://fonts.gstatic.com https://cdnjs.cloudflare.com; "
            "img-src 'self' data: https://cdn.discordapp.com https://discordapp.com https://i.pinimg.com; "
            "connect-src 'self' https://canary.discord.com; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self';"
        )
        content_type = response.headers.get("content-type", "")
        if "text/html" in content_type and "charset" not in content_type:
            response.headers["content-type"] = "text/html; charset=utf-8"
        path = request.url.path
        if path.startswith("/static/"):
            response.headers["Cache-Control"] = "public, max-age=3600, must-revalidate"
        elif path.startswith("/auth/") or path.startswith("/user/") or path.startswith("/admin/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        return response

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=1000)

ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "").split(",")
if not any(ALLOWED_ORIGINS):
    ALLOWED_ORIGINS = ["*"]  # fallback – set ALLOWED_ORIGINS env var in production

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Session-Token", "X-Admin-Token", "X-API-Key"],
)

app.mount("/static", StaticFiles(directory="static"), name="static")

ADMIN_PASSWORD = os.getenv('ADMIN_PASSWORD')
if not ADMIN_PASSWORD:
    ADMIN_PASSWORD = ''.join(random.choices(string.ascii_letters + string.digits, k=16))
    print("\n" + "="*60)
    print("Bảo Mật Admin ")
    print(f"Mật Khẩu Có Thời Hạn Là: {ADMIN_PASSWORD}")
    print("="*60 + "\n")

admin_tokens: Dict[str, dict] = {}
TOKEN_EXPIRY_HOURS = 24

# Shared aiohttp session (created on startup)
_http_session: Optional[aiohttp.ClientSession] = None

def generate_admin_token(client_ip: str) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now()
    admin_tokens[token] = {
        'created_at': now,
        'ip': client_ip,
        'expires_at': now + timedelta(hours=TOKEN_EXPIRY_HOURS)
    }
    return token

def verify_admin_token(token: str) -> bool:
    if token not in admin_tokens:
        return False
    token_data = admin_tokens[token]
    if datetime.now() > token_data['expires_at']:
        del admin_tokens[token]
        return False
    return True

def get_client_ip(req: Request) -> str:
    # Support reverse-proxy X-Forwarded-For header
    forwarded = req.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return req.client.host if req.client else "unknown"

sessions: Dict[str, VoiceHangService] = {}
session_ips: Dict[str, str] = {}
session_owners: Dict[str, str] = {}

# ─── Background cleanup tasks ──────────────────────────────────────────────
_cleanup_task: Optional[asyncio.Task] = None

async def _periodic_cleanup():
    """Clean up expired tokens / rate-limit buckets every 5 minutes."""
    while True:
        try:
            await asyncio.sleep(300)  # 5 minutes
            now = datetime.now()
            # Purge expired admin tokens
            expired_admin = [t for t, d in list(admin_tokens.items()) if now > d['expires_at']]
            for t in expired_admin:
                admin_tokens.pop(t, None)
            # Purge stale IP rate-limit entries (older than 10 min)
            cutoff = time.time() - 600
            stale_ips = [ip for ip, ts_list in list(auth_rate_limits.items())
                         if not ts_list or max(ts_list) < cutoff]
            for ip in stale_ips:
                auth_rate_limits.pop(ip, None)
        except asyncio.CancelledError:
            break
        except Exception:
            pass


def generate_session_id():
    return ''.join(random.choices(string.ascii_uppercase, k=4))


class StartRequest(BaseModel):
    token: str
    channel_id: str
    mute: bool = True
    deaf: bool = True
    stream: bool = False


class SessionResponse(BaseModel):
    session_id: str
    user_id: Optional[str]
    user_name: Optional[str]
    channel_id: str
    status: dict


class StatusResponse(BaseModel):
    sessions: Dict[str, dict]
    total: int
    total_users: int


class TokenValidateRequest(BaseModel):
    token: str


class BatchLoadRequest(BaseModel):
    tokens: List[str]
    channel_id: str
    mute: bool = True
    deaf: bool = True
    stream: bool = False


class AdminLoginRequest(BaseModel):
    password: str


class AdminLoginResponse(BaseModel):
    token: str
    message: str
    expires_in: int


class UpdateProfileRequest(BaseModel):
    token: str
    global_name: Optional[str] = None
    bio: Optional[str] = None
    custom_status: Optional[dict] = None


class UpdateStatusRequest(BaseModel):
    token: str
    status: str  


class RegisterRequest(BaseModel):
    username: str
    password: str


class LoginRequest(BaseModel):
    username: str
    password: str


class LinkKeyRequest(BaseModel):
    api_key: str


def get_user_from_session(req: Request) -> Optional[dict]:
    token = req.headers.get('X-Session-Token', '')
    if not token:
        return None
    return user_manager.verify_session(token)


def require_user(req: Request) -> dict:
    user = get_user_from_session(req)
    if not user:
        raise HTTPException(status_code=401, detail="Phải đăng nhập để sử dụng")
    return user




admin_login_rate: Dict[str, list] = {}

def check_admin_login_rate(ip: str):
    now = time.time()
    if ip not in admin_login_rate:
        admin_login_rate[ip] = []
    admin_login_rate[ip] = [t for t in admin_login_rate[ip] if now - t < 60]
    if len(admin_login_rate[ip]) >= 5:
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again in 1 minute.")
    admin_login_rate[ip].append(now)

@app.post("/admin/login")
def admin_login(request: AdminLoginRequest, req: Request) -> AdminLoginResponse:
    client_ip = get_client_ip(req)
    check_admin_login_rate(client_ip)
    if request.password != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Invalid password")
    token = generate_admin_token(client_ip)
    return AdminLoginResponse(
        token=token,
        message="Login successful",
        expires_in=TOKEN_EXPIRY_HOURS * 3600
    )


auth_rate_limits: Dict[str, list] = {}

def check_auth_rate_limit(ip: str):
    now = time.time()
    if ip not in auth_rate_limits:
        auth_rate_limits[ip] = []
    auth_rate_limits[ip] = [t for t in auth_rate_limits[ip] if now - t < 60]
    if len(auth_rate_limits[ip]) >= 10:  
        raise HTTPException(status_code=429, detail="Too many attempts. Please try again later.")
    auth_rate_limits[ip].append(now)

@app.post("/auth/register")
def auth_register(request: RegisterRequest, req: Request):
    ip = get_client_ip(req)
    check_auth_rate_limit(ip)
    ok, msg, user_data = user_manager.register(request.username, request.password)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    ok2, msg2, session_token = user_manager.login(request.username, request.password, ip)
    return {
        "message": msg,
        "session_token": session_token,
        "user": user_data
    }


@app.post("/auth/login")
def auth_login(request: LoginRequest, req: Request):
    ip = get_client_ip(req)
    check_auth_rate_limit(ip)
    ok, msg, session_token = user_manager.login(request.username, request.password, ip)
    if not ok:
        raise HTTPException(status_code=401, detail=msg)
    user = user_manager.verify_session(session_token)
    tier_limits = TIER_LIMITS.get(user["tier"], TIER_LIMITS["free"])
    return {
        "message": msg,
        "session_token": session_token,
        "user": {
            "id": user["id"],
            "username": user["username"],
            "tier": user["tier"],
            "tier_name": tier_limits["name"]
        }
    }


@app.post("/auth/logout")
def auth_logout(req: Request):
    token = req.headers.get('X-Session-Token', '')
    if token:
        user_manager.logout(token)
    return {"message": "Logged out"}


@app.get("/auth/me")
def auth_me(req: Request):
    user = require_user(req)
    stats = user_manager.get_user_stats(user["id"], user["tier"])
    return {
        "id": user["id"],
        "username": user["username"],
        "tier": user["tier"],
        "api_key": user.get("api_key"),
        "stats": stats
    }


@app.delete("/auth/me")
def delete_my_account(req: Request):
    user = require_user(req)
    token_manager.delete_all_tokens_by_owner(user["id"])
    success = user_manager.delete_account(user["id"])
    if success:
        return {"message": "Tài khoản đã được xoá vĩnh viễn"}
    raise HTTPException(status_code=500, detail="Lỗi khi xoá tài khoản")


@app.post("/auth/link-key")
def auth_link_key(request: LinkKeyRequest, req: Request):
    user = require_user(req)
    ok, msg = user_manager.link_api_key(user["id"], request.api_key)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"message": msg}


@app.get("/user/tokens")
def user_get_tokens(req: Request):
    user = require_user(req)
    tokens = token_manager.get_tokens_by_user(user["id"])
    stats = user_manager.get_user_stats(user["id"], user["tier"])
    return {"tokens": tokens, "stats": stats}


@app.post("/user/tokens/add")
async def user_add_tokens(req: Request, file: UploadFile = File(None), tokens_text: str = Form(None)):
    user = require_user(req)
    limits = TIER_LIMITS.get(user["tier"], TIER_LIMITS["free"])
    max_tokens = limits["max_tokens"]

    tokens = []
    if file:
        content = await file.read()
        tokens = [l.strip() for l in content.decode(errors='ignore').split("\n") if l.strip()]
    elif tokens_text:
        tokens = [l.strip() for l in tokens_text.split("\n") if l.strip()]

    if not tokens:
        raise HTTPException(status_code=400, detail="Không có token nào")

    from fastapi.concurrency import run_in_threadpool
    result = await run_in_threadpool(token_manager.add_tokens_for_user, user["id"], tokens, max_tokens)

    if result.get("added", 0) > 0:
        asyncio.create_task(token_manager.validate_tokens_batch(limit=result["added"]))

    return {
        "message": f"Đã thêm {result['added']} tokens",
        **result
    }


@app.delete("/user/tokens/{token_id}")
def user_delete_token(token_id: int, req: Request):
    user = require_user(req)
    ok = token_manager.delete_tokens_by_user(user["id"], token_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Token không tồn tại hoặc không thuộc về bạn")
    return {"message": "Token đã được xóa"}


@app.post("/user/tokens/{token_id}/refresh")
async def user_refresh_token(token_id: int, req: Request):
    user = require_user(req)
    tokens = token_manager.get_tokens_by_user(user["id"])
    owned = any(t["id"] == token_id for t in tokens)
    if not owned:
        raise HTTPException(status_code=403, detail="Không có quyền với token này")
    ok, info = await token_manager.validate_and_refresh_token(token_id)
    if ok and info:
        return {"message": "Cập nhập thành công", "status": "live", "info": info}
    return {"message": "Token không hợp lệ hoặc hết hạn", "status": "dead"}


@app.get("/health")
async def health():
    return {"status": "ok", "sessions": len(sessions)}


@app.post("/start")
async def start_session(request: StartRequest, req: Request) -> SessionResponse:
    try:
        user_id = None
        user = get_user_from_session(req)
        if user:
            user_id = str(user["id"])
        api_key = req.headers.get('X-API-Key', None)
        if api_key:
            client_ip = req.client.host if req.client else "unknown"
            valid, data = key_manager.validate_key(api_key, client_ip)
            if not valid:
                raise HTTPException(status_code=401, detail="Invalid or expired API key")
            is_limited = key_manager.check_rate_limit(data.get('id'), data.get('max_tasks_per_day'))
            if is_limited:
                raise HTTPException(status_code=429, detail="Rate limit exceeded")
            user_id = f"apikey_{data.get('id')}"
        elif user:
            ok, msg = user_manager.check_and_increment_task(user["id"], user["tier"])
            if not ok:
                raise HTTPException(status_code=402, detail=msg)

        session_id = generate_session_id()
        while session_id in sessions:
            session_id = generate_session_id()
        service = VoiceHangService(
            token=request.token,
            channel_id=request.channel_id,
            mute=request.mute,
            deaf=request.deaf,
            stream=request.stream
        )
        client_ip = req.client.host if req.client else "unknown"
        service.start()
        sessions[session_id] = service
        session_ips[session_id] = client_ip
        if user_id:
            session_owners[session_id] = user_id

        if api_key:
            key_manager.log_usage(api_key, 'task_start', client_ip, {'session_id': session_id})
        import asyncio
        await asyncio.sleep(0.5)
        status = service.get_status()
        token_identifier = request.token[:15] + "..." if request.token else "unknown"
        token_manager.log_task_activity(
            token=token_identifier,
            user_id=status.get("user_id", "unknown"),
            action="start",
            session_id=session_id,
            channel_id=request.channel_id,
            ip_address=client_ip,
            status="success"
        )
        return SessionResponse(
            session_id=session_id,
            user_id=status.get("user_id"),
            user_name=status.get("user_name"),
            channel_id=request.channel_id,
            status=status
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal error")


@app.post("/stop/{session_id}")
async def stop_session(session_id: str, req: Request):
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        user_id = None
        user = get_user_from_session(req)
        if user:
            user_id = str(user["id"])
        api_key = req.headers.get('X-API-Key', None)
        if api_key:
            client_ip = req.client.host if req.client else "unknown"
            valid, data = key_manager.validate_key(api_key, client_ip)
            if not valid:
                raise HTTPException(status_code=401, detail="Invalid or expired API key")
            user_id = f"apikey_{data.get('id')}"

        admin_tok = req.headers.get('X-Admin-Token', '')
        is_admin = verify_admin_token(admin_tok)
        owner = session_owners.get(session_id)
        if owner and not is_admin:
            if user_id != owner:
                raise HTTPException(status_code=403, detail="Không có quyền dừng session này")

        service = sessions[session_id]
        status = service.get_status()
        ip = req.client.host if req.client else "unknown"
        service.stop()
        if api_key:
            key_manager.log_usage(api_key, 'task_complete', ip, {'session_id': session_id})

        token_identifier = (service.token[:15] + "...") if service.token else "unknown"
        token_manager.log_task_activity(
            token=token_identifier,
            user_id=status.get("user_id", "unknown"),
            action="stop",
            session_id=session_id,
            channel_id=status.get("channel_id"),
            ip_address=ip,
            status="success"
        )
        del sessions[session_id]
        if session_id in session_ips:
            del session_ips[session_id]
        if session_id in session_owners:
            del session_owners[session_id]
        return {
            "message": "Session stopped",
            "session_id": session_id,
            "user_id": status.get("user_id"),
            "user_name": status.get("user_name")
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal error")


@app.get("/status")
async def get_status(req: Request) -> StatusResponse:
    status_dict = {}
    unique_users = set()
    user_id = None
    user = get_user_from_session(req)
    if user:
        user_id = str(user["id"])
    api_key = req.headers.get('X-API-Key', None)
    if api_key:
        valid, data = key_manager.validate_key(api_key, "unknown")
        if valid:
            user_id = f"apikey_{data.get('id')}"
    admin_tok = req.headers.get('X-Admin-Token', '')
    is_admin = verify_admin_token(admin_tok)
    for sid, service in sessions.items():
        owner = session_owners.get(sid)
        if not is_admin and owner and owner != user_id:
            continue
        svc_status = service.get_status()
        status_dict[sid] = svc_status
        if svc_status.get("user_id"):
            unique_users.add(svc_status.get("user_id"))
    return StatusResponse(
        sessions=status_dict,
        total=len(status_dict),
        total_users=len(unique_users)
    )


@app.get("/status/{session_id}")
async def get_session_status(session_id: str, req: Request):
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    user_id = None
    user = get_user_from_session(req)
    if user:
        user_id = str(user["id"])
    api_key = req.headers.get('X-API-Key', None)
    if api_key:
        valid, data = key_manager.validate_key(api_key, "unknown")
        if valid:
            user_id = f"apikey_{data.get('id')}"
    admin_tok = req.headers.get('X-Admin-Token', '')
    is_admin = verify_admin_token(admin_tok)
    owner = session_owners.get(session_id)
    if owner and not is_admin:
        if user_id != owner:
            raise HTTPException(status_code=403, detail="Không có quyền xem session này")
    status = sessions[session_id].get_status()
    return {
        "session_id": session_id,
        "user_id": status.get("user_id"),
        "user_name": status.get("user_name"),
        "status": status
    }


@app.get("/ips")
async def get_ips(req: Request):
    admin_tok = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(admin_tok):
        raise HTTPException(status_code=401, detail="Unauthorized")
    ips_dict = {}
    for session_id, ip in session_ips.items():
        if ip not in ips_dict:
            ips_dict[ip] = []
        if session_id in sessions:
            status = sessions[session_id].get_status()
            ips_dict[ip].append({
                "session_id": session_id,
                "is_running": status.get("is_running"),
                "user_name": status.get("user_name"),
                "uptime": status.get("uptime_seconds")
            })
    return {
        "total_ips": len(ips_dict),
        "ips": ips_dict
    }


@app.post("/stop-all")
async def stop_all_sessions(req: Request):
    user_id = None
    user = get_user_from_session(req)
    if user:
        user_id = str(user["id"])
    api_key = req.headers.get('X-API-Key', None)
    if api_key:
        client_ip = req.client.host if req.client else "unknown"
        valid, data = key_manager.validate_key(api_key, client_ip)
        if valid:
            user_id = f"apikey_{data.get('id')}"

    admin_tok = req.headers.get('X-Admin-Token', '')
    is_admin = verify_admin_token(admin_tok)

    stopped = []
    users_stopped = {}
    for session_id, service in list(sessions.items()):
        owner = session_owners.get(session_id)
        if not is_admin and owner and owner != user_id:
            continue
        try:
            status = service.get_status()
            user_id_discord = status.get("user_id")
            user_name = status.get("user_name")
            service.stop()
            stopped.append(session_id)
            if user_id_discord:
                users_stopped[user_id_discord] = user_name
            del sessions[session_id]
            if session_id in session_ips:
                del session_ips[session_id]
            if session_id in session_owners:
                del session_owners[session_id]
        except Exception as e:
            print(f"Error stopping {session_id}: {e}")
    return {
        "message": f"Stopped {len(stopped)} sessions",
        "sessions_stopped": stopped,
        "unique_users": len(users_stopped),
        "users": users_stopped
    }


@app.post("/stop-by-ip")
async def stop_sessions_by_ip(req: Request):
    client_ip = req.client.host if req.client else "unknown"
    user_id = None
    user = get_user_from_session(req)
    if user:
        user_id = str(user["id"])
    api_key = req.headers.get('X-API-Key', None)
    if api_key:
        valid, data = key_manager.validate_key(api_key, client_ip)
        if valid:
            user_id = f"apikey_{data.get('id')}"

    admin_tok = req.headers.get('X-Admin-Token', '')
    is_admin = verify_admin_token(admin_tok)
    stopped = []
    users_stopped = {}
    for session_id, service in list(sessions.items()):
        if session_ips.get(session_id) == client_ip:
            owner = session_owners.get(session_id)
            if not is_admin and owner and owner != user_id:
                continue
            try:
                status = service.get_status()
                user_id_discord = status.get("user_id")
                user_name = status.get("user_name")
                service.stop()
                stopped.append(session_id)
                if user_id_discord:
                    users_stopped[user_id_discord] = user_name
                del sessions[session_id]
                del session_ips[session_id]
                if session_id in session_owners:
                    del session_owners[session_id]
            except Exception as e:
                print(f"Error stopping {session_id}: {e}")
    return {
        "message": f"Stopped {len(stopped)} sessions from IP {client_ip}",
        "client_ip": client_ip,
        "sessions_stopped": stopped,
        "unique_users": len(users_stopped),
        "users": users_stopped
    }


@app.get("/")
async def root():
    if os.path.exists("templates/auth.html"):
        return FileResponse("templates/auth.html")
    return {"message": "Auth page coming soon"}


@app.get("/dashboard")
async def dashboard():
    if os.path.exists("templates/index.html"):
        return FileResponse("templates/index.html")
    return {"message": "Dashboard not found"}


@app.get("/user")
async def user_dashboard():
    if os.path.exists("templates/user.html"):
        return FileResponse("templates/user.html")
    return {"message": "User dashboard not found"}


@app.post("/validate-token")
async def validate_token(request: TokenValidateRequest):
    token = request.token.strip()
    if not token:
        raise HTTPException(status_code=400, detail="Token cannot be empty")
    is_live, user_info = await token_manager.validate_token(token)
    if is_live and user_info:
        return {
            "valid": True,
            "user_id": user_info.get("user_id"),
            "username": user_info.get("user_name"),
            "global_name": user_info.get("global_name"),
            "avatar": user_info.get("avatar_url"),
            "bio": user_info.get("bio")
        }
    return {"valid": False, "error": "Invalid token or could not verify"}


async def _discord_patch_user(token: str, payload: dict) -> dict:
    """Direct REST call to Discord /users/@me — no WebSocket, no discord.py client."""
    url = "https://discord.com/api/v10/users/@me"
    headers = {
        "Authorization": token.strip(),
        "Content-Type": "application/json",
        "User-Agent": "DiscordBot (Minato, 1.0)"
    }
    session = _http_session or aiohttp.ClientSession()
    try:
        async with session.patch(url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            data = await resp.json()
            if resp.status == 401:
                raise HTTPException(status_code=401, detail="Invalid token")
            if resp.status == 400:
                raise HTTPException(status_code=400, detail=data.get("message", "Bad request"))
            if resp.status not in (200, 204):
                raise HTTPException(status_code=500, detail=data.get("message", "Discord error"))
            return data
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if not _http_session:
            await session.close()


DISCORD_STATUS_MAP = {
    "online": "online", "dnd": "dnd", "idle": "idle",
    "invisible": "invisible", "offline": "offline"
}


@app.post("/profile/update")
async def update_profile(request: UpdateProfileRequest):
    if not request.bio and not request.custom_status:
        raise HTTPException(status_code=400, detail="No valid fields to update")
    results = {}
    payload = {}
    if request.bio is not None:
        payload["bio"] = request.bio
        results["bio"] = "Updated"
    await _discord_patch_user(request.token, payload)
    return {"message": "Profile update results", "results": results}


@app.post("/profile/status")
async def update_status(request: UpdateStatusRequest):
    if request.status not in DISCORD_STATUS_MAP:
        raise HTTPException(status_code=400, detail=f"Invalid status. Must be one of: {list(DISCORD_STATUS_MAP.keys())}")
    # Discord REST does not support setting status — this requires gateway which is the original issue.
    # We store it in DB for persistence and return success (actual gateway handled by VoiceHangService).
    try:
        from fastapi.concurrency import run_in_threadpool
        import sqlite3
        def _update_status_db():
            conn = sqlite3.connect(token_manager.db_path)
            c = conn.cursor()
            c.execute("UPDATE tokens SET presence_status = ? WHERE token = ?",
                      (request.status, request.token.strip()))
            conn.commit()
            conn.close()
        await run_in_threadpool(_update_status_db)
    except Exception:
        pass
    return {"message": f"Status set to {request.status}"}


import base64

@app.post("/profile/avatar")
async def update_avatar(token: str = Form(...), file: UploadFile = File(...)):
    content = await file.read(8 * 1024 * 1024 + 1)
    if len(content) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Image must be < 8MB")
    if not (file.content_type or "").startswith("image/"):
        raise HTTPException(status_code=400, detail="Must be an image file")
    ext_map = {"image/jpeg": "jpeg", "image/jpg": "jpeg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}
    fmt = ext_map.get(file.content_type, "jpeg")
    avatar_data = f"data:{file.content_type};base64,{base64.b64encode(content).decode()}"
    await _discord_patch_user(token, {"avatar": avatar_data})
    return {"message": "Avatar updated successfully"}


@app.post("/profile/update-all")
async def update_all_profile(
    token: str = Form(...),
    bio: str = Form(None),
    global_name: str = Form(None),
    status: str = Form(None),
    custom_status_text: str = Form(None),
    file: UploadFile = File(None)
):
    results = {}
    payload = {}
    if bio is not None:
        payload["bio"] = bio
        results["bio"] = "Updated"
    if global_name is not None:
        payload["global_name"] = global_name
        results["global_name"] = "Updated"
    if file:
        avatar_bytes = await file.read(8 * 1024 * 1024 + 1)
        if len(avatar_bytes) > 8 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Image must be < 8MB")
        avatar_data = f"data:{file.content_type};base64,{base64.b64encode(avatar_bytes).decode()}"
        payload["avatar"] = avatar_data
        results["avatar"] = "Updated"
    if payload:
        await _discord_patch_user(token, payload)
    if status and status in DISCORD_STATUS_MAP:
        try:
            from fastapi.concurrency import run_in_threadpool
            import sqlite3
            def _up_status():
                conn = sqlite3.connect(token_manager.db_path)
                c = conn.cursor()
                c.execute("UPDATE tokens SET presence_status = ? WHERE token = ?",
                          (status, token.strip()))
                conn.commit(); conn.close()
            await run_in_threadpool(_up_status)
            results["status"] = "Updated"
        except Exception:
            pass
    if not results:
        raise HTTPException(status_code=400, detail="No fields to update")
    return {"message": "Profile updated successfully", "results": results}



@app.get("/tokens/history/{token_val}")
async def get_token_history(token_val: str, limit: int = 50):
    """Get history for a specific token from task_logs."""
    import sqlite3
    try:
        conn = sqlite3.connect("tokens.db")
        cursor = conn.cursor()
        from urllib.parse import unquote
        clean_token = unquote(token_val).strip()
        token_prefix = clean_token[:15] + "%"
        cursor.execute('''
            SELECT action, ip_address, status, details, created_at, session_id
            FROM task_logs 
            WHERE token LIKE ? OR token = ?
            ORDER BY created_at DESC LIMIT ?
        ''', (token_prefix, clean_token, limit))
        rows = cursor.fetchall()
        conn.close()
        history = [
            {
                "action": r[0],
                "ip_address": r[1],
                "status": r[2],
                "details": r[3],
                "created_at": r[4],
                "session_id": r[5]
            } for r in rows
        ]
        return {"history": history, "total": len(history)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
@app.post("/user/tokens/upload")
async def user_upload_tokens(file: UploadFile = File(...)):
    try:
        content = await file.read()
        tokens = [line.strip() for line in content.decode().split("\n") if line.strip()]
        if not tokens:
            raise HTTPException(status_code=400, detail="File is empty")
        result = token_manager.add_tokens(tokens)
        import asyncio
        asyncio.create_task(token_manager.validate_tokens_batch(limit=len(tokens)))
        return {
            "message": f"Imported {result['added']} tokens",
            "added": result["added"],
            "duplicate": result["duplicate"],
            "total": len(tokens)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal error")


@app.get("/admin/users")
async def admin_list_users(req: Request, limit: int = 100):
    admin_tok = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(admin_tok):
        raise HTTPException(status_code=401, detail="Unauthorized")
    users = user_manager.get_all_users(limit=limit)
    return {"users": users, "total": len(users)}

@app.post("/admin/user/revoke-key/{user_id}")
async def admin_revoke_user_key(user_id: str, req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    ok, msg = user_manager.revoke_api_key(user_id)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"message": msg}


@app.get("/tokens/my")
async def get_my_tokens(req: Request, key: str = None):
    user = get_user_from_session(req)
    if user:
        tokens = token_manager.get_tokens_by_user(user["id"])
        stats = user_manager.get_user_stats(user["id"], user["tier"])
        return {"tokens": tokens, "stats": stats}
    limit = 50
    stats = token_manager.get_stats()
    tokens = token_manager.get_tokens(status='live', limit=limit)
    return {
        "tokens": tokens,
        "total_live": stats.get("live", 0)
    }




@app.post("/batch-load")
async def batch_load(req: Request, request: BatchLoadRequest):
    admin_tok = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(admin_tok):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if not request.tokens:
        raise HTTPException(status_code=400, detail="No tokens provided")
    started = []
    failed = []
    for i, token in enumerate(request.tokens):
        try:
            session_id = generate_session_id()
            while session_id in sessions:
                session_id = generate_session_id()
            service = VoiceHangService(
                token=token,
                channel_id=request.channel_id,
                mute=request.mute,
                deaf=request.deaf,
                stream=request.stream
            )
            service.start()
            sessions[session_id] = service
            session_ips[session_id] = "batch"
            started.append({"session_id": session_id, "token": token[:20] + "..."})
            if (i + 1) % 5 == 0:
                await asyncio.sleep(0.5)
        except Exception as e:
            failed.append({"token": token[:20] + "...", "error": str(e)})
    return {
        "message": f"Loaded {len(started)} sessions, {len(failed)} failed",
        "started": len(started),
        "failed": len(failed),
        "sessions": started,
        "errors": failed[:5]
    }


@app.post("/load-tokens-file")
async def load_tokens_file(req: Request, file: UploadFile = File(...), channel_id: str = None):
    admin_tok = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(admin_tok):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if not channel_id:
        raise HTTPException(status_code=400, detail="channel_id required")
    try:
        content = await file.read(2 * 1024 * 1024)  # 2MB max
        tokens = [line.strip() for line in content.decode().split("\n") if line.strip()]
        if not tokens:
            raise HTTPException(status_code=400, detail="File is empty")
        started = []
        for i, token in enumerate(tokens):
            try:
                session_id = generate_session_id()
                while session_id in sessions:
                    session_id = generate_session_id()
                service = VoiceHangService(
                    token=token,
                    channel_id=channel_id,
                    mute=True,
                    deaf=True,
                    stream=False
                )
                service.start()
                sessions[session_id] = service
                session_ips[session_id] = "file-upload"
                started.append(session_id)
                if (i + 1) % 5 == 0:
                    await asyncio.sleep(0.5)
            except Exception as e:
                pass
        asyncio.create_task(token_manager.validate_tokens_batch(limit=len(tokens)))
        return {
            "message": f"Loaded {len(started)} tokens",
            "total": len(tokens),
            "started": len(started),
            "failed": len(tokens) - len(started)
        }
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Internal error")


@app.post("/admin/tokens/upload")
async def admin_upload_tokens(req: Request, file: UploadFile = File(...)):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        content = await file.read()
        tokens = [line.strip() for line in content.decode().split("\n") if line.strip()]
        if not tokens:
            raise HTTPException(status_code=400, detail="File is empty")
        result = token_manager.add_tokens(tokens)
        import asyncio
        asyncio.create_task(token_manager.validate_tokens_batch(limit=len(tokens)))
        return {
            "message": f"Imported {result['added']} tokens",
            "added": result["added"],
            "duplicate": result["duplicate"],
            "total": len(tokens),
            "count": result["added"]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal error")


@app.get("/admin/tokens/list")
async def admin_list_tokens(req: Request, status: str = None, limit: int = 100):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    tokens = token_manager.get_tokens(status=status, limit=limit)
    stats = token_manager.get_stats()
    return {
        "tokens": tokens,
        "stats": stats
    }


@app.get("/admin/tokens/stats")
async def admin_token_stats(req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    stats = token_manager.get_stats()
    return stats


@app.post("/admin/tokens/validate-batch")
async def admin_validate_batch(req: Request, limit: int = None):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        result = await token_manager.validate_tokens_batch(limit=limit)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal error")


@app.delete("/admin/tokens/{token_id}")
async def admin_delete_token(token_id: int, req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        token_manager.delete_token(token_id)
        return {"message": f"Token {token_id} deleted"}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal error")


@app.get("/admin/activity-log")
async def admin_activity_log(req: Request, limit: int = 100, hours: int = 24):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    logs = token_manager.get_activity_log(limit=limit, hours=hours)
    return {
        "total": len(logs),
        "logs": logs
    }


@app.get("/admin/ip-stats")
async def admin_ip_stats(req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    ips = token_manager.get_ip_stats()
    return {
        "total_ips": len(ips),
        "ips": ips
    }


@app.get("/admin/sessions")
async def admin_sessions_info(req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    sessions_info = []
    for session_id, service in sessions.items():
        status = service.get_status()
        sessions_info.append({
            "session_id": session_id,
            "token": status.get("user_name", "Unknown"),
            "user_id": status.get("user_id"),
            "avatar_url": status.get("avatar_url"),
            "is_running": status.get("is_running"),
            "ip_address": session_ips.get(session_id),
            "channel_id": status.get("channel_id"),
            "uptime_seconds": status.get("uptime_seconds"),
            "errors": status.get("errors"),
            "mute": status.get("mute"),
            "deaf": status.get("deaf"),
            "stream": status.get("stream")
        })
    by_ip = {}
    for info in sessions_info:
        ip = info["ip_address"]
        if ip not in by_ip:
            by_ip[ip] = []
        by_ip[ip].append(info)
    return {
        "total_sessions": len(sessions_info),
        "total_ips": len(by_ip),
        "sessions_by_ip": by_ip,
        "all_sessions": sessions_info
    }


@app.post("/admin/session/{session_id}/stop")
async def admin_stop_session(session_id: str, req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        service = sessions[session_id]
        status = service.get_status()
        ip = req.client.host if req.client else "unknown"
        token_identifier = (service.token[:15] + "...") if service.token else "unknown"
        token_manager.log_task_activity(
            token=token_identifier,
            user_id=status.get("user_id", "unknown"),
            action="stop",
            session_id=session_id,
            channel_id=status.get("channel_id"),
            ip_address=ip,
            status="success"
        )
        service.stop()
        del sessions[session_id]
        if session_id in session_ips:
            del session_ips[session_id]
        if session_id in session_owners:
            del session_owners[session_id]
        return {"message": f"Session {session_id} stopped"}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal error")


@app.post("/admin/session/{session_id}/restart")
async def admin_restart_session(session_id: str, req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        service = sessions[session_id]
        status = service.get_status()
        ip = req.client.host if req.client else "unknown"
        service.stop()
        new_session_id = generate_session_id()
        while new_session_id in sessions:
            new_session_id = generate_session_id()
        new_service = VoiceHangService(
            token=service.token,
            channel_id=service.channel_id,
            mute=service.mute,
            deaf=service.deaf,
            stream=service.stream
        )
        new_service.start()
        sessions[new_session_id] = new_service
        session_ips[new_session_id] = ip
        if session_id in session_owners:
            session_owners[new_session_id] = session_owners[session_id]
        token_identifier = (service.token[:15] + "...") if service.token else "unknown"
        token_manager.log_task_activity(
            token=token_identifier,
            user_id=status.get("user_id", "unknown"),
            action="restart",
            session_id=new_session_id,
            channel_id=status.get("channel_id"),
            ip_address=ip,
            status="success"
        )
        del sessions[session_id]
        if session_id in session_ips:
            del session_ips[session_id]
        if session_id in session_owners:
            del session_owners[session_id]
        return {
            "message": f"Session restarted",
            "old_session_id": session_id,
            "new_session_id": new_session_id
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal error")


@app.post("/admin/cleanup-logs")
async def admin_cleanup_logs(req: Request, days: int = 30):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        deleted = token_manager.cleanup_old_logs(days=days)
        return {"message": f"Deleted {deleted} old log entries"}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal error")


@app.get("/admin/export-logs")
async def admin_export_logs(req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        count = token_manager.export_logs_to_file("admin_logs_export.json")
        return FileResponse(
            "admin_logs_export.json",
            filename=f"logs_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal error")

class CreateKeyRequest(BaseModel):
    name: str
    package: str = "basic"
    expires_days: int = 30
    email: str = None
    allowed_ips: Optional[List[str]] = None
    custom_max_tasks: Optional[int] = None
    custom_max_tokens: Optional[int] = None
    custom_max_ips: Optional[int] = None


@app.post("/admin/keys/create")
async def create_api_key(req: Request, data: CreateKeyRequest):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")

    success, message, key = key_manager.create_key(
        name=data.name,
        package=data.package,
        expires_days=data.expires_days,
        email=data.email,
        custom_max_tasks=data.custom_max_tasks,
        custom_max_tokens=data.custom_max_tokens,
        custom_max_ips=data.custom_max_ips
    )

    if not success:
        raise HTTPException(status_code=400, detail=message)

    return {"message": message, "key": key}


@app.get("/admin/keys/list")
async def list_api_keys(req: Request, status: str = None, limit: int = 100):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")

    keys = key_manager.get_keys(limit=limit, status=status)
    stats = key_manager.get_key_stats()

    return {
        "keys": keys,
        "stats": stats
    }


@app.get("/admin/keys/stats")
async def get_key_stats(req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")

    return key_manager.get_key_stats()


@app.put("/admin/keys/{key_id}")
async def update_api_key(key_id: int, req: Request, data: dict):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")

    success, message = key_manager.update_key(key_id, **data)

    if not success:
        raise HTTPException(status_code=400, detail=message)

    return {"message": message}


@app.delete("/admin/keys/{key_id}")
async def delete_api_key(key_id: int, req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")

    success, message = key_manager.delete_key(key_id)

    if not success:
        raise HTTPException(status_code=400, detail=message)

    return {"message": message}


@app.get("/admin/keys/packages")
async def get_packages(req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    all_pkgs = key_manager.get_all_packages()
    custom_pkgs = key_manager.list_custom_packages()
    return {"packages": all_pkgs, "custom_packages": custom_pkgs}


@app.get("/api/packages")
async def get_packages_public():
    return {"packages": key_manager.get_all_packages()}


class CreatePackageRequest(BaseModel):
    slug: str
    name: str
    max_tasks_per_day: int
    max_tokens: int
    max_ips: int = 5
    price: str = "Liên hệ"
    description: str = ""
    color: str = "#7c5cff"


class UpdatePackageRequest(BaseModel):
    name: Optional[str] = None
    max_tasks_per_day: Optional[int] = None
    max_tokens: Optional[int] = None
    max_ips: Optional[int] = None
    price: Optional[str] = None
    description: Optional[str] = None
    color: Optional[str] = None
    is_active: Optional[int] = None


@app.post("/admin/packages")
async def create_custom_package(req: Request, data: CreatePackageRequest):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    ok, msg = key_manager.create_package(
        slug=data.slug, name=data.name,
        max_tasks=data.max_tasks_per_day, max_tokens=data.max_tokens,
        max_ips=data.max_ips, price=data.price,
        description=data.description, color=data.color
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"message": msg}


@app.get("/admin/packages")
async def list_custom_packages(req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return {
        "built_in": PACKAGES,
        "custom": key_manager.list_custom_packages(),
        "all": key_manager.get_all_packages()
    }


@app.put("/admin/packages/{slug}")
async def update_custom_package(slug: str, req: Request, data: UpdatePackageRequest):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    updates = {k: v for k, v in data.model_dump(exclude_none=True).items()}
    ok, msg = key_manager.update_package(slug, **updates)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"message": msg}


@app.delete("/admin/packages/{slug}")
async def delete_custom_package(slug: str, req: Request):
    token = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    ok, msg = key_manager.delete_package(slug)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"message": msg}


@app.post("/validate-key")
async def validate_api_key(req: Request):
    key = req.headers.get('X-API-Key', '')

    if not key:
        raise HTTPException(status_code=401, detail="API key required")

    client_ip = req.client.host if req.client else "unknown"
    valid, data = key_manager.validate_key(key, client_ip)

    if not valid:
        raise HTTPException(status_code=401, detail=data.get("error", "Invalid key"))

    return {"message": "Valid key", "data": data}



@app.get("/user/fb/accounts")
async def get_fb_accounts(request: Request):
    import threading
    user = require_user(request)
    accounts = fb_manager.get_accounts(user['id'])
    broken = [a for a in accounts if not a.get('name') or a.get('name') in ('Unknown', '') or not a.get('avatar_url')]
    if broken:
        threading.Thread(target=fb_manager.refresh_account_info, args=(user['id'],), daemon=True).start()
    return accounts

@app.post("/user/fb/accounts/refresh")
async def refresh_fb_account_info(request: Request):
    user = require_user(request)
    updated = fb_manager.refresh_account_info(user['id'])
    return {"message": f"Đã cập nhật {updated} tài khoản", "updated": updated}

@app.post("/user/fb/add")
async def add_fb_account(request: Request, cookie: str = Form(...)):
    user = require_user(request)
    success, msg = fb_manager.add_account(user['id'], cookie)
    if not success: raise HTTPException(status_code=400, detail=msg)
    return {"message": msg}

@app.delete("/user/fb/accounts/{account_id}")
async def delete_fb_account(account_id: int, request: Request):
    user = require_user(request)
    if fb_manager.delete_account(user['id'], account_id):
        return {"message": "Đã xoá tài khoản FB"}
    raise HTTPException(status_code=400, detail="Lỗi khi xoá")


@app.get("/user/fb/cookies/batches")
async def get_fb_cookie_batches(request: Request):
    user = require_user(request)
    return fb_manager.get_cookie_batches(user['id'])

@app.post("/user/fb/cookies/upload_batch")
async def upload_fb_cookie_batch(request: Request, file: UploadFile = File(...)):
    user = require_user(request)
    if not file.filename.endswith(".txt"):
        raise HTTPException(status_code=400, detail="Chỉ chấp nhận file .txt")
    content = await file.read()
    content_str = content.decode("utf-8", errors="ignore")
    success, msg, batch_id = fb_manager.add_cookie_batch(user['id'], file.filename, content_str)
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"message": msg, "batch_id": batch_id}

@app.delete("/user/fb/cookies/batches/{batch_id}")
async def delete_fb_cookie_batch(batch_id: int, request: Request):
    user = require_user(request)
    if fb_manager.delete_cookie_batch(user['id'], batch_id):
        return {"message": "Đã xoá Lịch sử Cookie thành công"}
    raise HTTPException(status_code=400, detail="Không thể xoá Batch này")


@app.get("/user/fb/files")
async def get_fb_files(request: Request):
    user = require_user(request)
    return fb_manager.get_user_files(user['id'])

@app.post("/user/fb/files/upload")
async def upload_fb_file(request: Request, file: UploadFile = File(...)):
    user = require_user(request)
    if not file.filename.endswith(".txt"):
        raise HTTPException(status_code=400, detail="Chỉ chấp nhận file .txt")
    content = await file.read()
    success, msg = fb_manager.add_file(user['id'], file.filename, content.decode("utf-8", errors="ignore"))
    if not success: raise HTTPException(status_code=400, detail=msg)
    return {"message": msg}

@app.delete("/user/fb/files/{file_id}")
async def delete_fb_file(file_id: int, request: Request):
    user = require_user(request)
    if fb_manager.delete_file(user['id'], file_id):
        return {"message": "Đã xoá file"}
    raise HTTPException(status_code=400, detail="Lỗi khi xoá file")


@app.get("/user/fb/tasks")
async def get_fb_tasks(request: Request):
    user = require_user(request)
    return fb_service.get_user_tasks(user['id'])

@app.post("/user/fb/start")
async def start_fb_task(
    request: Request, 
    idbox: str = Form(...),
    cookie: str = Form(...),
    delay: int = Form(...),
    mode: str = Form(...),
    content: Optional[str] = Form(None),
    file_id: Optional[int] = Form(None)
):
    user = require_user(request)
    ok, err_msg = user_manager.check_and_increment_task(user["id"], user["tier"])
    if not ok:
        raise HTTPException(status_code=402, detail=err_msg)
    if not cookie:
        raise HTTPException(status_code=400, detail="Vui lòng chọn hoặc nhập Cookie")

    cookie_data = cookie
    if cookie.startswith("BATCH_"):
        batch_id_str = cookie.replace("BATCH_", "")
        try:
            batch_id = int(batch_id_str)
            batches = fb_manager.get_cookie_batches(user['id'])
            target_batch = next((b for b in batches if b['id'] == batch_id), None)
            if not target_batch:
                raise HTTPException(status_code=400, detail="Tệp Cookie Batch không tồn tại hoặc đã bị xoá (Quá 7 ngày)")
            bp = target_batch['file_path']
            if not os.path.exists(bp):
                raise HTTPException(status_code=400, detail="Tệp gốc Cookie Batch không tìm thấy trên hệ thống")
            with open(bp, 'r', encoding='utf-8') as f:
                cookie_data = [l.strip() for l in f if l.strip()]
            if not cookie_data:
                raise HTTPException(status_code=400, detail="Tệp Batch trống, không có cookie live nào")
        except ValueError:
            raise HTTPException(status_code=400, detail="Định dạng BATCH_ID không hợp lệ")
    elif "\n" in cookie:
        cookie_data = [c.strip() for c in cookie.split("\n") if c.strip()]
        if not cookie_data:
            raise HTTPException(status_code=400, detail="Không có cookie hơp lệ nào")

    file_path = None
    if mode in ('file', 'nhay_name', 'nhay_poll') and file_id:
        all_files = fb_manager.get_user_files(user['id'])
        target = next((f for f in all_files if f['id'] == file_id), None)
        if target:
            file_path = target['file_path']
        else:
            raise HTTPException(status_code=404, detail="Không tìm thấy file nội dung")

    if isinstance(cookie_data, str):
        is_live, check_name, check_avatar = fb_manager.check_live(cookie_data)
        status_str = 'live' if is_live else 'die'
        fb_manager.update_status_by_cookie(user['id'], cookie_data, status_str)
        if not is_live:
            raise HTTPException(status_code=400, detail="⚠️ Cookie đã chết hoặc bị checkpoint, không thể bắt đầu task")
    elif isinstance(cookie_data, list) and not cookie.startswith("BATCH_"):
        first_live = False
        for c in cookie_data[:5]:
            is_live, _, _ = fb_manager.check_live(c)
            fb_manager.update_status_by_cookie(user['id'], c, 'live' if is_live else 'die')
            if is_live:
                first_live = True
                break
        if not first_live and len(cookie_data) <= 5:
            raise HTTPException(status_code=400, detail="⚠️ Các cookies đã chọn đều có vẻ đã chết hoặc bị checkpoint")

    success, msg = fb_service.start_task(user['id'], idbox, cookie_data, delay, mode, content, file_path)
    if not success: raise HTTPException(status_code=400, detail=msg)
    return {"message": msg}

@app.post("/user/fb/stop")
async def stop_fb_task(request: Request, idbox: str = Form(...), mode: str = Form(...)):
    user = require_user(request)
    if fb_service.stop_task(user['id'], idbox, mode):
        return {"message": "Đã dừng task"}
    raise HTTPException(status_code=400, detail="Không tìm thấy task để dừng")

@app.get("/fb-tool")
async def get_fb_tool_page(request: Request):
    return FileResponse("templates/fb_tool.html")


# ─── Admin Announcement / Popup System ─────────────────────────────────────────
import sqlite3 as _sqlite3

def _init_announcements_db():
    conn = _sqlite3.connect("users.db")
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS announcements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL DEFAULT '',
            icon TEXT DEFAULT 'info',
            bg_color TEXT DEFAULT '#1a1a2e',
            text_color TEXT DEFAULT '#e2e8f0',
            accent_color TEXT DEFAULT '#7c5cff',
            button_text TEXT DEFAULT 'Got it',
            button_url TEXT DEFAULT '',
            auto_close_sec INTEGER DEFAULT 0,
            target TEXT DEFAULT 'all',
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

_init_announcements_db()


class AnnouncementCreate(BaseModel):
    title: str
    content: str
    icon: str = "info"
    bg_color: str = "#1a1a2e"
    text_color: str = "#e2e8f0"
    accent_color: str = "#7c5cff"
    button_text: str = "Got it"
    button_url: Optional[str] = ""
    auto_close_sec: int = 0
    target: str = "all"
    is_active: int = 1
    expires_at: Optional[str] = None


class AnnouncementUpdate(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    icon: Optional[str] = None
    bg_color: Optional[str] = None
    text_color: Optional[str] = None
    accent_color: Optional[str] = None
    button_text: Optional[str] = None
    button_url: Optional[str] = None
    auto_close_sec: Optional[int] = None
    target: Optional[str] = None
    is_active: Optional[int] = None
    expires_at: Optional[str] = None


@app.post("/admin/announcements")
async def create_announcement(req: Request, data: AnnouncementCreate):
    admin_tok = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(admin_tok):
        raise HTTPException(status_code=401, detail="Unauthorized")
    from fastapi.concurrency import run_in_threadpool
    def _create():
        conn = _sqlite3.connect("users.db")
        c = conn.cursor()
        c.execute('''
            INSERT INTO announcements
              (title, content, icon, bg_color, text_color, accent_color,
               button_text, button_url, auto_close_sec, target, is_active, expires_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        ''', (data.title, data.content, data.icon, data.bg_color, data.text_color,
              data.accent_color, data.button_text, data.button_url or '',
              data.auto_close_sec, data.target, data.is_active, data.expires_at))
        conn.commit()
        ann_id = c.lastrowid
        conn.close()
        return ann_id
    ann_id = await run_in_threadpool(_create)
    return {"message": "Announcement created", "id": ann_id}


@app.get("/admin/announcements")
async def list_announcements(req: Request):
    admin_tok = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(admin_tok):
        raise HTTPException(status_code=401, detail="Unauthorized")
    from fastapi.concurrency import run_in_threadpool
    def _list():
        conn = _sqlite3.connect("users.db")
        c = conn.cursor()
        c.execute('SELECT * FROM announcements ORDER BY created_at DESC')
        cols = [d[0] for d in c.description]
        rows = [dict(zip(cols, r)) for r in c.fetchall()]
        conn.close()
        return rows
    rows = await run_in_threadpool(_list)
    return {"announcements": rows, "total": len(rows)}


@app.put("/admin/announcements/{ann_id}")
async def update_announcement(ann_id: int, req: Request, data: AnnouncementUpdate):
    admin_tok = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(admin_tok):
        raise HTTPException(status_code=401, detail="Unauthorized")
    updates = {k: v for k, v in data.model_dump(exclude_none=True).items()}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    from fastapi.concurrency import run_in_threadpool
    def _update():
        conn = _sqlite3.connect("users.db")
        c = conn.cursor()
        set_clause = ', '.join(f"{k} = ?" for k in updates)
        c.execute(f'UPDATE announcements SET {set_clause} WHERE id = ?',
                  list(updates.values()) + [ann_id])
        conn.commit()
        conn.close()
    await run_in_threadpool(_update)
    return {"message": "Updated"}


@app.delete("/admin/announcements/{ann_id}")
async def delete_announcement(ann_id: int, req: Request):
    admin_tok = req.headers.get('X-Admin-Token', '')
    if not verify_admin_token(admin_tok):
        raise HTTPException(status_code=401, detail="Unauthorized")
    from fastapi.concurrency import run_in_threadpool
    def _delete():
        conn = _sqlite3.connect("users.db")
        c = conn.cursor()
        c.execute('DELETE FROM announcements WHERE id = ?', (ann_id,))
        conn.commit()
        conn.close()
    await run_in_threadpool(_delete)
    return {"message": "Deleted"}


@app.get("/api/announcements/active")
async def get_active_announcements(req: Request):
    """Public endpoint: returns active, non-expired announcements for the popup system."""
    user = get_user_from_session(req)
    tier = user.get("tier", "free") if user else "guest"
    from fastapi.concurrency import run_in_threadpool
    def _fetch():
        conn = _sqlite3.connect("users.db")
        c = conn.cursor()
        now = datetime.now().isoformat()
        c.execute('''
            SELECT * FROM announcements
            WHERE is_active = 1
              AND (expires_at IS NULL OR expires_at = '' OR expires_at > ?)
            ORDER BY created_at DESC LIMIT 5
        ''', (now,))
        cols = [d[0] for d in c.description]
        rows = [dict(zip(cols, r)) for r in c.fetchall()]
        conn.close()
        return rows
    rows = await run_in_threadpool(_fetch)
    # Filter by target tier
    result = []
    for ann in rows:
        t = ann.get("target", "all")
        if t == "all" or t == tier or t == "guest":
            result.append(ann)
    return {"announcements": result}


@app.get("/admin/dashboard")
async def admin_dashboard():
    if os.path.exists("templates/admin.html"):
        return FileResponse("templates/admin.html")
    elif os.path.exists("templates/admin_dashboard.html"):
        return FileResponse("templates/admin_dashboard.html")
    return {"message": "Admin dashboard not found"}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
