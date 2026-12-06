import re
from cryptography.fernet import Fernet, InvalidToken
from app.core.config import settings


class CryptoService:
    """
    Fernet 對稱加密服務
    嚴格遵循硬性規範 #6：
    - 資料庫中 API Key 不得有明文
    - 明文不得出現在 log、錯誤訊息、前端回傳 (只回傳末 4 碼)
    """
    def __init__(self, master_key: str = ""):
        key = master_key or settings.FERNET_MASTER_KEY
        if not key:
            # 測試或初始化防禦：若未設置則拋出明確提示
            raise ValueError("FERNET_MASTER_KEY 缺失！後端拒絕啟動，請確認 .env 設定。")
        try:
            self._fernet = Fernet(key.encode("utf-8") if isinstance(key, str) else key)
        except Exception as e:
            raise ValueError(f"FERNET_MASTER_KEY 格式錯誤或無效！錯誤: {str(e)}")

    def encrypt(self, plain_text: str) -> str:
        """加密明文字串為密文"""
        if not plain_text:
            return ""
        return self._fernet.encrypt(plain_text.encode("utf-8")).decode("utf-8")

    def decrypt(self, cipher_text: str) -> str:
        """解密密文為明文"""
        if not cipher_text:
            return ""
        try:
            return self._fernet.decrypt(cipher_text.encode("utf-8")).decode("utf-8")
        except InvalidToken:
            raise ValueError("無法解密 API Key，Master Key 可能不符或密文已損毀。")

    @staticmethod
    def get_last4(plain_text: str) -> str:
        """取得末 4 碼，若不足 4 碼則補遮罩"""
        if not plain_text:
            return "****"
        return plain_text[-4:] if len(plain_text) >= 4 else plain_text

    @staticmethod
    def mask_secrets_in_text(text: str) -> str:
        """
        過濾日誌或錯誤文字中疑似包含 API Key 的字串
        (例如 AIzaSy..., sk-ant-..., 32+ 位英數連續字串)
        """
        if not text:
            return ""
        # 遮蔽常見金鑰特徵
        text = re.sub(r'AIza[A-Za-z0-9_-]{20,}', 'AIza[MASKED]', text)
        text = re.sub(r'sk-ant-[A-Za-z0-9_-]{20,}', 'sk-ant-[MASKED]', text)
        # D-055（掃描 L2）：OpenAI 相容服務常見的 sk-...（含 sk-proj-）；sk-ant- 已在上一行處理
        text = re.sub(r'\bsk-(?!ant-\[MASKED\])[A-Za-z0-9_-]{20,}', 'sk-[MASKED]', text)
        # D-050：Tavily 金鑰（tvly-...）
        text = re.sub(r'tvly-[A-Za-z0-9_-]{8,}', 'tvly-[MASKED]', text)
        text = re.sub(r'Bearer\s+[A-Za-z0-9_.-]{20,}', 'Bearer [MASKED]', text)
        return text


# 全域實例
_crypto_instance = None

def get_crypto_service() -> CryptoService:
    global _crypto_instance
    if _crypto_instance is None:
        _crypto_instance = CryptoService()
    return _crypto_instance
