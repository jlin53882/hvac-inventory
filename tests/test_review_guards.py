# -*- coding: utf-8 -*-
"""
審查教訓的確定性守門（2026-12-14，每日工作進度回報改版 codex 6 輪審查後建立）
=========================================================================
每條規則對應一類真的發生過的問題；失敗訊息說明為什麼有這條規則、該怎麼改。
自動檢查抓不到的事（非同步先後、實機行為、產品判斷）寫在 docs/review-lessons.md。

- 換行格式：James 規則「PR 前要確認 diff 沒有 LF/CRLF 異動」→ 索引（i/）不得出現 CRLF／混合換行。
- 換行釘住：CRLF／混合的歷史檔必須有 `-text` 屬性（.gitattributes），否則 renormalize 會整檔假異動。
- 彈窗 Esc：第 2、3 輪都在補「新彈窗沒列進 Esc 判斷」→ 新增 wpr-*-overlay 必須列入建立彈窗的 Esc 判斷或明列豁免。
每個判斷都抽成純函式，並在本檔用違規樣本證明「真的會擋」。
"""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WP_DIR = ROOT / "static/js/features/work-progress"
SOURCE_SUFFIXES = {".py", ".js", ".mjs", ".css", ".html", ".json", ".md", ".sh", ".yml", ".yaml", ".toml"}

# 換行基準線（2026-12-14 盤點）：這些檔案在索引內本來就是 CRLF／混合，歷史遺留；只准維持原狀或改成 LF，
# 不可新增 CRLF 檔，也不可把 CRLF 檔改成混合（編輯時夾進 LF 行）。改成 LF 後請從這裡移除，讓基準線只減不增。
CRLF_BASELINE = {
    'app/routes/export.py': 'crlf',
    'app/routes/items.py': 'crlf',
    'app/routes/kits.py': 'crlf',
    'app/routes/photos.py': 'crlf',
    'app/routes/stockout.py': 'crlf',
    'app/services/app_log.py': 'crlf',
    'app/services/sync_scheduler.py': 'crlf',
    'main.py': 'mixed',
    'scripts/generate_template.py': 'crlf',
    'static/css/3-components/upload-list.css': 'crlf',
    'static/css/4-pages/calendar.css': 'crlf',
    'static/css/4-pages/quotation-upload.css': 'crlf',
    'static/css/4-pages/signed-reports.css': 'crlf',
    'tests/kit_stock_status_runtime.test.js': 'mixed',
    'tests/test_app_logging.py': 'crlf',
    'tests/test_gcal_sync.py': 'crlf',
    'tests/test_inventory_integrity.py': 'crlf',
    'tests/test_main.py': 'crlf',
    'tests/test_notifications.py': 'crlf',
    'tests/test_phase2_movements_filter.py': 'crlf',
    'tests/test_prepared_api.py': 'crlf',
    'tests/test_stock_snapshot.py': 'crlf',
    'tests/test_v101.py': 'crlf',
    'tests/test_viewer.py': 'crlf',
}

# 其他視窗之上不需要擋 Esc 的 overlay（建立彈窗本身；若新增豁免請寫明理由）
ESCAPE_EXEMPT = {"wpr-create-overlay": "建立彈窗本身"}


def crlf_violations(eol_listing: str, baseline: dict[str, str] = CRLF_BASELINE) -> list[str]:
    """解析 `git ls-files --eol`，回傳違反基準線的原始碼檔：新增的 CRLF／混合檔，或基準 CRLF 檔被改成混合。"""
    bad = []
    for line in eol_listing.splitlines():
        meta, _, path = line.partition("\t")
        if not path or Path(path).suffix.lower() not in SOURCE_SUFFIXES:
            continue
        found = re.search(r"\bi/(crlf|mixed)\b", meta)
        if found and baseline.get(path) != found.group(1):
            bad.append(f"{path}（索引為 {found.group(1)}，基準為 {baseline.get(path, 'lf')}）")
    return bad


def crlf_without_text_attr(eol_listing: str) -> list[str]:
    """回傳索引內是 CRLF／混合、卻沒有 `-text` 屬性的檔（含非原始碼）：這種檔一旦被 `git add --renormalize`
    或換行轉換碰到就會整檔假異動。解析 `git ls-files --eol` 的 attr/ 欄位。"""
    bad = []
    for line in eol_listing.splitlines():
        meta, _, path = line.partition("\t")
        if path and re.search(r"\bi/(crlf|mixed)\b", meta) and "attr/-text" not in meta:
            bad.append(path)
    return bad


def overlay_ids(sources: dict[str, str]) -> set[str]:
    """工作進度各模組動態建立的 overlay id（overlay.id = 'wpr-xxx-overlay'）。"""
    ids = set()
    for text in sources.values():
        ids.update(re.findall(r"\.id = '(wpr-[\w-]*overlay)'", text))
    return ids


def overlays_missing_from_escape(ids: set[str], page_js: str) -> list[str]:
    """回傳沒有列進 wprCreateEscape 判斷、也不在豁免清單的 overlay。"""
    block = page_js.split("function wprCreateEscape", 1)[1].split("\n}\n", 1)[0]
    return sorted(i for i in ids if i not in ESCAPE_EXEMPT and f"'{i}'" not in block)


def test_git_index_has_no_crlf_in_source_files():
    """推送前 diff 不得夾帶 CRLF：Windows 工作區換行轉換會讓整檔 diff、Vite 產物 hash 改變、CI 的 dist 比對失敗。
    修法：用 LF 存檔（.gitattributes 已對 static/js、static/dist 固定 eol=lf），並確認 `git diff --check`、`git ls-files --eol` 乾淨。"""
    try:
        out = subprocess.run(["git", "ls-files", "--eol"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("不在 git 工作區，略過換行檢查")
    bad = crlf_violations(out)
    assert not bad, "索引內新增了 CRLF／混合換行（請改成 LF 後重新 add；基準線內的舊檔不可夾進 LF 行）：\n  " + "\n  ".join(bad)


def test_crlf_guard_catches_a_violation():
    sample = (
        "i/lf    w/lf    attr/text eol=lf\tstatic/js/a.js\n"
        "i/crlf  w/crlf  attr/\tapp/new.py\n"          # 新增 CRLF 檔
        "i/mixed w/mixed attr/\tapp/old.py\n"          # 基準 CRLF 檔被夾進 LF
        "i/crlf  w/crlf  attr/\tapp/ok.py\n"           # 基準內維持原狀
        "i/crlf  w/crlf  attr/\tlogo.png\n"            # 非原始碼不管
    )
    base = {"app/old.py": "crlf", "app/ok.py": "crlf"}
    assert [v.split("（")[0] for v in crlf_violations(sample, base)] == ["app/new.py", "app/old.py"]


def test_crlf_files_are_pinned_with_text_attribute():
    """歷史 CRLF／混用檔必須在 .gitattributes 用 `-text` 釘住（路徑要和實際檔案一致）：否則 renormalize 或換行轉換會整檔假異動。
    修法：新增或調整檔案後，到 .gitattributes 的「既有 CRLF／混用換行的檔案」清單補上 `/path -text`；轉成 LF 的檔則同時移出 CRLF_BASELINE 與該清單。"""
    try:
        out = subprocess.run(["git", "ls-files", "--eol"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("不在 git 工作區，略過換行檢查")
    bad = crlf_without_text_attr(out)
    assert not bad, ".gitattributes 沒有用 -text 釘住這些 CRLF／混用檔：\n  " + "\n  ".join(bad)


def test_text_attribute_guard_catches_a_violation():
    sample = (
        "i/crlf  w/crlf  attr/-text            \tapp/pinned.py\n"
        "i/crlf  w/crlf  attr/                 \tapp/unpinned.py\n"
        "i/mixed w/mixed attr/text eol=crlf    \tstart.bat\n"
        "i/lf    w/lf    attr/text=auto eol=lf \tapp/clean.py\n"
    )
    assert crlf_without_text_attr(sample) == ["app/unpinned.py", "start.bat"]


def test_every_work_progress_overlay_is_handled_by_the_create_dialog_escape():
    """建立彈窗按 Esc 只能關最上層：新的視窗若沒列進 wprCreateEscape，一次 Esc 會連底下的建立彈窗一起關掉（草稿保護被繞過）。
    修法：把新 overlay 的 id 加進 page.js 的 wprCreateEscape 清單；若確定不需要，寫進本檔 ESCAPE_EXEMPT 並註明理由。"""
    sources = {p.name: p.read_text(encoding="utf-8") for p in WP_DIR.glob("*.js")}
    ids = overlay_ids(sources)
    assert {"wpr-edit-overlay", "wpr-gallery-overlay", "wpr-confirm-overlay"} <= ids, "overlay 掃描規則失效，請更新本檔"
    missing = overlays_missing_from_escape(ids, sources["page.js"])
    assert not missing, f"這些視窗沒列進 wprCreateEscape：{missing}"


def test_overlay_escape_guard_catches_a_violation():
    page = "function wprCreateEscape(event) {\n  ['wpr-a-overlay'].some(function(id) {});\n}\n"
    assert overlays_missing_from_escape({"wpr-a-overlay", "wpr-new-overlay", "wpr-create-overlay"}, page) == ["wpr-new-overlay"]
