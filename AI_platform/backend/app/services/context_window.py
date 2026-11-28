from typing import List, Dict, Any, Optional
from app.services.llm import MODEL_REGISTRY, LLMService


class ContextWindowService:
    """
    滑動視窗服務 (P1-09)
    規則 (Q5 選項 A)：
    1. 上限 = 該模型 max_input_tokens (context_window) 的 80% (查無時預設 8000)
    2. 固定保留 System Prompt (置於最前)
    3. 從最新訊息往回保留，超出上限時裁切較舊歷史
    4. 無論如何至少保留最新一則 user 訊息
    """
    def __init__(self, llm_service: Optional[LLMService] = None):
        self.llm = llm_service or LLMService()

    def get_token_limit(self, model_name: str, base_url: Optional[str] = None) -> int:
        if not base_url:
            info = MODEL_REGISTRY.get(model_name)
            if info and "context_window" in info:
                return int(info["context_window"] * 0.8)
        resolved = self.llm.get_model_info(model_name, base_url=base_url)
        if resolved and (base_url or resolved.get("provider") != "unknown") and "context_window" in resolved:
            return int(resolved["context_window"] * 0.8)
        return 8000

    def apply_sliding_window(
        self,
        messages: List[Dict[str, Any]],
        model_name: str,
        system_prompt: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        if not messages:
            if system_prompt:
                return [{"role": "system", "content": system_prompt}]
            return []

        token_limit = (
            self.get_token_limit(model_name, base_url=base_url)
            if base_url
            else self.get_token_limit(model_name)
        )
        
        # 1. 準備系統提示詞
        system_msg = [{"role": "system", "content": system_prompt}] if system_prompt else []
        system_tokens = self.llm.estimate_tokens(model_name, system_msg, base_url=base_url) if system_msg else 0

        budget = token_limit - system_tokens
        if budget <= 0:
            budget = 1000  # 防禦預設

        # 2. 至少保留最後一則 user 訊息
        latest_msg = messages[-1]
        selected_messages = [latest_msg]
        current_tokens = self.llm.estimate_tokens(model_name, selected_messages, base_url=base_url)

        # 3. 由新往舊依序往前加入
        for msg in reversed(messages[:-1]):
            msg_tok = self.llm.estimate_tokens(model_name, [msg], base_url=base_url)
            if current_tokens + msg_tok <= budget:
                selected_messages.insert(0, msg)
                current_tokens += msg_tok
            else:
                break

        # 4. 組合並回傳
        return system_msg + selected_messages
