from typing import List, Dict, Any


def image_placeholder(block: Dict[str, Any]) -> str:
    """圖片區塊的文字佔位「〔圖片：檔名〕」（D-045）；沒有檔名時用附件編號。檔名中的換行與括號先清掉。"""
    filename = str(block.get("filename") or "").replace("\r", " ").replace("\n", " ").strip()
    filename = filename.replace("〔", "").replace("〕", "")[:120]
    if not filename:
        filename = f"image_{block.get('attachment_id', 'unknown')}"
    caption = str(block.get("caption") or "").replace("\r", " ").replace("\n", " ").strip()[:200]
    if caption:
        return f"〔圖片：{filename}（{caption}）〕"
    return f"〔圖片：{filename}〕"


class MessageNormalizer:
    """
    訊息正規化器 (P1-10，依 expected-issues.md E2 保守規則)
    目的：因無法真實測試所有上游供應商的 400 邊界，一律輸出符合最嚴格、最通用的訊息結構。
    規則：
    1. system 訊息獨立抽出置於最前 (由調度層轉交各家)
    2. 過濾 failed 訊息；移除內容為空的 assistant 訊息
    3. 連續同角色訊息合併為一則 (以換行分隔文字)
    4. 第一則非 system 訊息必須為 user (若開頭為 assistant 則丟棄)
    5. aborted 訊息：有文字者保留半截以維持上下文，無文字者移除
    6. 最後一則必須為 user
    """

    @classmethod
    def normalize(cls, raw_messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not raw_messages:
            return []

        # 1. 抽取 system 訊息
        system_msgs = []
        conversation_msgs = []
        for m in raw_messages:
            role = m.get("role", "user")
            status = m.get("status", "completed")
            content = m.get("content", "")

            # 解析 content 為純字串（遇 file / image 區塊一律轉為佔位文字，絕不塞入 PDF 全文或 Base64）
            if isinstance(content, list):
                text_parts: List[str] = []
                for b in content:
                    if not isinstance(b, dict):
                        continue
                    b_type = b.get("type")
                    if b_type == "text":
                        txt = b.get("text", "")
                        if txt:
                            text_parts.append(str(txt))
                    elif b_type == "file":
                        filename = str(b.get("filename") or "").replace("\r", " ").replace("\n", " ").strip()
                        if not filename:
                            att_id = b.get("attachment_id", "unknown")
                            filename = f"attachment_{att_id}"
                        text_parts.append(f"[附件：{filename}]")
                    elif b_type == "image":
                        # D-045：歷史圖片不重送，一律換成文字佔位；本次訊息的圖片由 /chat 在正規化之後另外附上
                        text_parts.append(image_placeholder(b))
                content_str = "\n".join(text_parts).strip()
            else:
                content_str = str(content).strip()

            # 規則 2 & 5：過濾 failed 與未完成的 streaming 佔位訊息；若為空內容則丟棄
            if status in ("failed", "streaming"):
                continue
            if not content_str and role == "assistant":
                continue

            if role == "system":
                system_msgs.append({"role": "system", "content": content_str})
            else:
                conversation_msgs.append({"role": role, "content": content_str})

        if not conversation_msgs:
            return system_msgs

        # 規則 4：第一則非 system 訊息必須為 user
        while conversation_msgs and conversation_msgs[0]["role"] != "user":
            conversation_msgs.pop(0)

        if not conversation_msgs:
            return system_msgs

        # 規則 3：連續同角色訊息合併
        merged: List[Dict[str, Any]] = [conversation_msgs[0]]
        for m in conversation_msgs[1:]:
            last = merged[-1]
            if m["role"] == last["role"]:
                # 合併文字
                last["content"] = f"{last['content']}\n\n{m['content']}".strip()
            else:
                merged.append(m)

        # 規則 6：最後一則必須為 user
        while merged and merged[-1]["role"] != "user":
            merged.pop()

        # 合併 system 在最前
        # 若有多則 system 也可合併為一則
        final_system = []
        if system_msgs:
            combined_system = "\n\n".join(m["content"] for m in system_msgs)
            final_system = [{"role": "system", "content": combined_system}]

        return final_system + merged
