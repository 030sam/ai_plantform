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
from check_embedding import model_weights_present, resolve_model_path  # noqa: E402


def main() -> int:
    model, target = resolve_model_path()
    print(f">> 下載 Embedding 模型：{model}")
    print(f">> 存放位置：{target}")
    if (target / "config.json").exists() and model_weights_present(target):
        print("   [OK] 模型已存在，略過下載。若要重新下載，請先刪除上述資料夾。")
        return 0
    if target.exists():
        # D-073：資料夾在但沒有權重檔（下載或複製到一半），刪掉重抓；否則永遠「已存在，略過」卻載入失敗
        print("   [WARN] 模型資料夾不完整（沒有權重檔），先刪除再重新下載。")
        shutil.rmtree(target, ignore_errors=True)
        if target.exists():
            print(f"[FAIL] 無法刪除 {target}（可能有程式正在使用），請關閉後端後再試，或手動刪除這個資料夾。")
            return 1

    # 這個腳本需要連網；確保沒有被離線旗標擋住
    for flag in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        os.environ.pop(flag, None)

    vcredist_hint = "[FAIL] PyTorch 無法載入（通常是缺 Microsoft Visual C++ 執行階段）：請在 setup.bat 選 4 安裝 VC++，再選 7 重裝後端套件。"
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        if "dll load failed" in str(exc).lower():
            print(vcredist_hint)
            return 1
        print("[FAIL] 尚未安裝 sentence-transformers。請在 setup.bat 選 7 安裝後端套件（或執行一次 start.bat）。")
        return 1
    except OSError:
        # D-073：PyTorch DLL 載入失敗（WinError 126／1114）
        print(vcredist_hint)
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
