"""
D-032: make sure litellm.token_counter really works inside pytest.

If this test fails, the PDF chunk / reduce / doc-limit tests will also fail, because the
app silently falls back to the CJK heuristic (about one third lower for Chinese text).
This test makes that root cause visible directly. Offline only (rule #14).
"""
from app.services.pdf_chunker import count_text_tokens

SAMPLE = "".join(chr(0x4E00 + (i * 7) % 2000) for i in range(1800))


def test_litellm_token_counter_is_used_not_heuristic():
    tokens, used_heuristic = count_text_tokens(SAMPLE, "gemini-3.5-flash-lite")
    assert used_heuristic is False, "litellm.token_counter failed; fell back to CJK heuristic"
    # cl100k_base count for this sample is 3636 (verified on Windows and Linux, 2026-11-28)
    assert 3500 <= tokens <= 3800
