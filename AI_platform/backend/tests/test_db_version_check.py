import pytest
from app.core.db_version import parse_and_validate_mysql_version


def test_db_version_check_t22():
    """
    T-22: 資料庫版本檢查測試
    - 8.4.13, 9.7.4, 26.10.0 皆通過
    - 支援 Oracle Innovation 版本 (例如 26.10.0)
    - 格式無法精確解析時發出警告而非崩潰
    - 絕不寫死要求主版本必須為 8
    """
    # 1. 傳統 LTS / 8.x 版本
    res_8 = parse_and_validate_mysql_version("8.4.13")
    assert res_8["valid"] is True
    assert res_8["major"] == 8
    assert res_8["minor"] == 4
    assert res_8["patch"] == 13
    assert res_8["is_innovation"] is False
    assert res_8["warning"] is None

    # 2. 9.x 版本
    res_9 = parse_and_validate_mysql_version("9.7.4")
    assert res_9["valid"] is True
    assert res_9["major"] == 9
    assert res_9["minor"] == 7
    assert res_9["patch"] == 4
    assert res_9["is_innovation"] is False
    assert res_9["warning"] is None

    # 3. Oracle Innovation 版本 26.10.0
    res_26 = parse_and_validate_mysql_version("26.10.0")
    assert res_26["valid"] is True
    assert res_26["major"] == 26
    assert res_26["minor"] == 10
    assert res_26["patch"] == 0
    assert res_26["is_innovation"] is True
    assert res_26["warning"] is None

    # 4. 包含 commercial 或 build 後綴之版本
    res_suffix = parse_and_validate_mysql_version("26.10.0-commercial")
    assert res_suffix["valid"] is True
    assert res_suffix["major"] == 26
    assert res_suffix["minor"] == 10
    assert res_suffix["patch"] == 0
    assert res_suffix["is_innovation"] is True

    # 5. 非標準 / 無法解析之字串：發出警告但不崩潰 (valid=True 寬容處理)
    res_malformed = parse_and_validate_mysql_version("custom-mysql-fork-vX")
    assert res_malformed["valid"] is True
    assert res_malformed["warning"] is not None
    assert "無法精確解析版本格式" in res_malformed["warning"]
    assert res_malformed["major"] is None

    # 6. 空字串或 None
    res_empty = parse_and_validate_mysql_version("")
    assert res_empty["valid"] is False
    assert res_empty["warning"] is not None

    res_none = parse_and_validate_mysql_version(None)  # type: ignore
    assert res_none["valid"] is False
    assert res_none["warning"] is not None
