# -*- coding: utf-8 -*-
"""
登入認證服務層
==============
- hash_password / verify_password：PBKDF2-HMAC-SHA256（標準庫 hashlib，零套件）
- create_session / get_session_user / delete_session：session 生命週期
- get_current_user / get_current_admin：FastAPI dependency（全 API 上鎖用）
- 暴力破解防護：per-IP rate limit + per-(IP, 帳號) 鎖定（記憶體，存在/不存在帳號行為一致）

密碼格式：pbkdf2$<iterations>$<salt_hex>$<hash_hex>
Session cookie：前端持 raw token；DB 只存 sha256(token)（外洩不可重放）
"""
import hashlib
import ipaddress
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request

from app.database import db_session
from app.models import PAGE_KEYS, initial_visible_page_keys
from app.services.app_log import get_logger

logger = get_logger(__name__)

# ---------- 常數 ----------
PBKDF2_ITERATIONS = 600_000
# session cookie 名稱
SESSION_COOKIE = "hvac_session"
SESSION_DAYS = 7          # session 有效天數
MAX_FAILED = 5            # 同一 (來源網段, 帳號) 在 LOCK_MINUTES 視窗內失敗幾次鎖定
LOCK_MINUTES = 15         # 失敗觀察窗與鎖定時長（分鐘）

# B4：per-來源 登入失敗 rate limit（補 per-account 鎖定之外的 DoS / 分散嘗試防護）
# R1（2026-12-03 回歸修復）：正式站實測攻擊端從輪換出口 IP 池（同一 /24 內十多個 IP）送出，
# 單一 IP 計數永遠達不到門檻 → 計數鍵改為網段（IPv4 /24、IPv6 /64，見 _rate_key），觀察窗拉長為 15 分鐘。
IP_FAIL_WINDOW_SEC = 15 * 60   # 觀察窗（秒）
IP_FAIL_MAX = 20               # 同一來源網段在視窗內的失敗次數上限（達到 → 429）
RATE_KEY_PREFIX_V4 = 24        # 來源網段：IPv4 前綴長度
RATE_KEY_PREFIX_V6 = 64        # 來源網段：IPv6 前綴長度
# 純 in-memory：單機部署夠用；成功登入即清空該網段；重啟自動歸零
_ip_fail_times: dict = {}
# 同步路由跑在 threadpool，多個請求會同時「讀出 list → 過濾 → 寫回」；沒有鎖會少算失敗次數
_ip_fail_lock = threading.Lock()
IP_FAIL_PRUNE_THRESHOLD = 256   # 紀錄的 IP 數超過此值時，順手清掉觀察窗外的過期 IP（防記憶體無限成長）

# 2026-12-03 安全修復 F1/F2：帳號層級鎖定改為以「(來源網段, 送出的帳號名稱)」為鍵、存在記憶體。
# - 不論帳號是否存在都累計並套用同樣門檻 → 429 不再洩漏帳號存在（F1 帳號列舉）
# - 綁定來源網段 → 匿名者無法從自己的網段把別人（含 admin）的帳號鎖死在所有來源（F2 DoS）
# 原本寫在 users.locked_until 的 DB 鎖定不再判斷；舊資料殘留的 locked_until 不影響登入，下次成功登入時歸零。
_login_fail_times: dict = {}      # (ip, username) -> [失敗時間戳...]
_login_locked_until: dict = {}    # (ip, username) -> 解鎖時間戳
_login_fail_lock = threading.Lock()
LOGIN_FAIL_PRUNE_THRESHOLD = 1024  # 紀錄筆數超過此值時清掉已過期的鍵（防記憶體無限成長）


def _rate_key(ip: str) -> str:
    """限流鍵：把來源 IP 收斂成網段（IPv4 /24、IPv6 /64），防攻擊者輪換同網段出口 IP 繞過計數。
    無法解析的值（如測試用 "testclient"、"unknown"）原樣使用。"""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    prefix = RATE_KEY_PREFIX_V4 if addr.version == 4 else RATE_KEY_PREFIX_V6
    return str(ipaddress.ip_network(f"{addr}/{prefix}", strict=False))


def _prune_ip_fails(now: float) -> None:
    """移除所有已無觀察窗內失敗紀錄的 IP（呼叫端須已持有 _ip_fail_lock）。"""
    for ip in [ip for ip, times in _ip_fail_times.items() if not times or now - times[-1] >= IP_FAIL_WINDOW_SEC]:
        _ip_fail_times.pop(ip, None)


def check_ip_rate_limit(ip: str) -> int:
    """該來源網段是否已達失敗上限：回傳需等待的秒數（0 = 放行），供 429 Retry-After 使用。
    滑動視窗：要等到最舊的幾筆失敗過期、使視窗內次數低於上限為止。"""
    key = _rate_key(ip)
    now = time.time()
    with _ip_fail_lock:
        times = [t for t in _ip_fail_times.get(key, []) if now - t < IP_FAIL_WINDOW_SEC]
        if times:
            _ip_fail_times[key] = times
        else:
            _ip_fail_times.pop(key, None)   # 不為從未失敗/已過期的來源保留空紀錄
        if len(times) < IP_FAIL_MAX:
            return 0
        return max(1, int(times[-IP_FAIL_MAX] + IP_FAIL_WINDOW_SEC - now + 0.999))


def record_ip_fail(ip: str) -> None:
    """記錄一次該來源網段的登入失敗"""
    now = time.time()
    with _ip_fail_lock:
        if len(_ip_fail_times) > IP_FAIL_PRUNE_THRESHOLD:
            _prune_ip_fails(now)
        _ip_fail_times.setdefault(_rate_key(ip), []).append(now)


def clear_ip_fail(ip: str) -> None:
    """登入成功 → 清空該來源網段的失敗記錄"""
    with _ip_fail_lock:
        _ip_fail_times.pop(_rate_key(ip), None)

# ---------- 密碼處理 ----------


def _login_key(ip: str, username: str) -> tuple:
    """鎖定鍵：來源網段 + 正規化帳號名稱（strip + casefold，防大小寫變體繞過）。"""
    return (_rate_key(ip), (username or "").strip().casefold())


def _prune_login_fails(now: float) -> None:
    """移除已過期的失敗/鎖定紀錄（呼叫端須已持有 _login_fail_lock）。"""
    window = LOCK_MINUTES * 60
    for key in [k for k, until in _login_locked_until.items() if until <= now]:
        _login_locked_until.pop(key, None)
    for key in [k for k, times in _login_fail_times.items() if not times or now - times[-1] >= window]:
        _login_fail_times.pop(key, None)


def login_lock_remaining(ip: str, username: str) -> int:
    """(IP, 帳號) 目前剩餘鎖定秒數；未鎖定回 0。帳號存在與否行為一致。"""
    key = _login_key(ip, username)
    now = time.time()
    with _login_fail_lock:
        until = _login_locked_until.get(key)
        if until is None:
            return 0
        if until <= now:
            _login_locked_until.pop(key, None)
            _login_fail_times.pop(key, None)
            return 0
        return max(1, int(until - now + 0.999))


def record_login_fail(ip: str, username: str) -> None:
    """記一次 (IP, 帳號) 登入失敗；視窗內達 MAX_FAILED 次即鎖定 LOCK_MINUTES 分鐘。"""
    key = _login_key(ip, username)
    now = time.time()
    window = LOCK_MINUTES * 60
    with _login_fail_lock:
        if len(_login_fail_times) + len(_login_locked_until) > LOGIN_FAIL_PRUNE_THRESHOLD:
            _prune_login_fails(now)
        times = [t for t in _login_fail_times.get(key, []) if now - t < window]
        times.append(now)
        if len(times) >= MAX_FAILED:
            _login_locked_until[key] = now + window
            _login_fail_times.pop(key, None)
        else:
            _login_fail_times[key] = times


def clear_login_fail(ip: str, username: str) -> None:
    """成功登入：清除該 (IP, 帳號) 的失敗與鎖定紀錄。"""
    key = _login_key(ip, username)
    with _login_fail_lock:
        _login_fail_times.pop(key, None)
        _login_locked_until.pop(key, None)


def hash_password(password: str) -> str:
    """密碼 → pbkdf2$600000$salt$hash 字串（每次 salt 隨機）"""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PBKDF2_ITERATIONS)
    return f"pbkdf2${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """驗證密碼是否與 stored 相符（演算法/次數從 stored 前綴讀，未來可升級）"""
    try:
        algo, iters, salt, hash_hex = stored.split("$")
        if algo != "pbkdf2":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
        return secrets.compare_digest(dk.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = None


def dummy_verify(password: str) -> None:
    """帳號不存在時也跑相同成本 PBKDF2（防 timing 列舉）；結果恆 False"""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password("dummy-placeholder")
    verify_password(password, _DUMMY_HASH)


def hash_token(token: str) -> str:
    """session token → sha256 hex（DB 只存這個）"""
    return hashlib.sha256(token.encode()).hexdigest()


def _check_pw(pw: str):
    """密碼 policy（B2）：至少 8 碼，且含大寫 / 小寫 / 數字（users.py 與 auth.py 共用）"""
    if len(pw) < 8:
        raise HTTPException(status_code=400, detail="密碼至少 8 碼")
    if not re.search(r"[A-Z]", pw):
        raise HTTPException(status_code=400, detail="密碼需包含至少一個大寫字母")
    if not re.search(r"[a-z]", pw):
        raise HTTPException(status_code=400, detail="密碼需包含至少一個小寫字母")
    if not re.search(r"\d", pw):
        raise HTTPException(status_code=400, detail="密碼需包含至少一個數字")


# ---------- users 表操作 ----------


def get_user_by_username(conn: sqlite3.Connection, username: str):
    """依帳號名找使用者（未找到回 None）"""
    return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def init_admin_if_missing(conn: sqlite3.Connection) -> None:
    """首次啟動自動建立 admin/admin123（密碼需登入後修改），已存在則跳過"""
    row = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
    if row["c"] > 0:
        return
    cur = conn.execute(
        "INSERT INTO users (username, password_hash, display_name, role, password_updated_at) VALUES (?, ?, ?, ?, datetime('now'))",
        ("admin", hash_password("admin123"), "管理員", "admin"),
    )
    ensure_user_page_visibility(conn, cur.lastrowid, "admin")
    conn.commit()
    logger.info("[auth] 已建立初始帳號 admin（密碼 admin123，請登入後修改）")


def update_failed_attempts(conn: sqlite3.Connection, user_id: int, success: bool) -> None:
    """DB 失敗計數僅供稽核（不再據此鎖定，鎖定改由 record_login_fail 處理）；
    成功則歸零並清掉舊版殘留的 locked_until。"""
    if success:
        conn.execute(
            "UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE id = ?", (user_id,)
        )
    else:
        conn.execute("UPDATE users SET failed_attempts = failed_attempts + 1 WHERE id = ?", (user_id,))
    conn.commit()


def _utc_sql_now(delta: timedelta = timedelta()) -> str:
    """UTC 時間字串（與 SQLite datetime('now') 同格式），供與 DB 內 UTC 欄位比較/寫入。"""
    return (datetime.now(timezone.utc) + delta).strftime("%Y-%m-%d %H:%M:%S")


# ---------- session 生命週期 ----------


def create_session(conn: sqlite3.Connection, user_id: int) -> str:
    """建立 session：回傳給瀏覽器的 token（DB 只存 hash）"""
    token = secrets.token_hex(32)
    conn.execute(
        "INSERT INTO sessions (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
        (user_id, hash_token(token), _utc_sql_now(timedelta(days=SESSION_DAYS))),  # UTC：與 datetime('now') 比較
    )
    conn.commit()
    return token


def delete_session(conn: sqlite3.Connection, token: str) -> None:
    """登出：刪除 session 記錄"""
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
    conn.commit()


def cleanup_expired(conn: sqlite3.Connection) -> None:
    """清理過期 session（啟動時與登入時呼叫）"""
    conn.execute("DELETE FROM sessions WHERE expires_at < datetime('now')")
    conn.commit()


def get_session_user(conn: sqlite3.Connection, token: str):
    """依 token 查 session JOIN user；過期/停用/不存在回 None
    RBAC（2026-08-13）：回傳含 permissions（合成權限，每次請求即時重算）"""
    if not token:
        return None
    row = conn.execute(
        """SELECT u.id, u.username, u.display_name, u.role, u.is_active
           FROM sessions s JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = ? AND s.expires_at >= datetime('now')""",
        (hash_token(token),),
    ).fetchone()
    if row is None or not row["is_active"]:
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "permissions": get_user_permissions(conn, row["id"]),
    }


def get_user_permissions(conn: sqlite3.Connection, user_id: int) -> dict:
    """合成使用者權限：角色預設 + 個人覆蓋 + 強制規則 → {key: bool}
    與 docs/RBAC-帳號權限系統-設計文件 §6.3/§7 一致：
    - view：全角色恆 true（基底權限，不可關閉——§7.5）
    - user-mgmt：僅 admin 角色可持有（非 admin 強制 false——§7.4）；admin 恆 true（§7.7）
    - change-own-password：admin 恆 true（§7.6）
    - svc-type-mgmt：非 admin 不可開（維持角色語意——§7.8）
    """
    row = conn.execute("SELECT id, role FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        return {}
    role = row["role"]
    # §7.2：唯一啟用 admin → 全權限強制 true（固定最大權限，防 admin 互覆蓋後鎖死唯一管理員）
    if role == "admin":
        admin_cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE role='admin' AND is_active=1"
        ).fetchone()["c"]
        if admin_cnt == 1:
            return {p["key"]: True for p in conn.execute("SELECT key FROM permissions").fetchall()}
    # 所有 permission key 全 false 起底（以 permissions 表為權威清單）
    perms = {p["key"]: False for p in conn.execute("SELECT key FROM permissions").fetchall()}
    # 角色預設（role_permissions）
    for p in conn.execute(
        """SELECT p.key FROM role_permissions rp
           JOIN permissions p ON p.id = rp.permission_id
           JOIN roles r ON r.id = rp.role_id
           WHERE r.name = ?""", (role,)).fetchall():
        perms[p["key"]] = True
    # 個人覆蓋（user_permissions，三態：無列 = 跟隨角色）
    for p in conn.execute(
        """SELECT p.key, up.value FROM user_permissions up
           JOIN permissions p ON p.id = up.permission_id
           WHERE up.user_id = ?""", (user_id,)).fetchall():
        perms[p["key"]] = bool(p["value"])
    # 強制規則（覆蓋無效）
    perms["view"] = True
    if role == "admin":
        perms["user-mgmt"] = True
    else:
        perms["user-mgmt"] = False
        perms["page-visibility-manage"] = False
        perms["svc-type-mgmt"] = False
        perms["unit-mgmt"] = False
    return perms


# ---------- Page visibility ----------

ALL_PAGE_KEYS = PAGE_KEYS


def ensure_user_page_visibility(conn: sqlite3.Connection, user_id: int, role: str) -> None:
    """Seed one-time defaults; later role changes do not rewrite existing rows."""
    visible = initial_visible_page_keys(role)
    for key in ALL_PAGE_KEYS:
        conn.execute(
            "INSERT OR IGNORE INTO user_page_visibility (user_id, page_key, visible) VALUES (?, ?, ?)",
            (user_id, key, 1 if key in visible else 0),
        )


def get_user_page_visibility(conn: sqlite3.Connection, user_id: int) -> list:
    """Return the user's persisted page visibility settings."""
    row = conn.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        return list(ALL_PAGE_KEYS)
    rows = conn.execute(
        "SELECT page_key, visible FROM user_page_visibility WHERE user_id = ?", (user_id,)
    ).fetchall()
    if not rows:
        return [key for key in ALL_PAGE_KEYS if key in initial_visible_page_keys(row["role"])]
    values = {item["page_key"]: bool(item["visible"]) for item in rows}
    return [key for key in ALL_PAGE_KEYS if values.get(key, False)]


def set_user_page_visibility(conn: sqlite3.Connection, user_id: int, pages: dict) -> None:
    """Persist page visibility changes; validation is performed by the route."""
    for key, value in pages.items():
        conn.execute(
            """INSERT INTO user_page_visibility (user_id, page_key, visible)
               VALUES (?, ?, ?)
               ON CONFLICT(user_id, page_key) DO UPDATE SET visible = excluded.visible""",
            (user_id, key, value),
        )
    conn.commit()


# ---------- FastAPI dependency ----------


def authenticate(request: Request) -> dict:
    """純身份驗證（無角色方法封鎖）：token → user；自我身份操作（改密碼/過期 ack）用"""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="未登入")
    with db_session() as conn:
        user = get_session_user(conn, token)
    if user is None:
        raise HTTPException(status_code=401, detail="登入已過期，請重新登入")
    return user


def require_login(request: Request) -> dict:
    """FastAPI dependency：所有 /api/* 都要過這關；未登入 401。
    RBAC（2026-08-13）：viewer/tech 的 method 級封鎖已移除——
    改由各端點 Depends(require_perm(key)) 權限驅動（設計 §6.3）。
    user dict 含 permissions（合成權限，即時生效）。
    """
    return authenticate(request)


def require_perm(perm_key: str):
    """權限守衛（RBAC，設計 §6.3）：先過 require_login，再檢查合成權限含 perm_key。
    用法：Depends(require_perm("user-mgmt"))"""
    def dep(user: dict = Depends(require_login)):
        if not user.get("permissions", {}).get(perm_key):
            raise HTTPException(status_code=403, detail="無此權限")
        return user
    return dep


def require_db_perm(perm_key: str):
    """DB-backed 權限守衛：避免依賴可能已快取的 user permissions。

    用於需要撤權立即生效的敏感資源；權限在 dependency 執行時重新從
    users/roles/user_permissions 合成，不能由 session payload 或前端 flags 決定。
    """
    def dep(user: dict = Depends(require_login)):
        with db_session() as conn:
            allowed = bool(get_user_permissions(conn, user["id"]).get(perm_key))
        if not allowed:
            raise HTTPException(status_code=403, detail="無此權限")
        return user
    return dep
