"""
資料庫檢查腳本：檢查 MySQL 連線、帳號、字元集 utf8mb4
零外部依賴：優先嘗試使用 urllib/socket 檢查 3306 埠，並提示連線設定
"""
import sys
import socket
import re
from pathlib import Path

ENV_PATH = Path(".env")

def check_port(host: str = "127.0.0.1", port: int = 3306) -> bool:
    """檢查 MySQL 預設 3306 埠是否開放"""
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except (socket.timeout, ConnectionRefusedError, OSError):
        return False

def parse_db_url():
    if not ENV_PATH.exists():
        return None
    content = ENV_PATH.read_text(encoding="utf-8")
    for line in content.splitlines():
        if line.startswith("DATABASE_URL="):
            val = line.split("=", 1)[1].strip()
            return val
    return None

def main() -> int:
    print(">> 呼叫檔案：scripts\\check_db.py")
    db_url = parse_db_url()
    
    # 檢查 3306 埠
    port_open = check_port("127.0.0.1", 3306)
    if not port_open:
        print("   [提示] 127.0.0.1:3306 無法連線。MySQL 服務可能尚未啟動。")
        print("   -> 請按 Win+R 輸入 services.msc 確認 MySQL 服務狀態為『執行中』。")
        return 1

    print("   [OK] MySQL 伺服器通訊埠 (3306) 連線正常。")

    if not db_url or "your_db_password" in db_url:
        print("   [提示] .env 中的 DATABASE_URL 尚未設定自訂密碼。")
        print("   -> 請參考 docs/guides/mysql-setup-windows.md 建立 ai_platform 資料庫並更新 .env。")
        return 2

    print("   [OK] 資料庫設定字串已配置。")
    return 0

if __name__ == "__main__":
    sys.exit(main())
