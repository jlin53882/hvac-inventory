# -*- coding: utf-8 -*-
"""
登入相關 API：/api/auth/*
========================
- POST /api/auth/login   帳密登入 → 設定 httpOnly session cookie
- POST /api/auth/logout  登出（刪 cookie + DB session）
- GET  /api/auth/me      前端進站檢查登入狀態

- 需要登入的 API 之外（login 以外）均由 main.py 掛 require_login 上鎖
"""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.database import db_session
from app.models import ChangePasswordRequest, LoginRequest
from app.services.auth import (
    SESSION_DAYS,
    SESSION_COOKIE,
    _check_pw,
    check_ip_rate_limit,
    IP_FAIL_WINDOW_SEC,
    cleanup_expired,
    clear_ip_fail,
    clear_login_fail,
    create_session,
    delete_session,
    dummy_verify,
    hash_token,
    # session cookie 名稱
    get_session_user,
    get_user_page_visibility,
    get_user_by_username,
    login_lock_remaining,
    record_ip_fail,
    record_login_fail,
    require_perm,
    update_failed_attempts,
    verify_password,
)
from app.services.auth import hash_password  # noqa: F401 (init_admin 互用)

# auth API 路由（登入/登出/session）
router = APIRouter(prefix="/api/auth", tags=["auth"])


# 信任的 proxy 白名單：僅本機 cloudflared tunnel（127.0.0.1）才採信 X-Forwarded-For，
# 其餘來源一律用直連 IP——防止攻擊者偽造 XFF 繞過 per-IP rate limit（2026-08-11 補）
TRUSTED_PROXIES = frozenset({"127.0.0.1", "::1"})


def _client_ip(request: Request) -> str:
    """client IP：proxy 白名單來源才採信 X-Forwarded-For 第一段（Cloudflare tunnel 管理）；
    其餘（LAN 直連/外部）一律用直連 IP，防偽造 XFF 繞 rate limit"""
    direct = request.client.host if request.client else "unknown"
    if direct in TRUSTED_PROXIES:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    return direct


def _is_https(request: Request) -> bool:
    """HTTPS 判斷：僅 proxy 白名單來源才採信 X-Forwarded-Proto（cloudflared 外網帶 https），
    其餘（LAN 直連）以直連 scheme 為準——防偽造 proto 強開 Secure 造成本機 HTTP 登入失效"""
    direct = request.client.host if request.client else "unknown"
    if direct in TRUSTED_PROXIES:
        proto = request.headers.get("x-forwarded-proto")
        if proto and proto.split(",")[0].strip().lower() == "https":
            return True
    return request.url.scheme == "https"


def _too_many_attempts(retry_after: int) -> HTTPException:
    """429：統一訊息 + Retry-After（秒），存在/不存在帳號回應形狀相同。"""
    return HTTPException(
        status_code=429,
        detail="嘗試次數過多，請稍後再試",
        headers={"Retry-After": str(max(1, int(retry_after)))},
    )


# ---------- API ----------
@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response):
    """帳密登入：成功 → Set-Cookie httponly session；失敗 401；鎖定 429（帶 Retry-After）

    2026-12-03 安全修復 F1/F2：鎖定判斷移到「查使用者」之前，以 (IP, 帳號名稱) 為鍵，
    存在/不存在/停用帳號一律走同樣的失敗累計與鎖定，且每條路徑都只跑一次 PBKDF2（等時）。"""
    # B4：per-IP 失敗 rate limit（在 per-account 鎖定之前擋下大量嘗試）
    ip = _client_ip(request)
    if check_ip_rate_limit(ip):
        raise _too_many_attempts(IP_FAIL_WINDOW_SEC)

    username = body.username.strip()
    remaining = login_lock_remaining(ip, username)
    if remaining:
        dummy_verify(body.password)  # 鎖定分支也跑同成本 PBKDF2，防 timing 側通道
        record_ip_fail(ip)
        raise _too_many_attempts(remaining)

    def _fail() -> HTTPException:
        """登入失敗：per-IP 與 per-(IP, 帳號) 都計一次，回統一 401。"""
        record_ip_fail(ip)
        record_login_fail(ip, username)
        return HTTPException(status_code=401, detail="帳號或密碼錯誤")

    with db_session() as conn:
        cleanup_expired(conn)
        row = get_user_by_username(conn, username)
        if row is None:
            dummy_verify(body.password)  # H3a：定時比較，防帳號列舉
            raise _fail()

        ok = verify_password(body.password, row["password_hash"])
        if not row["is_active"]:
            # 停用帳號：密碼正確才揭露「已停用」，否則與一般失敗相同（防列舉停用帳號）
            if ok:
                raise HTTPException(status_code=403, detail="帳號已被停用，請聯絡管理員")
            raise _fail()

        update_failed_attempts(conn, row["id"], success=ok)
        if not ok:
            raise _fail()

        clear_ip_fail(ip)
        clear_login_fail(ip, username)
        token = create_session(conn, row["id"])

    # B5：外網 tunnel（X-Forwarded-Proto: https）或直連 https 才設 secure flag；
    #     本機/LAN HTTP 不設以免登入失效（_is_https 僅信任 proxy 白名單的 proto）
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
    )
    return {
        "ok": True,
        "user": {
            "id": row["id"],
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
        },
    }


@router.post("/logout")
def logout(request: Request, response: Response):
    """登出：刪 session 記錄 + 清 cookie"""
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with db_session() as conn:
            delete_session(conn, token)
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


@router.get("/me")
def me(request: Request):
    """目前登入者資訊（前端進站檢查用）；v11.2 加密碼過期旗標"""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="未登入")
    with db_session() as conn:
        user = get_session_user(conn, token)
        if user is None:
            raise HTTPException(status_code=401, detail="登入已過期")
        # v11.2：密碼過期旗標（password_updated_at 超過 180 天）
        pw = conn.execute("SELECT password_updated_at FROM users WHERE id = ?", (user["id"],)).fetchone()
        expired = False
        if pw and pw["password_updated_at"]:
            expired = str(pw["password_updated_at"]) < (datetime.now() - timedelta(days=180)).strftime("%Y-%m-%d %H:%M:%S")
        visible_pages = get_user_page_visibility(conn, user["id"])
        return {"user": {**user, "password_expired": expired, "is_admin_role": user["role"] == "admin", "visible_pages": visible_pages}}


@router.put("/password")
def change_my_password(body: ChangePasswordRequest, request: Request, user: dict = Depends(require_perm("change-own-password"))):
    """個人改密碼：驗證舊密碼 → 新密碼 policy → 更新 + 清其他 session（保留當前）
    RBAC（2026-08-13）：權限驅動 require_perm("change-own-password")——
    seed 僅 admin 持有（2026-08-13 Sarah：只有 admin 可自行改密碼）；
    日後 admin 可在權限頁個別開放某帳號自行改密碼（P5 開關）。"""
    # 改密碼也套 per-IP rate limit（2026-08-12 補）：持有效 session 者不可無限試舊密碼
    ip = _client_ip(request)
    if check_ip_rate_limit(ip):
        raise _too_many_attempts(IP_FAIL_WINDOW_SEC)
    if body.new_password == body.old_password:
        raise HTTPException(status_code=400, detail="新密碼不能與原密碼相同")
    _check_pw(body.new_password)
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
        if row is None or not verify_password(body.old_password, row["password_hash"]):
            record_ip_fail(ip)  # 舊密碼錯誤計一次失敗（與登入共用 per-IP 窗）
            raise HTTPException(status_code=400, detail="原密碼錯誤")
        conn.execute(
            "UPDATE users SET password_hash = ?, password_updated_at = datetime('now'), failed_attempts = 0, locked_until = NULL, updated_at = datetime('now') WHERE id = ?",
            (hash_password(body.new_password), user["id"]),
        )
        # 清其他 session（保留當前 token）——改密碼後其他裝置立即登出（B3 模式）
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                         (user["id"], hash_token(token)))
        else:
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
        conn.commit()
    return {"ok": True}


@router.post("/password-ack")
def ack_password_expiry(request: Request, user: dict = Depends(require_perm("change-own-password"))):
    """按「繼續使用原密碼」→ 重置 180 天計時（帳號層級，跨裝置一致）
    RBAC（2026-08-13）：僅有 change-own-password 權限者可按（seed=admin）——
    與 R2「無此權限不顯示密碼過期提示」一致"""
    with db_session() as conn:
        conn.execute("UPDATE users SET password_updated_at = datetime('now') WHERE id = ?", (user["id"],))
        conn.commit()
    return {"ok": True, "password_expired": False}