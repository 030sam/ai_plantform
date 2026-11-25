import os
import json
import logging
import datetime
from pathlib import Path
from typing import Dict, Any, Optional, List

logger = logging.getLogger(__name__)


class LimitReferenceService:
    """
    額度參考檔載入與查詢服務 (P1-24, D-013, 06-spec-amendments.md §B.2.1)
    - 載入 config/provider_limits.reference.json
    - 具備完整容錯機制：檔案缺失、JSON 損毀、缺欄位皆優雅降級為空資料，不崩潰
    - 具備過期偵測：超過 review_interval_days (預設 30 天) 標記 stale=True
    - 提供以 (provider, model, tier) 查詢額度與 confidence (verified / unverified / unknown)
    """

    def __init__(self, file_path: Optional[str | Path] = None):
        self.file_path = self._resolve_file_path(file_path)
        self.raw_data: Optional[Dict[str, Any]] = None
        self.last_loaded: Optional[datetime.datetime] = None
        self.load()

    def _resolve_file_path(self, custom_path: Optional[str | Path]) -> Path:
        if custom_path:
            return Path(custom_path)

        # 尋找候選路徑
        candidates = [
            # 專案根目錄下的 config
            Path(__file__).resolve().parents[3] / "config" / "provider_limits.reference.json",
            # workspace 根目錄下的 config
            Path(__file__).resolve().parents[4] / "config" / "provider_limits.reference.json",
            # 當前工作目錄
            Path("config/provider_limits.reference.json"),
            Path("../config/provider_limits.reference.json"),
        ]
        for p in candidates:
            if p.exists():
                return p
        # 若皆不存在，預設回傳第一個候選路徑
        return candidates[0]

    def load(self) -> bool:
        """載入並解析參考檔案，任何錯誤皆容錯捕獲"""
        if not self.file_path or not self.file_path.exists():
            logger.warning(f"額度參考檔案不存在: {self.file_path}")
            self.raw_data = None
            return False

        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if not content:
                    logger.warning(f"額度參考檔案內容為空: {self.file_path}")
                    self.raw_data = None
                    return False
                data = json.loads(content)
                if not isinstance(data, dict):
                    logger.warning(f"額度參考檔案格式不正確 (非 dict): {self.file_path}")
                    self.raw_data = None
                    return False

                self.raw_data = data
                self.last_loaded = datetime.datetime.now(datetime.timezone.utc)
                return True
        except Exception as e:
            logger.warning(f"載入額度參考檔案失敗: {e}", exc_info=True)
            self.raw_data = None
            return False

    def get_meta(self) -> Dict[str, Any]:
        """
        取得參考檔的中繼資訊與過期狀態 (T-19)
        - stale: 是否已超過更新期限 (預設 30 天)
        - stale_days: 距離上次 review 的天數
        """
        if not self.raw_data:
            return {
                "last_reviewed": None,
                "stale": True,
                "stale_days": None,
                "is_loaded": False,
            }

        last_reviewed_str = self.raw_data.get("last_reviewed")
        interval_days = self.raw_data.get("review_interval_days", 30)

        if not last_reviewed_str:
            return {
                "last_reviewed": None,
                "stale": True,
                "stale_days": None,
                "is_loaded": True,
            }

        try:
            last_date = datetime.date.fromisoformat(str(last_reviewed_str))
            today = datetime.date.today()
            diff_days = (today - last_date).days
            is_stale = diff_days > interval_days
            return {
                "last_reviewed": last_reviewed_str,
                "stale": is_stale,
                "stale_days": max(diff_days, 0),
                "is_loaded": True,
            }
        except Exception:
            return {
                "last_reviewed": last_reviewed_str,
                "stale": True,
                "stale_days": None,
                "is_loaded": True,
            }

    def get_provider_facts(self, provider: str) -> Dict[str, Any]:
        """取得供應商結構性事實與官方文件連結"""
        if not self.raw_data:
            return {}
        providers = self.raw_data.get("providers", {})
        return providers.get(provider.lower(), {})

    def get_tier_spec(self, provider: str, tier: str) -> Optional[Dict[str, Any]]:
        """取得特定供應商與層級之規格 (例如 spend_limit_per_10min_usd)"""
        p_info = self.get_provider_facts(provider)
        tiers = p_info.get("tiers", {})
        return tiers.get(tier.lower())

    def get_model_limit(self, provider: str, model: str, tier: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        依 (provider, model, tier) 查詢模型額度設定
        回傳格式例如:
        {
            "model": "<model-id>",
            "tier": "free",
            "rpm": "<int | null>",
            "tpm": "<int | null>",
            "rpd": "<int | null>",
            "confidence": "verified" | "unverified" | "unknown",
            "source": "使用者於 AI Studio 查得",
            "verified_at": "YYYY-MM-DD"
        }
        """
        if not self.raw_data:
            return None

        p_info = self.get_provider_facts(provider)
        models_list: List[Dict[str, Any]] = p_info.get("models", [])
        if not isinstance(models_list, list):
            return None

        for item in models_list:
            if not isinstance(item, dict):
                continue
            if item.get("model") == model:
                if tier is None or item.get("tier") == tier:
                    return {
                        "model": item.get("model"),
                        "tier": item.get("tier"),
                        "rpm": item.get("rpm"),
                        "tpm": item.get("tpm"),
                        "rpd": item.get("rpd"),
                        "confidence": item.get("confidence", "unknown"),
                        "source": item.get("source"),
                        "verified_at": item.get("verified_at"),
                    }
        return None
