import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import MessageHistory, { type ChatMessage } from '../MessageHistory.vue';

// D-063（D-041 後續）：長文件問答的回答下方列出引用頁碼

function msg(over: Partial<ChatMessage>): ChatMessage {
  return {
    id: 1,
    conversation_id: 1,
    role: 'assistant',
    status: 'completed',
    content_blocks: [{ type: 'text', text: '答案在第 3 頁。' }],
    metadata: null,
    created_at: '2026-12-10T00:00:00Z',
    ...over,
  } as ChatMessage;
}

const retrieval = {
  passage_count: 3,
  passages: [
    { page_start: 12, page_end: 12, score: 0.9 },
    { page_start: 3, page_end: 4, score: 0.88 },
    { page_start: 5, page_end: 5, score: 0.84 },
  ],
  embedding_model: 'intfloat/multilingual-e5-small',
};

describe('MessageHistory 引用頁碼', () => {
  it('長文件問答的回答下方列出合併後的頁碼', () => {
    const w = mount(MessageHistory, {
      props: {
        messages: [
          msg({ id: 1, role: 'user', content_blocks: [{ type: 'text', text: '問題' }] }),
          msg({ id: 2, metadata: { action_id: 'qa', retrieval } }),
        ],
      },
    });
    const box = w.find('[data-testid="message-citations"]');
    expect(box.exists()).toBe(true);
    expect(w.find('[data-testid="message-citation-pages"]').text()).toBe('第 3–5、12 頁');
  });

  it('沒有檢索資料、或還在產生中的回答不顯示', () => {
    const w = mount(MessageHistory, {
      props: {
        messages: [
          msg({ id: 1, role: 'user', content_blocks: [{ type: 'text', text: '問題' }] }),
          msg({ id: 2, metadata: { action_id: 'summary' } }),
          msg({ id: 3, role: 'user', content_blocks: [{ type: 'text', text: '問題 2' }] }),
          msg({ id: 4, status: 'streaming', metadata: { action_id: 'qa', retrieval } }),
        ],
      },
    });
    expect(w.find('[data-testid="message-citations"]').exists()).toBe(false);
  });
});
