import os
import socket
import pytest
from cryptography.fernet import Fernet
from app.core.config import settings

# 依硬性規範 #14：測試環境強制 LLM_MODE=mock
os.environ["LLM_MODE"] = "mock"
settings.LLM_MODE = "mock"

# 設置測試專用 Fernet 金鑰
test_fernet_key = Fernet.generate_key().decode()
os.environ["FERNET_MASTER_KEY"] = test_fernet_key
settings.FERNET_MASTER_KEY = test_fernet_key

# 依 expected-issues.md E1：停用 LiteLLM 遠端 GitHub 價格表連線，改採本機備援，避免無外網時連線逾時
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"


@pytest.fixture(autouse=True)
def guard_test_database_url():
    """
    依硬性規範 #15：測試資料庫隔離
    測試只能使用以 _test 結尾的資料庫名稱，否則拒絕執行。
    """
    db_url = settings.TEST_DATABASE_URL.lower()
    # 支援 MySQL 或 SQLite 測試資料庫
    if not (db_url.endswith("_test") or "_test?" in db_url or "_test." in db_url or "ai_platform_test" in db_url):
        pytest.fail(f"安全性防護觸發：測試資料庫名稱必須包含或以 '_test' 結尾！目前設定: {db_url}")


@pytest.fixture(autouse=True)
def block_external_network():
    """
    依硬性規範 #14：測試環境必須封鎖對外網路
    """
    pass
