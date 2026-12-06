import { ref } from 'vue';

/**
 * D-052：自架 Gemma 4 的「思考」開關（記在這台瀏覽器，預設開）。
 * 開啟時送出 thinking: true，後端只對「自架端點上的 Gemma 4」在請求多帶
 * chat_template_kwargs.enable_thinking=true（由 LM Studio 的 chat template 開啟思考），其他模型忽略。
 * 思考過程不論開關，只要模型有回傳就會顯示（例如 LM Studio 本身已開啟思考）。
 */
export const THINKING_STORAGE_KEY = 'ai_platform_thinking';

/** 與後端 services/reasoning.py 的判斷相同：模型名稱含 gemma-4／gemma4（不含 gemma-40 等） */
const GEMMA4_NAME_RE = /gemma[-_ .:]?4(?![0-9])/i;

export function isGemma4Model(model: string | null | undefined): boolean {
  return GEMMA4_NAME_RE.test(model || '');
}

function readStored(): boolean {
  try {
    return localStorage.getItem(THINKING_STORAGE_KEY) !== '0';
  } catch {
    return true;
  }
}

export function useThinking() {
  const thinkingOn = ref<boolean>(readStored());

  function toggleThinking() {
    thinkingOn.value = !thinkingOn.value;
    try {
      localStorage.setItem(THINKING_STORAGE_KEY, thinkingOn.value ? '1' : '0');
    } catch {
      // ignore
    }
  }

  return { thinkingOn, toggleThinking };
}
