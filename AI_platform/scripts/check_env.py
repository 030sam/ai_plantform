"""
環境檢查腳本：檢查 Python、Node、npm 是否存在且版本符合要求
零相依：僅使用 Python 內建標準庫
"""
import sys
import subprocess
import re

MIN_PYTHON = (3, 10)
MIN_NODE = 18
MIN_NPM = 9

def check_python() -> bool:
    v = sys.version_info
    v_str = f"{v.major}.{v.minor}.{v.micro}"
    if (v.major, v.minor) >= MIN_PYTHON:
        print(f"   [OK] Python {v_str}")
        return True
    else:
        print(f"   [FAIL] Python 版本過低: {v_str} (需要 >= {MIN_PYTHON[0]}.{MIN_PYTHON[1]})")
        return False

def check_node() -> bool:
    try:
        res = subprocess.run(["node", "-v"], capture_output=True, text=True, check=True)
        v_str = res.stdout.strip()
        match = re.search(r'v(\d+)', v_str)
        if match and int(match.group(1)) >= MIN_NODE:
            print(f"   [OK] Node.js {v_str}")
            return True
        else:
            print(f"   [FAIL] Node.js 版本過低: {v_str} (需要 >= v{MIN_NODE})")
            return False
    except Exception:
        print("   [FAIL] 找不到 Node.js。請確認 Node.js 已安裝並加入 PATH。")
        return False

def check_npm() -> bool:
    try:
        res = subprocess.run(["npm.cmd", "-v"], capture_output=True, text=True, check=True)
        v_str = res.stdout.strip()
        match = re.search(r'^(\d+)', v_str)
        if match and int(match.group(1)) >= MIN_NPM:
            print(f"   [OK] npm {v_str}")
            return True
        else:
            print(f"   [FAIL] npm 版本過低: {v_str} (需要 >= {MIN_NPM})")
            return False
    except Exception:
        print("   [FAIL] 找不到 npm。請確認 npm 已安裝並加入 PATH。")
        return False

def main() -> int:
    print(">> 呼叫檔案：scripts\\check_env.py")
    ok1 = check_python()
    ok2 = check_node()
    ok3 = check_npm()
    
    if ok1 and ok2 and ok3:
        print("   環境檢查全數通過。")
        return 0
    else:
        print("   環境檢查失敗，請依上述提示安裝或設定對應軟體。")
        return 1

if __name__ == "__main__":
    sys.exit(main())
