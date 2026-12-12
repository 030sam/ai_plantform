import { describe, expect, it, vi, beforeEach } from 'vitest';
import { ref } from 'vue';

const { deleteAttachment, uploadAttachment } = vi.hoisted(() => ({
  deleteAttachment: vi.fn((_id: number) => Promise.resolve()),
  uploadAttachment: vi.fn(),
}));

vi.mock('../../api/attachments', async () => {
  const actual = await vi.importActual<typeof import('../../api/attachments')>('../../api/attachments');
  return {
    ...actual,
    deleteAttachment,
    uploadAttachment,
  };
});
vi.mock('../../api/vision', () => ({
  checkVisionSupport: vi.fn(() => Promise.resolve({ supports_vision: true })),
  setSelfHostedVision: vi.fn(),
}));

import { useImageAttachments } from '../useImageAttachments';

function attachment(id: number, deduplicated: boolean) {
  return {
    id,
    conversation_id: 1,
    attachment_type: 'image',
    original_filename: `img-${id}.png`,
    mime_type: 'image/png',
    file_size_bytes: 10,
    analysis: null as any,
    created_at: '2026-12-10T00:00:00Z',
    deduplicated,
    image: { width: 1, height: 1 },
  };
}

function setup() {
  return useImageAttachments({
    activeConvId: ref<number | null>(1),
    ensureConversation: async () => undefined,
    setError: () => undefined,
    getVisionTarget: () => ({ model: 'gemini-3.5-flash-lite', apiKeyId: null, baseUrl: '' }),
  });
}

function pngFile(name: string) {
  return new File([new Uint8Array([137, 80, 78, 71])], name, { type: 'image/png' });
}

describe('useImageAttachments 移除附圖（D-065）', () => {
  beforeEach(() => {
    deleteAttachment.mockClear();
    uploadAttachment.mockReset();
  });

  it('新上傳、還沒送出的圖片：移除時順手刪掉伺服器檔案', async () => {
    uploadAttachment.mockResolvedValueOnce(attachment(11, false));
    const imgs = setup();
    await imgs.addImageFiles([pngFile('a.png')]);
    imgs.removeImage(imgs.pendingImages.value[0].localId);
    expect(deleteAttachment).toHaveBeenCalledWith(11);
  });

  it('去重拿到的舊圖片（可能屬於已送出的訊息）：移除時不刪伺服器上的附件', async () => {
    uploadAttachment.mockResolvedValueOnce(attachment(12, true));
    const imgs = setup();
    await imgs.addImageFiles([pngFile('b.png')]);
    expect(imgs.pendingImages.value[0].status).toBe('ready');
    imgs.removeImage(imgs.pendingImages.value[0].localId);
    expect(imgs.pendingImages.value.length).toBe(0);
    expect(deleteAttachment).not.toHaveBeenCalled();
  });
});
