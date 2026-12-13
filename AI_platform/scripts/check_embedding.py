"""
P3-01（D-041）：檢查本地 Embedding 模型是否就緒（只用標準函式庫，不載入模型、不連網）。
由 scripts\\launcher.py 呼叫（#20）；未就緒只提示，不讓啟動失敗（#26）。
"""
import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent  # AI_platform
DEFAULT_MODEL = "intfloat/multilingual-e5-small"


def read_env_value(name: str) -> str:
    env_file = BASE_DIR / ".env"
    try:
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line.startswith(name) and "=" in line and line.split("=", 1)[0].strip() == name:
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def model_folder_name(model_name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "__", model_name.strip()).strip("_") or "model"


def resolve_model_path() -> tuple:
    model = read_env_value("EMBEDDING_MODEL") or DEFAULT_MODEL
    emb_dir = read_env_value("EMBEDDING_DIR")
    root = Path(emb_dir).resolve() if emb_dir else (BASE_DIR / "models" / "embedding")
    return model, root / model_folder_name(model)


WEIGHT_PATTERNS = ("*.safetensors", "pytorch_model.bin")


def model_weights_present(path: Path) -> bool:
    """D-073：模型資料夾（或第一層子資料夾）裡有沒有權重檔；只有 config.json 代表下載／複製不完整。"""
    if not path.is_dir():
        return False
    try:
        folders = [path] + [p for p in path.iterdir() if p.is_dir()]
        return any(any(folder.glob(pattern)) for folder in folders for pattern in WEIGHT_PATTERNS)
    except OSError:
        return False


def main() -> int:
    model, path = resolve_model_path()
    site = BASE_DIR / ".venv" / "Lib" / "site-packages"
    print(f"   Embedding 模型：{model}")
    print(f"   模型路徑：{path}")
    if not (site / "sentence_transformers").exists() or not (site / "torch").exists():
        print("   [WARN] 後端套件 sentence-transformers／PyTorch 還沒裝好（setup.bat 選 7，或重新執行 start.bat）")
    if (path / "config.json").exists() and model_weights_present(path):
        print("   [OK] Embedding 模型已就緒（離線載入）")
    elif (path / "config.json").exists():
        print("   [WARN] Embedding 模型檔不完整（只有設定檔、沒有權重檔），長文件問答暫時無法使用。")
        print("          修正方式：setup.bat 選 12 重新下載（會先刪掉不完整的資料夾）")
    else:
        print("   [WARN] 尚未下載 Embedding 模型，長文件問答（超過約 8,000 Token 的 PDF 問答）暫時無法使用。")
        print("          下載方式：setup.bat 選 12（約 470MB，只需一次），或 start.bat --download-embedding-model")
    return 0


if __name__ == "__main__":
    sys.exit(main())
