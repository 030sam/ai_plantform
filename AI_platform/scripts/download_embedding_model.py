"""
P3-01（D-041）：下載本地 Embedding 模型到 AI_platform/models/embedding/<模型資料夾>。
只能由 PO 經 start.bat --download-embedding-model 執行（#20、#26）；這是唯一會連網下載模型的地方。
AI 不得執行此腳本。
"""
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_embedding import resolve_model_path  # noqa: E402


def main() -> int:
    model, target = resolve_model_path()
    print(f">> 下載 Embedding 模型：{model}")
    print(f">> 存放位置：{target}")
    if (target / "config.json").exists():
        print("   [OK] 模型已存在，略過下載。若要重新下載，請先刪除上述資料夾。")
        return 0

    # 這個腳本需要連網；確保沒有被離線旗標擋住
    for flag in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        os.environ.pop(flag, None)

    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        print("[FAIL] 尚未安裝 sentence-transformers。請先執行一次 start.bat（會依 requirements.txt 安裝）。")
        return 1

    tmp = target.parent / (target.name + ".partial")
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        print(">> 下載中（第一次可能需要數分鐘）...")
        st_model = SentenceTransformer(model, device="cpu")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        st_model.save(str(tmp))
        tmp.rename(target)
    except Exception as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        print(f"[FAIL] 下載或儲存模型失敗：{type(exc).__name__}: {exc}")
        return 1

    print("   [OK] Embedding 模型下載完成，之後一律離線載入。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
