import { computed, ref, type Ref } from 'vue';
import {
  AttachmentApiError,
  MAX_IMAGE_MB,
  MAX_IMAGES_PER_MESSAGE,
  deleteAttachment,
  isSupportedImageFile,
  uploadAttachment,
  type AttachmentItem,
} from '../api/attachments';
import { checkVisionSupport, setSelfHostedVision, type VisionSupport, type VisionTarget } from '../api/vision';

/**
 * 輸入框附圖（第三階段第二批模組 D，P3-23，D-045 / D-046）
 * - 貼上（Ctrl+V）、拖放、按鈕選圖；每則最多 4 張、單張 10 MB（後端會再檢查）。
 * - 選好就先上傳（拿到 attachment_id），送出時訊息只帶 attachment_id（#7）。
 * - 查詢目前模型能不能看圖；自架模型可勾選「支援看圖」。
 */
export interface PendingImage {
  localId: number;
  filename: string;
  previewUrl: string;
  status: 'uploading' | 'ready' | 'error';
  attachment: AttachmentItem | null;
  error: string | null;
}

export interface ImageAttachmentsDeps {
  activeConvId: Ref<number | null>;
  ensureConversation: () => Promise<void>;
  setError: (convId: number, msg: string) => void;
  /** 目前送出要用的模型、金鑰與自架網址（與 /chat 相同規則） */
  getVisionTarget: () => VisionTarget;
}

const EXT_BY_MIME: Record<string, string> = {
  'image/png': 'png',
  'image/jpeg': 'jpg',
  'image/jpg': 'jpg',
  'image/webp': 'webp',
};

function createObjectUrl(file: File): string {
  try {
    return typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function' ? URL.createObjectURL(file) : '';
  } catch {
    return '';
  }
}

function revokeObjectUrl(url: string) {
  try {
    if (url && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(url);
  } catch {
    /* 忽略 */
  }
}

/** 貼上的截圖常常沒有副檔名或叫 image.png，補上伺服器接受的副檔名 */
function normalizeImageFile(file: File): File {
  if (/\.(png|jpe?g|webp)$/i.test(file.name || '')) return file;
  const ext = EXT_BY_MIME[(file.type || '').toLowerCase()];
  if (!ext) return file;
  const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14);
  return new File([file], `貼上的圖片-${stamp}.${ext}`, { type: file.type });
}

export function useImageAttachments(deps: ImageAttachmentsDeps) {
  const pendingImages = ref<PendingImage[]>([]);
  const visionInfo = ref<VisionSupport | null>(null);
  const visionChecking = ref(false);
  const visionError = ref<string | null>(null);
  let localSeq = 0;
  let visionReqSeq = 0;

  const readyImages = computed(() => pendingImages.value.filter((p) => p.status === 'ready' && p.attachment));
  const isUploadingImages = computed(() => pendingImages.value.some((p) => p.status === 'uploading'));
  const hasImageErrors = computed(() => pendingImages.value.some((p) => p.status === 'error'));
  /** 有附圖且模型確定不能看圖（查詢中或查詢失敗時不擋，交給後端判斷） */
  const visionBlocked = computed(
    () => readyImages.value.length > 0 && visionInfo.value !== null && !visionInfo.value.supports_vision
  );

  function patch(localId: number, changes: Partial<PendingImage>) {
    pendingImages.value = pendingImages.value.map((p) => (p.localId === localId ? { ...p, ...changes } : p));
  }

  async function addImageFiles(files: File[]): Promise<void> {
    const candidates = files.filter(Boolean);
    if (candidates.length === 0) return;
    if (!deps.activeConvId.value) {
      await deps.ensureConversation();
      if (!deps.activeConvId.value) return;
    }
    const convId = deps.activeConvId.value;

    const unsupported = candidates.filter((f) => !isSupportedImageFile(f));
    if (unsupported.length > 0) {
      deps.setError(convId, `只支援 png、jpg、webp 圖片（${unsupported.map((f) => f.name || '貼上的內容').join('、')} 未加入）`);
    }
    const supported = candidates.filter((f) => isSupportedImageFile(f));
    const room = MAX_IMAGES_PER_MESSAGE - pendingImages.value.length;
    if (supported.length > room) {
      deps.setError(convId, `每則訊息最多附 ${MAX_IMAGES_PER_MESSAGE} 張圖片，多出的 ${supported.length - Math.max(room, 0)} 張未加入`);
    }
    const accepted = supported.slice(0, Math.max(room, 0));
    const maxBytes = MAX_IMAGE_MB * 1024 * 1024;

    await Promise.all(
      accepted.map(async (raw) => {
        const file = normalizeImageFile(raw);
        const localId = ++localSeq;
        if (file.size > maxBytes) {
          deps.setError(convId, `「${file.name}」超過 ${MAX_IMAGE_MB} MB，未加入`);
          return;
        }
        pendingImages.value = [
          ...pendingImages.value,
          { localId, filename: file.name, previewUrl: createObjectUrl(file), status: 'uploading', attachment: null, error: null },
        ];
        try {
          const uploaded = await uploadAttachment(convId, file);
          if (deps.activeConvId.value !== convId) return;
          // 同一張圖重複加入（後端去重回傳同一個附件）時只保留一張
          if (pendingImages.value.some((p) => p.localId !== localId && p.attachment?.id === uploaded.id)) {
            removeImage(localId, false);
            return;
          }
          patch(localId, { status: 'ready', attachment: uploaded });
        } catch (err: any) {
          const msg = err instanceof AttachmentApiError ? err.friendlyMessage : err?.message || '圖片上傳失敗';
          patch(localId, { status: 'error', error: msg });
        }
      })
    );
  }

  /**
   * 移除一張圖；已上傳但還沒送出的圖片順手從伺服器刪掉（失敗不影響畫面）。
   * D-065：後端去重（deduplicated）時回傳的是這個對話裡「已經存在的同一張圖」，
   * 它可能屬於之前已送出的訊息或生成的圖片，不能刪，否則舊訊息的圖片會跟著消失。
   */
  function removeImage(localId: number, deleteOnServer = true) {
    const target = pendingImages.value.find((p) => p.localId === localId);
    if (!target) return;
    pendingImages.value = pendingImages.value.filter((p) => p.localId !== localId);
    revokeObjectUrl(target.previewUrl);
    if (deleteOnServer && target.attachment && !target.attachment.deduplicated) {
      deleteAttachment(target.attachment.id).catch(() => undefined);
    }
  }

  /** 送出後清空（圖片已屬於該則訊息，不刪伺服器檔案） */
  function takeReadyImages(): PendingImage[] {
    const taken = readyImages.value;
    pendingImages.value = pendingImages.value.filter((p) => !taken.includes(p));
    return taken;
  }

  /** 送出被擋（例如模型不能看圖）時把圖片放回去，讓使用者改設定後再送 */
  function restoreImages(images: PendingImage[]) {
    if (images.length === 0) return;
    const existing = new Set(pendingImages.value.map((p) => p.localId));
    pendingImages.value = [...images.filter((p) => !existing.has(p.localId)), ...pendingImages.value];
  }

  /** 切換對話時丟掉未送出的圖片（伺服器上的檔案會隨對話刪除） */
  function clearImages() {
    pendingImages.value.forEach((p) => revokeObjectUrl(p.previewUrl));
    pendingImages.value = [];
  }

  function onComposerPaste(evt: ClipboardEvent) {
    const items = Array.from(evt.clipboardData?.items ?? []);
    const files = items
      .filter((it) => it.kind === 'file' && (it.type || '').startsWith('image/'))
      .map((it) => it.getAsFile())
      .filter((f): f is File => Boolean(f));
    if (files.length === 0) return; // 一般文字照常貼上
    evt.preventDefault();
    addImageFiles(files);
  }

  async function refreshVision(): Promise<void> {
    const target = deps.getVisionTarget();
    if (!target.model) {
      visionInfo.value = null;
      return;
    }
    const seq = ++visionReqSeq;
    visionChecking.value = true;
    visionError.value = null;
    try {
      const info = await checkVisionSupport(target);
      if (seq === visionReqSeq) visionInfo.value = info;
    } catch (err: any) {
      if (seq === visionReqSeq) {
        visionInfo.value = null;
        visionError.value = err instanceof AttachmentApiError ? err.friendlyMessage : '無法確認模型是否支援看圖';
      }
    } finally {
      if (seq === visionReqSeq) visionChecking.value = false;
    }
  }

  async function setSelfHostedVisionFlag(value: boolean): Promise<void> {
    const target = deps.getVisionTarget();
    try {
      visionInfo.value = await setSelfHostedVision(target, value);
      visionError.value = null;
    } catch (err: any) {
      visionError.value = err instanceof AttachmentApiError ? err.friendlyMessage : '無法儲存「支援看圖」設定';
    }
  }

  return {
    pendingImages,
    readyImages,
    isUploadingImages,
    hasImageErrors,
    visionInfo,
    visionChecking,
    visionError,
    visionBlocked,
    addImageFiles,
    removeImage,
    takeReadyImages,
    restoreImages,
    clearImages,
    onComposerPaste,
    refreshVision,
    setSelfHostedVisionFlag,
  };
}
