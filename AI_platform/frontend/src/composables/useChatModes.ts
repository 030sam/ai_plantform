import { ref } from 'vue';

/** 對話模式（GET /api/modes 的一筆） */
export interface ChatModeOption {
  id: number;
  name: string;
  mode_type: string;
  system_prompt: string;
}

/**
 * D-055（掃描 H2）：聊天頁的「模式」選單資料。
 * 後端早就支援對話模式（conversations.mode_id → 送出時帶入該模式的 System Prompt），
 * 但前端從來沒有設定 mode_id，所以模式管理頁編的提示詞一直沒有作用。
 */
export function useChatModes() {
  const modes = ref<ChatModeOption[]>([]);
  const modesLoaded = ref(false);

  async function loadModes() {
    try {
      const res = await fetch('/api/modes');
      if (res.ok) {
        const data = await res.json();
        modes.value = Array.isArray(data) ? data : [];
      }
    } catch (err) {
      console.error('載入對話模式失敗:', err);
    } finally {
      modesLoaded.value = true;
    }
  }

  function modeName(id: number | null | undefined): string {
    if (id === null || id === undefined) return '';
    return modes.value.find((m) => m.id === id)?.name ?? '';
  }

  return { modes, modesLoaded, loadModes, modeName };
}
