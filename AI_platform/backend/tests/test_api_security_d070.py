"""
D-070：版控擋 .env 的所有副本、API 說明頁（會載入 CDN 程式）預設關閉（只用 Mock，不連外）

T-70-01 兩個 .gitignore 都擋 .env.*（例如 setup.bat 匯入時產生的 .env.bak-日期），但 .env.example 照常進版控；
        電腦上有 git 時，再用 git check-ignore 實際確認
T-70-02 /docs、/redoc、/openapi.json 預設關閉（404）；設定值預設為 False
"""

import shutil
import subprocess
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings, settings
from app.main import app

REPO_ROOT = Path(__file__).resolve().parents[3]
GITIGNORES = (REPO_ROOT / ".gitignore", REPO_ROOT / "AI_platform" / ".gitignore")


def _lines(path: Path) -> list:
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]


# ---------------------------------------------------------------------------
# T-70-01 .env 的副本不進版控
# ---------------------------------------------------------------------------
def test_gitignore_blocks_env_copies_t70_01():
    for gi in GITIGNORES:
        lines = _lines(gi)
        assert ".env" in lines, gi
        assert ".env.*" in lines, gi
        assert "!.env.example" in lines, gi
        # 例外要寫在 .env.* 之後才有效
        assert lines.index("!.env.example") > lines.index(".env.*"), gi


@pytest.mark.skipif(shutil.which("git") is None or not (REPO_ROOT / ".git").exists(), reason="這台電腦沒有 git 或不是 git 專案")
def test_git_check_ignore_env_backup_t70_01b():
    git = shutil.which("git")

    def ignored(rel: str) -> bool:
        proc = subprocess.run(
            [git, "-C", str(REPO_ROOT), "check-ignore", "-q", "--no-index", rel],
            capture_output=True,
        )
        return proc.returncode == 0

    assert ignored("AI_platform/.env") is True
    assert ignored("AI_platform/.env.bak-20261212-120000") is True
    assert ignored("AI_platform/.env.old") is True
    assert ignored(".env.backup") is True
    assert ignored("AI_platform/.env.example") is False


# ---------------------------------------------------------------------------
# T-70-02 API 說明頁預設關閉
# ---------------------------------------------------------------------------
def test_api_docs_disabled_by_default_setting_t70_02a():
    assert Settings.model_fields["API_DOCS_ENABLED"].default is False


@pytest.mark.asyncio
@pytest.mark.skipif(settings.API_DOCS_ENABLED, reason=".env 開了 API_DOCS_ENABLED=true")
async def test_api_docs_pages_disabled_t70_02():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/redoc")).status_code == 404
        assert (await client.get("/openapi.json")).status_code == 404
        # API 本身照常
        assert (await client.get("/api/health")).status_code == 200
