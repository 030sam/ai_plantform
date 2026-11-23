import pytest
from app.core.crypto import CryptoService, get_crypto_service


def test_fernet_crypto_encrypt_and_decrypt():
    """驗證 Fernet 加密與解密還原功能"""
    # 產生一組測試金鑰
    from cryptography.fernet import Fernet
    key = Fernet.generate_key().decode()
    crypto = CryptoService(master_key=key)

    original_plain = "AIzaSyTestKeySecret1234567890"
    encrypted = crypto.encrypt(original_plain)

    # 1. 加密後不應包含明文字串
    assert original_plain not in encrypted
    assert len(encrypted) > 20

    # 2. 解密後正確還原
    decrypted = crypto.decrypt(encrypted)
    assert decrypted == original_plain


def test_key_last4_extraction():
    """驗證末 4 碼提取功能"""
    crypto = get_crypto_service()
    assert crypto.get_last4("sk-ant-api03-12345678ab12") == "ab12"
    assert crypto.get_last4("") == "****"


def test_mask_secrets_in_text():
    """驗證日誌與錯誤訊息金鑰遮罩"""
    crypto = get_crypto_service()
    raw_log = "Error when connecting with key AIzaSyD987654321012345678901234567890 and sk-ant-api03-abcdefghijklmnopqrstuvwxyz"
    masked = crypto.mask_secrets_in_text(raw_log)

    assert "AIzaSyD9876" not in masked
    assert "sk-ant-api03" not in masked
    assert "[MASKED]" in masked
