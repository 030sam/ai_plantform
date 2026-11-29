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


def main() -> int:
    model, path = resolve_model_path()
    pkg = BASE_DIR / ".venv" / "Lib" / "site-packages" / "sentence_transformers"
    print(f"   Embedding 模型：{model}")
    print(f"   模型路徑：{path}")
    if not pkg.exists():
        print("   [WARN] 尚未安裝 sentence-transformers（下次執行 start.bat 會依 requirements.txt 安裝）")
    if (path / "config.json").exists():
        print("   [OK] Embedding 模型已就緒（離線載入）")
    else:
        print("   [WARN] 尚未下載 Embedding 模型，長文件問答暫時無法使用。")
        print("          下載方式：start.bat --download-embedding-model")
    return 0


if __name__ == "__main__":
    sys.exit(main())
