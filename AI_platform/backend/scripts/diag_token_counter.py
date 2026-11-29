"""
D-032 diagnostic: check whether litellm.token_counter works on this machine.
Offline only. No API key, no network request, no database access.

Run from AI_platform\\backend:
    ..\\.venv\\Scripts\\python.exe scripts\\diag_token_counter.py
"""
import os
import platform
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

# 1800 CJK characters; on Linux with litellm 1.109.3 the exact count is 3636.
TEXT = "".join(chr(0x4E00 + (i * 7) % 2000) for i in range(1800))
MODEL = "gemini/gemini-3.5-flash-lite"


def step(title, fn):
    print(f"--- {title}")
    try:
        print("    result:", fn())
    except Exception:
        traceback.print_exc()


print("python:", sys.version.split()[0], platform.platform())
import litellm  # noqa: E402

try:
    from importlib.metadata import version

    print("litellm:", version("litellm"), "| tiktoken:", version("tiktoken"))
except Exception as exc:  # noqa: BLE001
    print("version lookup failed:", exc)
print("TIKTOKEN_CACHE_DIR:", os.environ.get("TIKTOKEN_CACHE_DIR"))
print("LITELLM_RUST:", os.environ.get("LITELLM_RUST"))

step("1. litellm.token_counter (sockets allowed)", lambda: litellm.token_counter(model=MODEL, text=TEXT))


def _app_count():
    from app.services.pdf_chunker import count_text_tokens

    return count_text_tokens(TEXT, "gemini-3.5-flash-lite")  # (tokens, used_heuristic)


step("2. app count_text_tokens -> (tokens, used_heuristic)", _app_count)

try:
    import pytest_socket

    pytest_socket.disable_socket()
    step("3. litellm.token_counter (sockets blocked, like pytest)", lambda: litellm.token_counter(model=MODEL, text=TEXT + "x"))
    step("4. app count_text_tokens (sockets blocked)", lambda: __import__("app.services.pdf_chunker", fromlist=["x"]).count_text_tokens(TEXT + "y", "gemini-3.5-flash-lite"))
except ImportError:
    print("pytest_socket not installed; skipped steps 3-4")
