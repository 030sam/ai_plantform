import { ref, type Ref } from 'vue';
import { uploadAttachment, AttachmentApiError, looksLikeImageFile, type AttachmentItem } from '../api/attachments';

/**
 * 輸入框 PDF 快速上傳與聊天區拖放（P-12 第 2 次，自 ChatView.vue 抽出；行為不變）。
 * - 拖放遮罩以進出計數處理子元素的 dragenter/dragleave。
 * - D-035：PDF 功能面板開啟時，拖放一律交給面板上傳；關閉時才走輸入框快速上傳。
 * - 上傳成功後的 PDF 面板狀態更新（清單、目前檔案、重設預估）由 ChatView 透過 onUploaded 處理。
 */
export interface PdfComposerUploadDeps {
  activeConvId: Ref<number | null>;
  /** 尚未有對話時先建立一個（ChatView.createNewConversation） */
  ensureConversation: () => Promise<void>;
  /** 開始上傳前清掉該對話與全域的錯誤橫幅 */
  clearErrors: (convId: number) => void;
  setError: (convId: number, msg: string) => void;
  /** 上傳成功且仍在同一對話時呼叫 */
  onUploaded: (att: AttachmentItem) => void;
  isPdfPanelOpen: () => boolean;
  /** 面板開啟時，目前是否允許拖放上傳（串流或 PDF 執行中不允許） */
  canUploadToPanel: () => boolean;
  uploadToPanel: (file: File) => void;
  /** 面板關閉時，目前是否允許快速上傳（串流或預估中不允許） */
  canQuickUpload: () => boolean;
  /** D-046：拖放的是圖片時交給附圖流程（不論 PDF 面板是否開啟）；未提供時維持舊行為 */
  onImageFiles?: (files: File[]) => void;
}

export function hasDragFiles(evt: DragEvent): boolean {
  const dt = evt.dataTransfer;
  if (!dt) return false;
  if (Array.from(dt.types ?? []).includes('Files')) return true;
  return (dt.files?.length ?? 0) > 0;
}

export function usePdfComposerUpload(deps: PdfComposerUploadDeps) {
  const composerAttachment = ref<AttachmentItem | null>(null);
  const composerUploadState = ref<'idle' | 'uploading' | 'analyzing'>('idle');
  const composerUploadProgress = ref(0);
  const composerUploadingFilename = ref('');
  const isChatDragOver = ref(false);
  let composerUploadAbort: AbortController | null = null;
  let dragEnterCounter = 0;

  function onChatDragEnter(evt: DragEvent) {
    if (!hasDragFiles(evt)) return;
    evt.preventDefault();
    dragEnterCounter++;
    isChatDragOver.value = true;
  }

  function onChatDragOver(evt: DragEvent) {
    if (!hasDragFiles(evt)) return;
    evt.preventDefault();
    isChatDragOver.value = true;
  }

  function onChatDragLeave(evt: DragEvent) {
    if (!hasDragFiles(evt)) return;
    dragEnterCounter = Math.max(0, dragEnterCounter - 1);
    if (dragEnterCounter === 0) {
      isChatDragOver.value = false;
    }
  }

  function onChatDrop(evt: DragEvent) {
    evt.preventDefault();
    dragEnterCounter = 0;
    isChatDragOver.value = false;
    const droppedFiles = Array.from(evt.dataTransfer?.files ?? []);
    // D-046：拖放圖片一律附到輸入框（可一次多張），PDF 仍走原本流程
    const imageFiles = droppedFiles.filter((f) => looksLikeImageFile(f));
    if (imageFiles.length > 0 && deps.onImageFiles) {
      deps.onImageFiles(imageFiles);
      return;
    }
    const file = droppedFiles[0];
    if (!file) return;
    // D-035：PDF 功能面板開啟時，拖放一律交給面板上傳（加入面板清單並設為目前檔案），不走聊天快速上傳
    if (deps.isPdfPanelOpen()) {
      if (!deps.canUploadToPanel()) return;
      deps.uploadToPanel(file);
      return;
    }
    if (!deps.canQuickUpload() || composerUploadState.value !== 'idle') return;
    handleQuickPdfUpload(file);
  }

  function cancelComposerUpload() {
    if (composerUploadAbort) {
      composerUploadAbort.abort();
      composerUploadAbort = null;
    }
    composerUploadState.value = 'idle';
    composerUploadProgress.value = 0;
    composerUploadingFilename.value = '';
  }

  function detachComposerAttachment() {
    composerAttachment.value = null;
  }

  async function handleQuickPdfUpload(file: File) {
    if (composerUploadState.value !== 'idle') return;
    if (!deps.activeConvId.value) {
      await deps.ensureConversation();
      if (!deps.activeConvId.value) return;
    }
    const targetConvId = deps.activeConvId.value;

    deps.clearErrors(targetConvId);
    composerUploadState.value = 'uploading';
    composerUploadProgress.value = 0;
    composerUploadingFilename.value = file.name;
    composerUploadAbort = new AbortController();

    try {
      const uploaded = await uploadAttachment(targetConvId, file, {
        signal: composerUploadAbort.signal,
        onProgress: (pct) => {
          composerUploadProgress.value = pct;
          if (pct >= 100) {
            composerUploadState.value = 'analyzing';
          }
        },
      });
      if (deps.activeConvId.value !== targetConvId) return;

      composerAttachment.value = uploaded;
      deps.onUploaded(uploaded);
      composerAttachment.value = uploaded;
    } catch (err: any) {
      if (err?.name === 'AbortError') return;
      const msg =
        err instanceof AttachmentApiError
          ? err.friendlyMessage
          : err?.message || 'PDF 上傳失敗，請確認格式後重試';
      deps.setError(targetConvId, msg);
    } finally {
      composerUploadAbort = null;
      composerUploadState.value = 'idle';
      composerUploadProgress.value = 0;
      composerUploadingFilename.value = '';
    }
  }

  return {
    composerAttachment,
    composerUploadState,
    composerUploadProgress,
    composerUploadingFilename,
    isChatDragOver,
    onChatDragEnter,
    onChatDragOver,
    onChatDragLeave,
    onChatDrop,
    cancelComposerUpload,
    detachComposerAttachment,
    handleQuickPdfUpload,
  };
}
