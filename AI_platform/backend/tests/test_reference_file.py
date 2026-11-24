import pytest
from pathlib import Path
from app.services.limit_reference import LimitReferenceService


def test_reference_file_fault_tolerance_t18(tmp_path: Path):
    """
    T-18: 參考檔容錯測試
    檔案不存在、JSON 損壞、格式非 dict、缺欄位：皆退回「未設定」、記錄警告、不崩潰
    """
    # 1. 檔案不存在
    non_existent = tmp_path / "non_existent.json"
    svc1 = LimitReferenceService(non_existent)
    assert svc1.raw_data is None
    meta1 = svc1.get_meta()
    assert meta1["is_loaded"] is False
    assert meta1["stale"] is True
    assert svc1.get_model_limit("gemini", "gemini-2.5-flash") is None

    # 2. JSON 損壞 (語法錯誤)
    broken_file = tmp_path / "broken.json"
    broken_file.write_text("{ broken json: [1, 2, ", encoding="utf-8")
    svc2 = LimitReferenceService(broken_file)
    assert svc2.raw_data is None
    assert svc2.get_meta()["is_loaded"] is False
    assert svc2.get_model_limit("gemini", "gemini-2.5-flash") is None

    # 3. 內容為空
    empty_file = tmp_path / "empty.json"
    empty_file.write_text("   ", encoding="utf-8")
    svc3 = LimitReferenceService(empty_file)
    assert svc3.raw_data is None
    assert svc3.get_model_limit("gemini", "gemini-2.5-flash") is None

    # 4. JSON 根節點為 List 而非 Dict
    list_file = tmp_path / "list.json"
    list_file.write_text("[1, 2, 3]", encoding="utf-8")
    svc4 = LimitReferenceService(list_file)
    assert svc4.raw_data is None
    assert svc4.get_model_limit("gemini", "gemini-2.5-flash") is None

    # 5. 缺 models 欄位或 models 內非 dict
    missing_fields_file = tmp_path / "missing_fields.json"
    missing_fields_file.write_text('{"schema_version": 1, "providers": {"gemini": {}}}', encoding="utf-8")
    svc5 = LimitReferenceService(missing_fields_file)
    assert svc5.get_model_limit("gemini", "gemini-2.5-flash") is None
