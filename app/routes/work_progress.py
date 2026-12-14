"""每日工作進度回報 API。

工作來源是 appointments；本模組只保存歷史 snapshot 與施工照片，
不修改行事曆資料，也不共用每日簽名報表資料表。
"""
from __future__ import annotations

import datetime
import os
import re
import shutil
import sqlite3
import uuid
from pathlib import Path
from typing import Iterable

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.config import STATIC_DIR
from app.database import db_session
from app.models import WorkProgressNoteUpdate, WorkProgressPhotoBatchDeleteRequest
from app.services.auth import get_user_permissions, require_db_perm
from app.services.file_storage import (
    asset_media_type,
    asset_variant_path,
    cleanup_asset_paths,
    delete_asset_files,
    finalize_asset_paths,
    prepare_media_batch,
    store_asset,
)
from app.services import work_progress_export_jobs as export_jobs
from app.services.safety import XLSX_MIME, safe_download_name, xlsx_download
from app.services.work_progress_export import build_work_progress_workbook, export_filename, report_title
from app.services.upload_policy import IMAGE_UPLOAD_EXTS

router = APIRouter(prefix="/api/work-progress", tags=["work-progress"])

CATEGORY = "work_progress"
OWNER_TYPE = "work_progress_report"
MAX_NOTE_LENGTH = 1000
MAX_FILES = 20
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_BATCH_BYTES = 100 * 1024 * 1024
ASSET_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _upload_dir() -> Path:
    """Return the server-controlled root used for Work Progress media files."""
    return Path(STATIC_DIR) / "uploads"


def _validate_date(value: str, label: str) -> str:
    """Validate an ISO calendar date and return its canonical representation."""
    try:
        return datetime.date.fromisoformat(value).isoformat()
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"{label}格式需 YYYY-MM-DD") from exc


def _validate_month(value: str) -> str:
    """Validate a ``YYYY-MM`` month and return the original canonical value."""
    if not MONTH_RE.fullmatch(value or ""):
        raise HTTPException(400, "月份格式需 YYYY-MM")
    try:
        datetime.date.fromisoformat(value + "-01")
    except ValueError as exc:
        raise HTTPException(400, "月份格式需 YYYY-MM") from exc
    return value


def _validate_note(note: str) -> str:
    """Normalize and validate the user-entered progress note length."""
    if not isinstance(note, str):
        raise HTTPException(400, "工作進度備註格式錯誤")
    note = note.strip()
    if len(note) > MAX_NOTE_LENGTH:
        raise HTTPException(400, "工作進度備註最多 1000 字")
    return note


def _validate_uploader_name(uploader_name: str) -> str:
    """Normalize and validate the display-name snapshot length."""
    if not isinstance(uploader_name, str):
        raise HTTPException(400, "回報人格式錯誤")
    uploader_name = uploader_name.strip()
    if not 1 <= len(uploader_name) <= 50:
        raise HTTPException(400, "回報人需 1-50 字")
    return uploader_name


def _read_image_uploads(
    files: Iterable[UploadFile] | None,
    *,
    allow_empty: bool = False,
) -> list[tuple[bytes, str, str]]:
    """Read and validate an atomic image batch, optionally permitting no files.

    Args:
        files: Uploaded images supplied by the request.
        allow_empty: Whether an empty batch is valid for this caller.

    Returns:
        Validated image bytes, safe filenames, and declared content types.

    Raises:
        HTTPException: If the batch is empty when required or violates upload limits.
    """
    uploads = list(files or [])
    if not uploads and not allow_empty:
        raise HTTPException(400, "至少需要 1 張照片")
    if len(uploads) > MAX_FILES:
        raise HTTPException(400, "單次最多上傳 20 張照片")
    result = []
    total = 0
    for file in uploads:
        safe_name = safe_download_name(file.filename or "photo.jpg")
        ext = Path(safe_name).suffix.lower()
        if ext not in IMAGE_UPLOAD_EXTS:
            raise HTTPException(400, "僅允許 JPG、JPEG、PNG、WebP 圖片")
        data = file.file.read(MAX_FILE_BYTES + 1)
        if not data:
            raise HTTPException(400, "空圖片不可上傳")
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(400, "單張圖片上限 20MB")
        total += len(data)
        if total > MAX_BATCH_BYTES:
            raise HTTPException(400, "單次圖片總量上限 100MB")
        result.append((data, safe_name, (file.content_type or "").strip()[:120]))
    return result


def _permissions(conn, user: dict) -> dict:
    """每次操作從 DB 重算權限，不能信前端 flags 或舊 session dict。"""
    return get_user_permissions(conn, user["id"])


def _flags(conn, row, user: dict) -> tuple[bool, bool]:
    """Calculate edit and delete capabilities from current permissions and immutable ownership."""
    perms = _permissions(conn, user)
    owner = row["uploader_user_id"] is not None and row["uploader_user_id"] == user["id"]
    can_edit = bool(perms.get("work-progress-edit-all")) or (
        bool(perms.get("work-progress-edit")) and owner
    )
    can_delete = bool(perms.get("work-progress-delete-all")) or (
        bool(perms.get("work-progress-delete")) and owner
    )
    return can_edit, can_delete


def _report_out(conn, row, user: dict, *, include_photos: bool = False) -> dict:
    """Serialize a report snapshot and, optionally, its scoped photo metadata for the API."""
    can_edit, can_delete = _flags(conn, row, user)
    result = {
        "id": row["id"],
        "appointment_id": row["appointment_id"],
        "report_date": row["report_date"],
        "client_name": row["client_name_snapshot"],
        "address": row["address_snapshot"],
        "service_name": row["service_name_snapshot"],
        "start_time": row["start_time_snapshot"],
        "end_time": row["end_time_snapshot"],
        "appointment_note": row["appointment_note_snapshot"],
        "note": row["note"],
        "uploader_user_id": row["uploader_user_id"],
        "uploader_name": row["uploader_name"],
        "created_by_username": row["created_by_username"] if "created_by_username" in row.keys() else None,
        "created_by_display_name": row["created_by_display_name"] if "created_by_display_name" in row.keys() else None,
        "photo_count": row["photo_count"] if "photo_count" in row.keys() else 0,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "appointment_deleted": row["appointment_id"] is None,
        "can_edit": can_edit,
        "can_delete": can_delete,
    }
    if include_photos:
        assets = conn.execute(
            """SELECT asset_id, original_name, original_path, preview_path, thumbnail_path,
                      original_size, width, height, created_at
               FROM file_assets
               WHERE category=? AND owner_type=? AND owner_id=?
               ORDER BY created_at, asset_id""",
            (CATEGORY, OWNER_TYPE, str(row["id"])),
        ).fetchall()
        result["photos"] = [
            {
                "asset_id": asset["asset_id"],
                "original_name": asset["original_name"],
                "original_size": asset["original_size"],
                "width": asset["width"],
                "height": asset["height"],
                "created_at": asset["created_at"],
                "thumbnail_url": f"/api/work-progress/{row['id']}/photos/{asset['asset_id']}/thumbnail",
                "preview_url": f"/api/work-progress/{row['id']}/photos/{asset['asset_id']}/preview",
                "download_url": f"/api/work-progress/{row['id']}/photos/{asset['asset_id']}/download",
            }
            for asset in assets
        ]
        result["photo_count"] = len(result["photos"])
    return result


def _get_report(conn, report_id: int):
    """Load one report with creator metadata or raise a not-found API error."""
    row = conn.execute(
        """SELECT r.*, u.username AS created_by_username,
                  u.display_name AS created_by_display_name
           FROM daily_work_progress_reports r
           LEFT JOIN users u ON u.id=r.uploader_user_id
           WHERE r.id=?""",
        (report_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "工作進度不存在")
    return row


def _cleanup_assets(assets: Iterable) -> None:
    """Remove staged asset files and now-empty server-owned directories after rollback."""
    root = _upload_dir().resolve()
    for asset in reversed(list(assets)):
        cleanup_asset_paths(asset, upload_dir=root)
        for relative in (asset.original_path, asset.preview_path, asset.thumbnail_path):
            if not relative:
                continue
            parent = (root / relative).resolve().parent
            while parent != root and root in parent.parents and parent.exists():
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent


def _precheck_create(appointment_id: int) -> None:
    """不上鎖的新增前檢查（行程存在、尚無回報）；交易內會再權威檢查一次。"""
    with db_session() as conn:
        if conn.execute("SELECT 1 FROM appointments WHERE id=?", (appointment_id,)).fetchone() is None:
            raise HTTPException(404, "行事曆工作不存在")
        if conn.execute(
            "SELECT 1 FROM daily_work_progress_reports WHERE appointment_id=?", (appointment_id,)
        ).fetchone() is not None:
            raise HTTPException(409, "此工作已有工作進度回報")


def _precheck_add_photos(report_id: int, user: dict, count: int) -> None:
    """不上鎖的追加照片前檢查（存在、權限、張數上限）；交易內會再權威檢查一次。"""
    with db_session() as conn:
        row = _get_report(conn, report_id)
        can_edit, _ = _flags(conn, row, user)
        if not can_edit:
            raise HTTPException(403, "沒有新增照片的權限")
        existing = conn.execute(
            "SELECT COUNT(*) FROM file_assets WHERE category=? AND owner_type=? AND owner_id=?",
            (CATEGORY, OWNER_TYPE, str(report_id)),
        ).fetchone()[0]
        if existing + count > MAX_FILES:
            raise HTTPException(400, "每份工作進度最多保留 20 張照片")


def _prepare_uploads(uploads) -> list:
    """在開 DB 交易前平行完成驗證/縮圖（2026-09：影像處理不可佔住 SQLite 寫鎖）。"""
    try:
        return prepare_media_batch([(data, name) for data, name, _mime in uploads])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


def _store_batch(conn, report_id: int, report_date: str, uploads, prepared=None) -> list:
    """Stage every upload in a report batch and clean partial output on failure.

    prepared：與 uploads 同序的 :func:`prepare_media_batch` 結果；None 時逐張同步處理。
    """
    assets = []
    base_dir = f"work_progress/{report_date[:7]}/{report_id}"
    prepared = prepared or [None] * len(uploads)
    try:
        for (data, original_name, mime_type), media in zip(uploads, prepared):
            assets.append(store_asset(
                conn,
                category=CATEGORY,
                owner_type=OWNER_TYPE,
                owner_id=report_id,
                data=data,
                original_name=original_name,
                mime_type=mime_type,
                year_month=report_date[:7],
                base_relative_dir=base_dir,
                upload_dir=_upload_dir(),
                prepared=media,
            ))
        return assets
    except Exception:
        _cleanup_assets(assets)
        raise


def _finalize(assets: Iterable) -> None:
    """Finalize staged asset files after the database transaction commits."""
    for asset in assets:
        finalize_asset_paths(asset, upload_dir=_upload_dir())


def _history_filter(from_date: str, to_date: str, q: str) -> tuple[str, list]:
    """歷史清單與條件匯出共用的篩選：回傳 (WHERE 子句, 參數)；日期格式錯或起日晚於迄日 → 400。"""
    if from_date:
        from_date = _validate_date(from_date, "起始日期")
    if to_date:
        to_date = _validate_date(to_date, "迄止日期")
    if from_date and to_date and from_date > to_date:
        raise HTTPException(400, "起始日期不可晚於迄止日期")
    q = (q or "").strip()
    where = []
    params: list = []
    if from_date:
        where.append("r.report_date >= ?")
        params.append(from_date)
    if to_date:
        where.append("r.report_date <= ?")
        params.append(to_date)
    if q:
        like = f"%{q}%"
        where.append("(r.client_name_snapshot LIKE ? OR r.service_name_snapshot LIKE ? OR "
                     "r.address_snapshot LIKE ? OR r.note LIKE ? OR r.uploader_name LIKE ? OR "
                     "r.report_date LIKE ?)")
        params.extend([like] * 6)
    clause = " WHERE " + " AND ".join(where) if where else ""
    return clause, params


def _export_condition(from_date: str, to_date: str, q: str) -> tuple[str, list, str]:
    """條件匯出的驗證與檔名：起迄日需同時填寫，且日期區間與關鍵字至少一項；回傳 (WHERE, 參數, 檔名)。"""
    q = (q or "").strip()
    if bool(from_date) != bool(to_date):
        raise HTTPException(400, "起始日與迄止日需同時填寫")
    if not q and not from_date:
        raise HTTPException(400, "請輸入關鍵字或日期區間")
    clause, params = _history_filter(from_date, to_date, q)
    date_part = f"{from_date}~{to_date}" if from_date else ""
    return clause, params, export_filename(date_part, q)


def _export_report(conn, row) -> dict:
    """把一筆回報轉成匯出用 dict（含存在的施工照片 preview 檔路徑）。"""
    assets = conn.execute(
        """SELECT * FROM file_assets WHERE category=? AND owner_type=? AND owner_id=?
           ORDER BY created_at, asset_id""",
        (CATEGORY, OWNER_TYPE, str(row["id"])),
    ).fetchall()
    paths = []
    for asset in assets:
        try:
            path = asset_variant_path(asset, "preview", upload_dir=_upload_dir())
        except (FileNotFoundError, ValueError):
            continue
        if path.exists():
            paths.append(path)
    return {
        "report_date": row["report_date"],
        "client_name": row["client_name_snapshot"],
        "address": row["address_snapshot"],
        "service_name": row["service_name_snapshot"],
        "start_time": row["start_time_snapshot"],
        "appointment_note": row["appointment_note_snapshot"],
        "note": row["note"],
        "photo_paths": paths,
    }


@router.get("")
def list_work_progress(
    from_date: str = Query(""),
    to_date: str = Query(""),
    q: str = Query("", max_length=200),
    page: int = Query(1, ge=1, le=10000),
    page_size: int = Query(20, ge=1, le=100),
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """List historical Work Progress reports with date, keyword, and pagination filters."""
    clause, params = _history_filter(from_date, to_date, q)
    with db_session() as conn:
        count = conn.execute(
            f"SELECT COUNT(*) FROM daily_work_progress_reports r{clause}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"""SELECT r.*, u.username AS created_by_username,
                       u.display_name AS created_by_display_name,
                       COUNT(f.asset_id) AS photo_count
                FROM daily_work_progress_reports r
                LEFT JOIN users u ON u.id=r.uploader_user_id
                LEFT JOIN file_assets f ON f.category=? AND f.owner_type=? AND f.owner_id=CAST(r.id AS TEXT)
                {clause}
                GROUP BY r.id
                ORDER BY r.report_date DESC, r.id DESC
                LIMIT ? OFFSET ?""",
            [CATEGORY, OWNER_TYPE, *params, page_size, (page - 1) * page_size],
        ).fetchall()
        return {
            "items": [_report_out(conn, row, user) for row in rows],
            "total": count,
            "page": page,
            "page_size": page_size,
        }


@router.get("/kpi")
def work_progress_kpi(
    month: str = Query(""),
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """Return monthly appointment-based Work Progress completion statistics."""
    if not month:
        now = datetime.date.today()
        month = f"{now.year:04d}-{now.month:02d}"
    month = _validate_month(month)
    with db_session() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM appointments WHERE date LIKE ?", (month + "%",)
        ).fetchone()[0]
        reported = conn.execute(
            """SELECT COUNT(*) FROM daily_work_progress_reports r
               JOIN appointments a ON a.id=r.appointment_id
               WHERE a.date LIKE ?""",
            (month + "%",),
        ).fetchone()[0]
        photos = conn.execute(
            """SELECT COUNT(*) FROM file_assets f
               JOIN daily_work_progress_reports r ON r.id=CAST(f.owner_id AS INTEGER)
               WHERE f.category=? AND f.owner_type=? AND r.report_date LIKE ?""",
            (CATEGORY, OWNER_TYPE, month + "%"),
        ).fetchone()[0]
        return {
            "month": month,
            "total": total,
            "reported": reported,
            "missing": total - reported,
            "rate": round(reported / total * 100) if total else None,
            "photo_count": photos,
        }


@router.get("/export")
def export_work_progress(
    date: str = Query(...),
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """匯出指定日期的工作進度回報 xlsx（每個行程一個工作表，含施工照片）。"""
    date = _validate_date(date, "日期")
    with db_session() as conn:
        rows = conn.execute(
            """SELECT * FROM daily_work_progress_reports
               WHERE report_date=? ORDER BY (start_time_snapshot='全天') DESC, start_time_snapshot, id""",
            (date,),
        ).fetchall()
        if not rows:
            raise HTTPException(404, "該日期沒有工作進度回報")
        reports = [_export_report(conn, row) for row in rows]
    buf = build_work_progress_workbook(reports)
    return xlsx_download(buf.getvalue(), export_filename(date))


_EXPORT_ORDER = "ORDER BY r.report_date, (r.start_time_snapshot='全天') DESC, r.start_time_snapshot, r.id"


@router.get("/export/preview")
def preview_work_progress_export(
    from_date: str = Query(""),
    to_date: str = Query(""),
    q: str = Query("", max_length=200),
    page: int = Query(1, ge=1, le=10000),
    page_size: int = Query(20, ge=1, le=100),
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """條件匯出前的確認清單：總筆數、照片總數、檔名與分頁的每筆摘要（日期由舊到新）。"""
    clause, params, filename = _export_condition(from_date, to_date, q)
    with db_session() as conn:
        total, photo_total = conn.execute(
            f"""SELECT COUNT(DISTINCT r.id), COUNT(f.asset_id)
                FROM daily_work_progress_reports r
                LEFT JOIN file_assets f ON f.category=? AND f.owner_type=? AND f.owner_id=CAST(r.id AS TEXT)
                {clause}""",
            [CATEGORY, OWNER_TYPE, *params],
        ).fetchone()
        rows = conn.execute(
            f"""SELECT r.id, r.report_date, r.service_name_snapshot, r.client_name_snapshot,
                       COUNT(f.asset_id) AS photo_count
                FROM daily_work_progress_reports r
                LEFT JOIN file_assets f ON f.category=? AND f.owner_type=? AND f.owner_id=CAST(r.id AS TEXT)
                {clause}
                GROUP BY r.id
                {_EXPORT_ORDER}
                LIMIT ? OFFSET ?""",
            [CATEGORY, OWNER_TYPE, *params, page_size, (page - 1) * page_size],
        ).fetchall()
    return {
        "total": total,
        "photo_total": photo_total,
        "filename": filename,
        "page": page,
        "page_size": page_size,
        "items": [{
            "id": row["id"],
            "report_date": row["report_date"],
            "title": report_title({"service_name": row["service_name_snapshot"],
                                   "client_name": row["client_name_snapshot"]}),
            "photo_count": row["photo_count"],
        } for row in rows],
    }


@router.post("/export/jobs", status_code=202)
def start_work_progress_export_job(
    from_date: str = Query(""),
    to_date: str = Query(""),
    q: str = Query("", max_length=200),
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """開始條件匯出（精簡版）背景工作，回傳工作編號與進度。"""
    clause, params, filename = _export_condition(from_date, to_date, q)
    with db_session() as conn:
        rows = conn.execute(
            f"SELECT r.* FROM daily_work_progress_reports r{clause} {_EXPORT_ORDER}", params
        ).fetchall()
        if not rows:
            raise HTTPException(404, "沒有符合條件的工作進度回報")
        reports = [_export_report(conn, row) for row in rows]
    try:
        job = export_jobs.start_job(user["id"], filename, reports, build_work_progress_workbook,
                                 keyword=q.strip())
    except export_jobs.ExportJobBusy:
        raise HTTPException(409, "已有匯出正在進行，請等待完成或取消後再試")
    return job.to_dict()


def _own_job(job_id: str, user: dict) -> export_jobs.ExportJob:
    job = export_jobs.get_job(job_id, user["id"])
    if job is None:
        raise HTTPException(404, "匯出工作不存在或已過期")
    return job


@router.get("/export/jobs/{job_id}")
def get_work_progress_export_job(job_id: str, user: dict = Depends(require_db_perm("work-progress-view"))):
    """查詢條件匯出進度。"""
    return _own_job(job_id, user).to_dict()


@router.get("/export/jobs/{job_id}/download")
def download_work_progress_export_job(job_id: str, user: dict = Depends(require_db_perm("work-progress-view"))):
    """下載完成的條件匯出檔；送出後刪除暫存檔。"""
    job = _own_job(job_id, user)
    if job.status != "done" or job.path is None:
        raise HTTPException(409, "匯出尚未完成")
    return FileResponse(job.path, media_type=XLSX_MIME, filename=job.filename,
                        background=BackgroundTask(export_jobs.finish_download, job))


@router.delete("/export/jobs/{job_id}")
def cancel_work_progress_export_job(job_id: str, user: dict = Depends(require_db_perm("work-progress-view"))):
    """取消條件匯出並刪除暫存檔。"""
    export_jobs.cancel_job(_own_job(job_id, user))
    return {"ok": True}


@router.get("/{report_id}/export")
def export_single_work_progress(report_id: int, user: dict = Depends(require_db_perm("work-progress-view"))):
    """匯出單筆工作進度回報 xlsx（完整版）。"""
    with db_session() as conn:
        row = _get_report(conn, report_id)
        report = _export_report(conn, row)
    buf = build_work_progress_workbook([report])
    return xlsx_download(buf.getvalue(), export_filename(row["report_date"], row["client_name_snapshot"] or ""))


@router.get("/{report_id}")
def get_work_progress(report_id: int, user: dict = Depends(require_db_perm("work-progress-view"))):
    """Return one complete Work Progress report with its scoped photos."""
    with db_session() as conn:
        row = _get_report(conn, report_id)
        return _report_out(conn, row, user, include_photos=True)


@router.post("", status_code=201)
def create_work_progress(
    appointment_id: int = Form(...),
    uploader_name: str | None = Form(None),
    note: str = Form(""),
    files: list[UploadFile] | None = File(None),
    user: dict = Depends(require_db_perm("work-progress-create")),
):
    """Create one appointment-bound report and atomically stage any supplied photos."""
    uploader_name = _validate_uploader_name(
        user.get("display_name") or user.get("username") or ""
        if uploader_name is None
        else uploader_name
    )
    note = _validate_note(note)
    uploads = _read_image_uploads(files, allow_empty=True)
    prepared = None
    if uploads:
        # 先做不上鎖的快速檢查，避免對必定失敗的請求白做影像處理；交易內仍會再檢查一次。
        _precheck_create(appointment_id)
        prepared = _prepare_uploads(uploads)
    assets = []
    committed = False
    with db_session() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            appointment = conn.execute(
                """SELECT a.*, s.name AS service_name
               FROM appointments a LEFT JOIN service_types s ON s.id=a.service_type_id
               WHERE a.id=?""",
                (appointment_id,),
            ).fetchone()
            if appointment is None:
                raise HTTPException(404, "行事曆工作不存在")
            report_date = _validate_date(appointment["date"], "工作日期")
            try:
                cur = conn.execute(
                    """INSERT INTO daily_work_progress_reports
                   (appointment_id, report_date, uploader_user_id, uploader_name, note,
                    client_name_snapshot, address_snapshot, service_name_snapshot,
                    start_time_snapshot, end_time_snapshot, appointment_note_snapshot)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        appointment_id, report_date, user["id"], uploader_name,
                        note, appointment["client_name"], appointment["address"] or "",
                        appointment["service_name"] or "",
                        "全天" if appointment["all_day"] else (appointment["start_time"] or ""),
                        appointment["end_time"] or "", appointment["note"] or "",
                    ),
                )
            except sqlite3.IntegrityError as exc:
                if "daily_work_progress_reports.appointment_id" in str(exc) or "UNIQUE constraint" in str(exc):
                    raise HTTPException(409, "此工作已有工作進度回報") from exc
                raise
            report_id = cur.lastrowid
            assets = _store_batch(conn, report_id, report_date, uploads, prepared)
            conn.commit()
            committed = True
            _finalize(assets)
            row = _get_report(conn, report_id)
            return _report_out(conn, row, user, include_photos=True)
        except HTTPException:
            if not committed:
                conn.rollback()
                _cleanup_assets(assets)
            raise
        except ValueError as exc:
            if not committed:
                conn.rollback()
                _cleanup_assets(assets)
            raise HTTPException(400, str(exc)) from exc
        except Exception:
            if not committed:
                conn.rollback()
                _cleanup_assets(assets)
            raise


@router.patch("/{report_id}")
async def update_work_progress(
    report_id: int,
    request: Request,
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """Update only report-owned display name and progress note fields."""
    try:
        body = WorkProgressNoteUpdate.model_validate(await request.json())
    except Exception as exc:
        raise HTTPException(400, "工作進度編輯資料格式錯誤") from exc
    if body.note is None and body.uploader_name is None:
        raise HTTPException(400, "至少提供回報人或工作進度備註")
    # 2026-09：SQLite 交易（BEGIN IMMEDIATE 可能等鎖）不可在 event loop 上執行
    return await run_in_threadpool(_apply_note_update, report_id, user, body)


def _apply_note_update(report_id: int, user: dict, body: WorkProgressNoteUpdate) -> dict:
    """工作進度文字欄位更新的同步主體（threadpool 執行）。"""
    with db_session() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = _get_report(conn, report_id)
            can_edit, _ = _flags(conn, row, user)
            if not can_edit:
                raise HTTPException(403, "沒有編輯此工作進度的權限")
            uploader_name = row["uploader_name"] if body.uploader_name is None else _validate_uploader_name(body.uploader_name)
            note = row["note"] if body.note is None else _validate_note(body.note)
            conn.execute(
                "UPDATE daily_work_progress_reports SET uploader_name=?, note=?, updated_at=datetime('now','localtime') WHERE id=?",
                (uploader_name, note, report_id),
            )
            conn.commit()
            return _report_out(conn, _get_report(conn, report_id), user, include_photos=True)
        except HTTPException:
            conn.rollback()
            raise


@router.post("/{report_id}/photos")
def add_work_progress_photos(
    report_id: int,
    files: list[UploadFile] | None = File(None),
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """Append a validated photo batch to an existing report atomically."""
    uploads = _read_image_uploads(files)
    _precheck_add_photos(report_id, user, len(uploads))
    prepared = _prepare_uploads(uploads)
    assets = []
    committed = False
    with db_session() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = _get_report(conn, report_id)
            can_edit, _ = _flags(conn, row, user)
            if not can_edit:
                raise HTTPException(403, "沒有新增照片的權限")
            existing_count = conn.execute(
                """SELECT COUNT(*) FROM file_assets
               WHERE category=? AND owner_type=? AND owner_id=?""",
                (CATEGORY, OWNER_TYPE, str(report_id)),
            ).fetchone()[0]
            if existing_count + len(uploads) > MAX_FILES:
                raise HTTPException(400, "每份工作進度最多保留 20 張照片")
            assets = _store_batch(conn, report_id, row["report_date"], uploads, prepared)
            conn.execute(
                "UPDATE daily_work_progress_reports SET updated_at=datetime('now','localtime') WHERE id=?",
                (report_id,),
            )
            conn.commit()
            committed = True
            _finalize(assets)
            return _report_out(conn, _get_report(conn, report_id), user, include_photos=True)
        except HTTPException:
            if not committed:
                conn.rollback()
                _cleanup_assets(assets)
            raise
        except ValueError as exc:
            if not committed:
                conn.rollback()
                _cleanup_assets(assets)
            raise HTTPException(400, str(exc)) from exc
        except Exception:
            if not committed:
                conn.rollback()
                _cleanup_assets(assets)
            raise


def _restore_staged_deletions(staged: list[tuple[Path, Path]]) -> None:
    """Best-effort restore every staged file and report all restore failures."""
    errors: list[tuple[Path, Path, Exception]] = []
    for source, backup in reversed(staged):
        try:
            source.parent.mkdir(parents=True, exist_ok=True)
            if backup.exists():
                os.replace(backup, source)
        except Exception as exc:
            errors.append((source, backup, exc))
    if errors:
        details = "; ".join(f"{source} <- {backup}: {exc}" for source, backup, exc in errors)
        raise OSError(f"failed to restore {len(errors)} staged file(s): {details}") from errors[0][2]


def _stage_asset_deletions(assets: Iterable) -> tuple[Path, list[tuple[Path, Path]]]:
    """Move asset variants into a private staging directory before DB commit."""
    root = _upload_dir().resolve()
    staging = root / f".wpr-delete-{uuid.uuid4().hex}"
    staged: list[tuple[Path, Path]] = []
    try:
        for asset in assets:
            for variant in ("original", "preview", "thumbnail"):
                try:
                    source = asset_variant_path(asset, variant, upload_dir=root)
                except (FileNotFoundError, ValueError):
                    continue
                if not source.exists():
                    continue
                backup = staging / str(asset["asset_id"]) / source.name
                backup.parent.mkdir(parents=True, exist_ok=True)
                os.replace(source, backup)
                staged.append((source, backup))
        return staging, staged
    except Exception as exc:
        try:
            _restore_staged_deletions(staged)
        except Exception as restore_exc:
            raise RuntimeError(f"photo deletion staging recovery required: {staging}") from restore_exc
        shutil.rmtree(staging, ignore_errors=True)
        raise exc


def _finish_staged_deletions(staging: Path, staged: list[tuple[Path, Path]]) -> None:
    """Finalize a committed deletion and remove empty source directories."""
    root = _upload_dir().resolve()
    shutil.rmtree(staging, ignore_errors=True)
    for source, _backup in staged:
        parent = source.parent
        while parent != root and root in parent.parents and parent.exists():
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent


def _delete_assets_atomically(conn, report_id: int, assets: list) -> None:
    """Delete validated asset rows and files as one recoverable mutation."""
    staging = None
    staged: list[tuple[Path, Path]] = []
    try:
        staging, staged = _stage_asset_deletions(assets)
        placeholders = ",".join("?" for _ in assets)
        conn.execute(
            f"DELETE FROM file_assets WHERE category=? AND owner_type=? AND owner_id=? AND asset_id IN ({placeholders})",
            [CATEGORY, OWNER_TYPE, str(report_id), *[asset["asset_id"] for asset in assets]],
        )
        conn.execute(
            "UPDATE daily_work_progress_reports SET updated_at=datetime('now','localtime') WHERE id=?",
            (report_id,),
        )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        try:
            _restore_staged_deletions(staged)
        except Exception as restore_exc:
            raise RuntimeError(f"photo deletion recovery staging preserved: {staging}") from restore_exc
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        raise exc
    _finish_staged_deletions(staging, staged)


@router.post("/{report_id}/photos/batch-delete")
def batch_delete_work_progress_photos(
    report_id: int,
    body: WorkProgressPhotoBatchDeleteRequest,
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """Delete one report-scoped photo batch with all validation before mutation."""
    if any(not ASSET_ID_RE.fullmatch(asset_id) for asset_id in body.asset_ids):
        raise HTTPException(404, "照片不存在")
    with db_session() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = _get_report(conn, report_id)
            can_edit, _ = _flags(conn, row, user)
            if not can_edit:
                raise HTTPException(403, "沒有刪除照片的權限")
            placeholders = ",".join("?" for _ in body.asset_ids)
            assets = conn.execute(
                f"""SELECT * FROM file_assets
                WHERE category=? AND owner_type=? AND owner_id=?
                  AND asset_id IN ({placeholders})""",
                [CATEGORY, OWNER_TYPE, str(report_id), *body.asset_ids],
            ).fetchall()
            by_id = {asset["asset_id"]: asset for asset in assets}
            if len(by_id) != len(body.asset_ids):
                raise HTTPException(404, "照片不存在")
            ordered_assets = [by_id[asset_id] for asset_id in body.asset_ids]
            _delete_assets_atomically(conn, report_id, ordered_assets)
            remaining = conn.execute(
                "SELECT COUNT(*) FROM file_assets WHERE category=? AND owner_type=? AND owner_id=?",
                (CATEGORY, OWNER_TYPE, str(report_id)),
            ).fetchone()[0]
            return {"ok": True, "deleted_count": len(ordered_assets), "remaining_count": remaining}
        except HTTPException:
            conn.rollback()
            raise


@router.delete("/{report_id}/photos/{asset_id}")
def delete_work_progress_photo(
    report_id: int,
    asset_id: str,
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """Delete one photo only after verifying report scope and edit permission."""
    if not ASSET_ID_RE.fullmatch(asset_id):
        raise HTTPException(404, "照片不存在")
    with db_session() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = _get_report(conn, report_id)
            can_edit, _ = _flags(conn, row, user)
            if not can_edit:
                raise HTTPException(403, "沒有刪除照片的權限")
            asset = conn.execute(
                """SELECT * FROM file_assets
               WHERE asset_id=? AND category=? AND owner_type=? AND owner_id=?""",
                (asset_id, CATEGORY, OWNER_TYPE, str(report_id)),
            ).fetchone()
            if asset is None:
                raise HTTPException(404, "照片不存在")
            _delete_assets_atomically(conn, report_id, [asset])
        except HTTPException:
            conn.rollback()
            raise
    return {"ok": True, "asset_id": asset_id}


@router.delete("/{report_id}")
def delete_work_progress(
    report_id: int,
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """Delete a report and all of its scoped media files."""
    assets = []
    with db_session() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = _get_report(conn, report_id)
            _, can_delete = _flags(conn, row, user)
            if not can_delete:
                raise HTTPException(403, "沒有刪除此工作進度的權限")
            assets = conn.execute(
                """SELECT * FROM file_assets
               WHERE category=? AND owner_type=? AND owner_id=?""",
                (CATEGORY, OWNER_TYPE, str(report_id)),
            ).fetchall()
            conn.execute("DELETE FROM file_assets WHERE category=? AND owner_type=? AND owner_id=?",
                         (CATEGORY, OWNER_TYPE, str(report_id)))
            conn.execute("DELETE FROM daily_work_progress_reports WHERE id=?", (report_id,))
            conn.commit()
        except HTTPException:
            conn.rollback()
            raise
    for asset in assets:
        delete_asset_files(asset, upload_dir=_upload_dir())
    return {"ok": True, "id": report_id}


@router.get("/{report_id}/photos/{asset_id}/{variant}")
def read_work_progress_photo(
    report_id: int,
    asset_id: str,
    variant: str,
    user: dict = Depends(require_db_perm("work-progress-view")),
):
    """Serve one authenticated thumbnail, preview, or original download."""
    if not ASSET_ID_RE.fullmatch(asset_id) or variant not in {"thumbnail", "preview", "download"}:
        raise HTTPException(404, "照片不存在")
    actual_variant = "original" if variant == "download" else variant
    with db_session() as conn:
        report = conn.execute(
            "SELECT id FROM daily_work_progress_reports WHERE id=?", (report_id,)
        ).fetchone()
        if report is None:
            raise HTTPException(404, "工作進度不存在")
        asset = conn.execute(
            """SELECT * FROM file_assets
               WHERE asset_id=? AND category=? AND owner_type=? AND owner_id=?""",
            (asset_id, CATEGORY, OWNER_TYPE, str(report_id)),
        ).fetchone()
        if asset is None:
            raise HTTPException(404, "照片不存在")
        try:
            path = asset_variant_path(asset, actual_variant, upload_dir=_upload_dir())
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(404, "照片變體不存在") from exc
        if not path.exists():
            raise HTTPException(404, "照片檔案遺失")
        kwargs = {
            "media_type": asset_media_type(asset, actual_variant),
            "headers": {"Cache-Control": "private, max-age=86400"},
        }
        if variant == "download":
            kwargs.update(filename=asset["original_name"] or "photo", content_disposition_type="attachment")
        return FileResponse(path, **kwargs)
