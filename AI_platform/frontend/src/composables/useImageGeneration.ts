import { computed, ref, watch } from 'vue';
import { AttachmentApiError } from '../api/attachments';
import {
  generateImage,
  IMAGE_GEN_DEFAULT_SIZE,
  IMAGE_GEN_SIZES,
  type ImageGenResult,
} from '../api/imageGeneration';

/**
 * 圖片生成（第三階段模組 E，D-049）
 * - 只接自架 OpenAI 相容生圖伺服器（PO 2026-12-02 決定）；模型名稱、網址與尺寸記在這台瀏覽器。
 * - 「生圖」開啟時，輸入框的文字就是提示詞，按發送會生成一張圖（本機生成，不計費，不另外確認）。
 * - 每個對話同時只跑一張；切換、刪除對話或離開頁面時可以中止（後端會取消請求並記為已中止）。
 */
export const IMAGE_GEN_STORAGE_KEY = 'ai_platform_image_gen';

export interface ImageGenSettings {
  model: string;
  baseUrl: string;
  size: string;
}

export type ImageGenOutcome =
  | { ok: true; result: ImageGenResult }
  | {
      ok: false;
      aborted: boolean;
      /** 後端已經寫入提示詞與失敗的回覆（重新載入訊息就會看到錯誤卡） */
      messagesWritten: boolean;
      message: string;
    };

function readSettings(): ImageGenSettings {
  const fallback: ImageGenSettings = { model: '', baseUrl: '', size: IMAGE_GEN_DEFAULT_SIZE };
  try {
    const raw = localStorage.getItem(IMAGE_GEN_STORAGE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw);
    return {
      model: typeof parsed?.model === 'string' ? parsed.model : '',
      baseUrl: typeof parsed?.baseUrl === 'string' ? parsed.baseUrl : '',
      size: (IMAGE_GEN_SIZES as readonly string[]).includes(parsed?.size) ? parsed.size : IMAGE_GEN_DEFAULT_SIZE,
    };
  } catch {
    return fallback;
  }
}

export function useImageGeneration() {
  const imageGenMode = ref(false);
  const imageGenSettings = ref<ImageGenSettings>(readSettings());
  const imageGenRunning = ref<Record<number, boolean>>({});
  const controllers: Record<number, AbortController> = {};

  watch(
    imageGenSettings,
    (val) => {
      try {
        localStorage.setItem(IMAGE_GEN_STORAGE_KEY, JSON.stringify(val));
      } catch {
        // 無法寫入 localStorage 時只是不記住設定
      }
    },
    { deep: true }
  );

  const imageGenReady = computed(
    () => !!imageGenSettings.value.model.trim() && !!imageGenSettings.value.baseUrl.trim()
  );

  function setRunning(convId: number, value: boolean) {
    imageGenRunning.value = { ...imageGenRunning.value, [convId]: value };
  }

  function cancelImageGeneration(convId: number) {
    controllers[convId]?.abort();
    delete controllers[convId];
  }

  function cancelAllImageGeneration() {
    Object.keys(controllers).forEach((k) => cancelImageGeneration(Number(k)));
  }

  async function runImageGeneration(convId: number, prompt: string): Promise<ImageGenOutcome> {
    const s = imageGenSettings.value;
    const controller = new AbortController();
    controllers[convId]?.abort();
    controllers[convId] = controller;
    setRunning(convId, true);
    try {
      const result = await generateImage(
        convId,
        prompt,
        { model: s.model.trim(), baseUrl: s.baseUrl.trim(), size: s.size },
        controller.signal
      );
      return { ok: true, result };
    } catch (err: any) {
      if (err?.name === 'AbortError' || controller.signal.aborted) {
        return { ok: false, aborted: true, messagesWritten: true, message: '已停止生圖' };
      }
      if (err instanceof AttachmentApiError) {
        const written = typeof err.payload.details?.assistant_message_id === 'number';
        return { ok: false, aborted: false, messagesWritten: written, message: err.friendlyMessage };
      }
      return { ok: false, aborted: false, messagesWritten: false, message: err?.message || '生圖失敗' };
    } finally {
      if (controllers[convId] === controller) delete controllers[convId];
      setRunning(convId, false);
    }
  }

  return {
    imageGenMode,
    imageGenSettings,
    imageGenRunning,
    imageGenReady,
    runImageGeneration,
    cancelImageGeneration,
    cancelAllImageGeneration,
  };
}
