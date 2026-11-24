import re
from typing import Dict, Any, Optional


def parse_and_validate_mysql_version(version_str: str) -> Dict[str, Any]:
    """
    MySQL 版本解析與相容性檢查 (T-22, P1-24)
    支援傳統語義化版本 (如 8.0.36, 8.4.0) 與 Oracle Innovation 年.月版本 (如 26.10.0, 27.1.0)。
    不假設主版本必須為 8 或 9；無法解析時回報警告而非崩潰。
    """
    if not version_str or not isinstance(version_str, str):
        return {
            "valid": False,
            "raw": version_str,
            "is_innovation": False,
            "major": None,
            "minor": None,
            "patch": None,
            "warning": "未提供有效的版本字串",
        }

    # 匹配數字開頭的版本模式，例如 26.10.0-commercial, 8.4.13, 9.7.4
    m = re.search(r"^(\d+)\.(\d+)(?:\.(\d+))?", version_str.strip())
    if not m:
        return {
            "valid": True,  # 寬容處理，不讓非典型版本阻擋運行
            "raw": version_str,
            "is_innovation": False,
            "major": None,
            "minor": None,
            "patch": None,
            "warning": f"無法精確解析版本格式: '{version_str}'，請確認是否為 MySQL 相容實體",
        }

    major = int(m.group(1))
    minor = int(m.group(2))
    patch = int(m.group(3)) if m.group(3) else 0

    # 判斷是否為 Innovation 版 (Oracle 自 2024 年後採 24.x, 25.x, 26.x 年.月格式)
    is_innovation = major >= 24

    return {
        "valid": True,
        "raw": version_str,
        "is_innovation": is_innovation,
        "major": major,
        "minor": minor,
        "patch": patch,
        "warning": None,
    }
