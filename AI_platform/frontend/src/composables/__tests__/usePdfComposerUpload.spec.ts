import { describe, it, expect, vi, beforeEach } from 'vitest';
import { ref } from 'vue';

// P-12 第 2 次：ChatView 抽出的輸入框 PDF 上傳與拖放 composable 單元測試（上傳 API 以 mock 取代，不連網）
const uploadAttachmentMock = vi.fn();
vi.mock('../../api/attachments', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/attachments')>();
  return { ...actual, uploadAttachment: (...args: any[]) => uploadAttachmentMock(...args) };
});

import { usePdfComposerUpload, hasDragFiles } from '../usePdfComposerUpload';

function makeDeps(overrides: Record<string, any> = {}) {
  return {
    activeConvId: ref<number | null>(7),
    ensureConversation: vi.fn(async () => {}),
    clearErrors: vi.fn(),
    setError: vi.fn(),
    onUploaded: vi.fn(),
    isPdfPanelOpen: vi.fn(() => false),
    canUploadToPanel: vi.fn(() => true),
    uploadToPanel: vi.fn(),
    canQuickUpload: vi.fn(() => true),
    ...overrides,
  };
}

function fileDragEvent(type: string, file?: File) {
  const files = file ? [file] : [];
  return {
    type,
    preventDefault: vi.fn(),
    dataTransfer: { types: ['Files'], files },
  } as unknown as DragEvent;
}

const pdf = () => new File(['%PDF-1.4'], 'a.pdf', { type: 'application/pdf' });

describe('usePdfComposerUpload', () => {
  beforeEach(() => {
    uploadAttachmentMock.mockReset();
  });

  it('hasDragFiles 只認檔案拖曳', () => {
    expect(hasDragFiles(fileDragEvent('dragenter'))).toBe(true);
    expect(hasDragFiles({ dataTransfer: { types: ['text/plain'], files: [] } } as any)).toBe(false);
    expect(hasDragFiles({ dataTransfer: null } as any)).toBe(false);
  });

  it('拖放遮罩用進出計數，子元素進出不會閃掉', () => {
    const c = usePdfComposerUpload(makeDeps());
    c.onChatDragEnter(fileDragEvent('dragenter'));
    c.onChatDragEnter(fileDragEvent('dragenter'));
    c.onChatDragLeave(fileDragEvent('dragleave'));
    expect(c.isChatDragOver.value).toBe(true);
    c.onChatDragLeave(fileDragEvent('dragleave'));
    expect(c.isChatDragOver.value).toBe(false);
  });

  it('面板開啟時拖放交給面板，不走快速上傳（D-035）', () => {
    const deps = makeDeps({ isPdfPanelOpen: vi.fn(() => true) });
    const c = usePdfComposerUpload(deps);
    const f = pdf();
    c.onChatDrop(fileDragEvent('drop', f));
    expect(deps.uploadToPanel).toHaveBeenCalledWith(f);
    expect(uploadAttachmentMock).not.toHaveBeenCalled();
    expect(c.isChatDragOver.value).toBe(false);
  });

  it('面板開啟但串流中時，拖放不做任何事', () => {
    const deps = makeDeps({ isPdfPanelOpen: vi.fn(() => true), canUploadToPanel: vi.fn(() => false) });
    const c = usePdfComposerUpload(deps);
    c.onChatDrop(fileDragEvent('drop', pdf()));
    expect(deps.uploadToPanel).not.toHaveBeenCalled();
    expect(uploadAttachmentMock).not.toHaveBeenCalled();
  });

  it('面板關閉時快速上傳到目前對話，成功後掛到輸入框', async () => {
    const uploaded = { id: 11, filename: 'a.pdf' } as any;
    uploadAttachmentMock.mockResolvedValue(uploaded);
    const deps = makeDeps();
    const c = usePdfComposerUpload(deps);
    await c.handleQuickPdfUpload(pdf());
    expect(uploadAttachmentMock).toHaveBeenCalledWith(7, expect.any(File), expect.any(Object));
    expect(deps.clearErrors).toHaveBeenCalledWith(7);
    expect(deps.onUploaded).toHaveBeenCalledWith(uploaded);
    expect(c.composerAttachment.value).toEqual(uploaded);
    expect(c.composerUploadState.value).toBe('idle');
  });

  it('上傳期間切到別的對話，結果不掛到新對話', async () => {
    let resolveUpload: (v: any) => void = () => {};
    uploadAttachmentMock.mockReturnValue(new Promise(r => { resolveUpload = r; }));
    const deps = makeDeps();
    const c = usePdfComposerUpload(deps);
    const p = c.handleQuickPdfUpload(pdf());
    expect(c.composerUploadState.value).toBe('uploading');
    deps.activeConvId.value = 8;
    resolveUpload({ id: 12 });
    await p;
    expect(deps.onUploaded).not.toHaveBeenCalled();
    expect(c.composerAttachment.value).toBeNull();
  });

  it('沒有對話時先建立對話', async () => {
    uploadAttachmentMock.mockResolvedValue({ id: 13 });
    const activeConvId = ref<number | null>(null);
    const deps = makeDeps({
      activeConvId,
      ensureConversation: vi.fn(async () => { activeConvId.value = 99; }),
    });
    const c = usePdfComposerUpload(deps);
    await c.handleQuickPdfUpload(pdf());
    expect(deps.ensureConversation).toHaveBeenCalled();
    expect(uploadAttachmentMock).toHaveBeenCalledWith(99, expect.any(File), expect.any(Object));
  });

  it('上傳失敗顯示錯誤；取消上傳不顯示錯誤', async () => {
    uploadAttachmentMock.mockRejectedValueOnce(new Error('檔案太大'));
    const deps = makeDeps();
    const c = usePdfComposerUpload(deps);
    await c.handleQuickPdfUpload(pdf());
    expect(deps.setError).toHaveBeenCalledWith(7, '檔案太大');

    uploadAttachmentMock.mockImplementationOnce((_id: number, _f: File, opts: any) =>
      new Promise((_r, reject) => {
        opts.signal.addEventListener('abort', () => {
          const e = new Error('上傳已取消');
          e.name = 'AbortError';
          reject(e);
        });
      })
    );
    deps.setError.mockClear();
    const p = c.handleQuickPdfUpload(pdf());
    c.cancelComposerUpload();
    await p;
    expect(deps.setError).not.toHaveBeenCalled();
    expect(c.composerUploadState.value).toBe('idle');
  });

  it('串流或預估中不接受快速上傳', () => {
    const deps = makeDeps({ canQuickUpload: vi.fn(() => false) });
    const c = usePdfComposerUpload(deps);
    c.onChatDrop(fileDragEvent('drop', pdf()));
    expect(uploadAttachmentMock).not.toHaveBeenCalled();
  });
});
