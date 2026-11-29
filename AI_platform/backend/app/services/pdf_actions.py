"""
PDF 預設快速功能註冊表與參數驗證 (P2-16)

依 13-phase2-quick-actions.md & 09-phase2-api-contract.md §2.4：
- 程式內註冊表，不新增資料表（Q35）
- 第一版 7 項功能：summary, key_points, action_items, translate, classify, qa, custom
- 提示詞範本統一引用 services/pdf_prompts.py（單一來源原則）
- GET /api/pdf-actions 僅暴露公開欄位，絕不回傳提示詞範本
"""

from typing import Any, Dict, List, Optional

from app.services.pdf_prompts import (
    ACTION_PROMPT_SPECS,
    MAX_PARAM_TEXT_LENGTH,
    TRANSLATE_LANGUAGES,
)

QA_DOC_TOKEN_LIMIT = 8000
CLASSIFY_FRONT_TOKEN_LIMIT = 3500


class ActionNotFoundError(Exception):
    """功能識別碼不存在"""

    def __init__(self, action_id: str):
        self.action_id = action_id
        super().__init__(f"找不到 PDF 功能：{action_id}")


class ActionParamInvalidError(Exception):
    """功能參數缺漏、不符白名單或超過長度上限"""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        self.message = message
        self.details = details or {}
        super().__init__(message)


PDF_ACTIONS_REGISTRY: Dict[str, Dict[str, Any]] = {
    "summary": {
        "id": "summary",
        "label": "摘要",
        "description": "把整份文件濃縮成總覽、重點條列與依頁碼的出處對照",
        "pattern": "map_reduce",
        "chunk_overlap_tokens": 200,
        "doc_token_limit": None,
        "front_token_limit": None,
        "params": [],
        "allow_optional_instruction": True,
        "cost_note": "呼叫次數 = 塊數 + 1",
        "prompt_spec": ACTION_PROMPT_SPECS["summary"],
    },
    "key_points": {
        "id": "key_points",
        "label": "重點結論",
        "description": "提煉各片段關鍵主張並合併去重，附上 3 句以內總結",
        "pattern": "map_reduce",
        "chunk_overlap_tokens": 200,
        "doc_token_limit": None,
        "front_token_limit": None,
        "params": [],
        "allow_optional_instruction": True,
        "cost_note": "呼叫次數 = 塊數 + 1",
        "prompt_spec": ACTION_PROMPT_SPECS["key_points"],
    },
    "action_items": {
        "id": "action_items",
        "label": "行動項目",
        "description": "抽取文件中明確提及的待辦事項、負責人與期限並去重整理",
        "pattern": "map_reduce",
        "chunk_overlap_tokens": 200,
        "doc_token_limit": None,
        "front_token_limit": None,
        "params": [],
        "allow_optional_instruction": True,
        "cost_note": "呼叫次數 = 塊數 + 1",
        "prompt_spec": ACTION_PROMPT_SPECS["action_items"],
    },
    "translate": {
        "id": "translate",
        "label": "翻譯",
        "description": "逐塊完整翻譯並依序串接（不摘要、不省略），塊重疊為 0",
        "pattern": "map_only",
        "chunk_overlap_tokens": 0,
        "doc_token_limit": None,
        "front_token_limit": None,
        "params": [
            {
                "name": "target_language",
                "label": "目標語言",
                "type": "enum",
                "required": True,
                "options": list(TRANSLATE_LANGUAGES),
                "default": "繁體中文",
            }
        ],
        "allow_optional_instruction": False,
        "cost_note": "輸出量與原文相近，費用明顯較高",
        "prompt_spec": ACTION_PROMPT_SPECS["translate"],
    },
    "classify": {
        "id": "classify",
        "label": "分類關鍵字",
        "description": "僅讀取文件前段判斷文件類型、主題與 5～10 個關鍵字",
        "pattern": "direct",
        "chunk_overlap_tokens": 0,
        "doc_token_limit": None,
        "front_token_limit": CLASSIFY_FRONT_TOKEN_LIMIT,
        "params": [],
        "allow_optional_instruction": False,
        "cost_note": "只讀前段，單次呼叫成本低",
        "prompt_spec": ACTION_PROMPT_SPECS["classify"],
    },
    "qa": {
        "id": "qa",
        "label": "問答",
        "description": "針對文件內容回答指定問題（附來源頁碼）；長文件只送出與問題相關的段落",
        "pattern": "direct",
        "chunk_overlap_tokens": 0,
        "doc_token_limit": QA_DOC_TOKEN_LIMIT,
        # P3-02：超過 doc_token_limit 時改用本地 Embedding 檢索相關段落（仍為單次呼叫）
        "retrieval_fallback": True,
        "front_token_limit": None,
        "params": [
            {
                "name": "question",
                "label": "問題",
                "type": "text",
                "required": True,
                "max_length": MAX_PARAM_TEXT_LENGTH,
            }
        ],
        "allow_optional_instruction": False,
        "cost_note": "單次呼叫；長文件只送出檢索到的段落",
        "prompt_spec": ACTION_PROMPT_SPECS["qa"],
    },
    "custom": {
        "id": "custom",
        "label": "自訂指令",
        "description": "依使用者輸入的自訂指令分塊分析或處理文件",
        "pattern": "map_reduce",
        "chunk_overlap_tokens": 200,
        "doc_token_limit": None,
        "front_token_limit": None,
        "params": [
            {
                "name": "instruction",
                "label": "自訂指令",
                "type": "text",
                "required": True,
                "max_length": MAX_PARAM_TEXT_LENGTH,
            }
        ],
        "allow_optional_instruction": False,
        "cost_note": "呼叫次數依文件長度與分塊數量而定",
        "prompt_spec": ACTION_PROMPT_SPECS["custom"],
    },
}


def get_action_definition(action_id: str) -> Dict[str, Any]:
    """取得功能定義；不存在時拋出 ActionNotFoundError。"""
    if action_id not in PDF_ACTIONS_REGISTRY:
        raise ActionNotFoundError(action_id)
    return PDF_ACTIONS_REGISTRY[action_id]


def list_public_actions() -> List[Dict[str, Any]]:
    """回傳 GET /api/pdf-actions 所需的公開欄位（嚴格不含任何提示詞範本）。"""
    public_list: List[Dict[str, Any]] = []
    for action in PDF_ACTIONS_REGISTRY.values():
        public_list.append(
            {
                "id": action["id"],
                "label": action["label"],
                "description": action["description"],
                "pattern": action["pattern"],
                "doc_token_limit": action["doc_token_limit"],
                "retrieval_fallback": bool(action.get("retrieval_fallback", False)),
                "params": [dict(p) for p in action["params"]],
                "cost_note": action["cost_note"],
            }
        )
    return public_list


def validate_action_params(
    action_id: str,
    raw_params: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    驗證並正規化功能參數：
    - 語言僅允許白名單（TRANSLATE_LANGUAGES）
    - question / instruction 必填且長度 <= MAX_PARAM_TEXT_LENGTH (500)
    - 不合法一律拋出 ActionParamInvalidError (422 ACTION_PARAM_INVALID)
    """
    action = get_action_definition(action_id)

    if raw_params is None:
        params_in: Dict[str, Any] = {}
    elif isinstance(raw_params, dict):
        params_in = dict(raw_params)
    else:
        raise ActionParamInvalidError("params 必須為 JSON 物件")

    declared_specs = {p["name"]: p for p in action["params"]}
    allowed_keys = set(declared_specs.keys())
    if action.get("allow_optional_instruction"):
        allowed_keys.add("instruction")

    unknown_keys = set(params_in.keys()) - allowed_keys
    if unknown_keys:
        raise ActionParamInvalidError(
            f"包含不支援的參數：{', '.join(sorted(unknown_keys))}",
            details={"unknown_params": sorted(unknown_keys)},
        )

    normalized: Dict[str, Any] = {}

    for name, spec in declared_specs.items():
        val = params_in.get(name)
        ptype = spec.get("type")

        if ptype == "enum":
            options = spec.get("options") or []
            if val is None:
                val = spec.get("default")
            if not isinstance(val, str) or val not in options:
                raise ActionParamInvalidError(
                    f"參數 {name} 必須為允許選項之一：{', '.join(options)}",
                    details={"param": name, "allowed": options},
                )
            normalized[name] = val

        elif ptype == "text":
            max_len = int(spec.get("max_length") or MAX_PARAM_TEXT_LENGTH)
            if not isinstance(val, str):
                raise ActionParamInvalidError(
                    f"參數 {name} 必須為文字字串",
                    details={"param": name},
                )
            stripped = val.strip()
            if spec.get("required") and not stripped:
                raise ActionParamInvalidError(
                    f"參數 {name} 不可為空白",
                    details={"param": name},
                )
            if len(stripped) > max_len:
                raise ActionParamInvalidError(
                    f"參數 {name} 長度不可超過 {max_len} 字元（目前 {len(stripped)} 字元）",
                    details={"param": name, "max_length": max_len, "actual_length": len(stripped)},
                )
            normalized[name] = stripped

    if action.get("allow_optional_instruction") and "instruction" in params_in:
        opt_val = params_in.get("instruction")
        if opt_val is not None:
            if not isinstance(opt_val, str):
                raise ActionParamInvalidError("選填參數 instruction 必須為文字字串", details={"param": "instruction"})
            stripped_opt = opt_val.strip()
            if len(stripped_opt) > MAX_PARAM_TEXT_LENGTH:
                raise ActionParamInvalidError(
                    f"參數 instruction 長度不可超過 {MAX_PARAM_TEXT_LENGTH} 字元",
                    details={"param": "instruction", "max_length": MAX_PARAM_TEXT_LENGTH},
                )
            if stripped_opt:
                normalized["instruction"] = stripped_opt

    return normalized
