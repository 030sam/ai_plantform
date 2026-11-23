"""
.env 初始化腳本：產生 .env 與 Fernet Master Key
零外部依賴：利用標準庫 base64 與 os.urandom 生成 URL-safe 32-byte Fernet 相容金鑰
"""
import os
import shutil
import base64
import sys
from pathlib import Path

ENV_PATH = Path(".env")
ENV_EXAMPLE_PATH = Path(".env.example")

def generate_fernet_key() -> str:
    """產生標準 32-byte URL-safe base64 編碼金鑰 (等同 Fernet.generate_key())"""
    return base64.urlsafe_b64encode(os.urandom(32)).decode()

def main() -> int:
    print(">> 呼叫檔案：scripts\\init_env.py")
    
    if not ENV_PATH.exists():
        if not ENV_EXAMPLE_PATH.exists():
            print("   [FAIL] 找不到 .env.example 範本檔案。")
            return 1
        print("   .env 不存在，從 .env.example 建立新設定檔...")
        shutil.copy(ENV_EXAMPLE_PATH, ENV_PATH)
    
    # 讀取現有 .env
    with open(ENV_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    
    # 檢查是否有 FERNET_MASTER_KEY
    key_line = None
    for line in content.splitlines():
        if line.startswith("FERNET_MASTER_KEY="):
            key_line = line
            break
            
    if not key_line or key_line.strip() == "FERNET_MASTER_KEY=":
        new_key = generate_fernet_key()
        print("\n" + "=" * 60)
        print("  【重要安全警報：Master Key 已首次生成】")
        print(f"  金鑰內容: {new_key}")
        print("  注意：此金鑰遺失 = 資料庫中所有 API Key 均無法解密！")
        print("  請務必將此金鑰複製一份保存於安全的離線處備份。")
        print("=" * 60 + "\n")
        
        if key_line:
            content = content.replace("FERNET_MASTER_KEY=", f"FERNET_MASTER_KEY={new_key}")
        else:
            content += f"\nFERNET_MASTER_KEY={new_key}\n"
            
        with open(ENV_PATH, "w", encoding="utf-8") as f:
            f.write(content)
        print("   [OK] 新 Master Key 已寫入 .env。")
    else:
        print("   [OK] .env 與 Master Key 已設定完畢。")
        
    return 0

if __name__ == "__main__":
    sys.exit(main())
