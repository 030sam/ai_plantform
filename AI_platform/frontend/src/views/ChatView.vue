<script setup lang="ts">
import { ref, watch, onMounted, nextTick } from 'vue';
import MessageHistory, { ChatMessage } from '../components/MessageHistory.vue';
import StreamingMessage from '../components/StreamingMessage.vue';
import ModelSelectorWidget from '../components/ModelSelectorWidget.vue';
import ConversationSidebar, { SidebarConversationItem } from '../components/ConversationSidebar.vue';
import { useThrottledStream } from '../composables/useThrottledStream';
import { fetchSSE } from '../api/sse';

type ConversationItem = SidebarConversationItem;

interface APIKeyItem {
  id: number;
  alias: string;
  provider: string;
  billing_mode: string;
}

const conversations = ref<ConversationItem[]>([]);
const activeConvId = ref<number | null>(null);
const activeConvTitle = ref('新對話');
const messages = ref<ChatMessage[]>([]);

const keys = ref<APIKeyItem[]>([]);
const selectedKeyId = ref<number | null>(null);
const selectedModel = ref('gemini-2.5-flash');

watch(selectedKeyId, (newVal) => {
  try {
    if (newVal !== null) {
      localStorage.setItem('ai_platform_selected_key_id', String(newVal));
    }
  } catch (e) {
    // ignore
  }
});

function onModelQuickSelect(newModelId: string) {
  selectedModel.value = newModelId;
  try {
    localStorage.setItem('ai_platform_selected_model', newModelId);
  } catch (e) {
    // ignore
  }
  // 自動適配相符供應商的金鑰
  const provider = newModelId.includes('gemini') ? 'gemini' : 'anthropic';
  const matchingKey = keys.value.find(k => k.provider.toLowerCase() === provider);
  if (matchingKey) {
    selectedKeyId.value = matchingKey.id;
  }
}

const inputText = ref('');
const isStreaming = ref(false);
const errorBanner = ref('');
let abortController: AbortController | null = null;

const { displayedText, appendChunk, flush, reset } = useThrottledStream(50);
const messagesContainer = ref<HTMLElement | null>(null);

function scrollToBottom() {
  nextTick(() => {
    if (messagesContainer.value) {
      messagesContainer.value.scrollTop = messagesContainer.value.scrollHeight;
    }
  });
}

async function loadConversations() {
  try {
    const res = await fetch('/api/conversations');
    if (res.ok) {
      conversations.value = await res.json();
      if (conversations.value.length > 0 && !activeConvId.value) {
        selectConversation(conversations.value[0].id);
      }
    }
  } catch (err) {
    console.error('載入對話清單失敗:', err);
  }
}

async function loadKeys() {
  try {
    const res = await fetch('/api/keys');
    if (res.ok) {
      keys.value = await res.json();
      if (keys.value.length > 0 && !selectedKeyId.value) {
        let savedKeyId: number | null = null;
        try {
          const raw = localStorage.getItem('ai_platform_selected_key_id');
          if (raw) {
            const parsed = Number(raw);
            if (keys.value.some(k => k.id === parsed)) {
              savedKeyId = parsed;
            }
          }
        } catch (e) {
          // ignore
        }
        selectedKeyId.value = savedKeyId ?? keys.value[0].id;
      }
    }
  } catch (err) {
    console.error('載入金鑰失敗:', err);
  }
}

async function createNewConversation() {
  try {
    const res = await fetch('/api/conversations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: '新對話' }),
    });
    if (res.ok) {
      const newConv = await res.json();
      await loadConversations();
      selectConversation(newConv.id);
    }
  } catch (err) {
    console.error('建立對話失敗:', err);
  }
}

async function renameConversation(id: number, newTitle: string) {
  try {
    const res = await fetch(`/api/conversations/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: newTitle }),
    });
    if (res.ok) {
      const updated: ConversationItem = await res.json();
      const idx = conversations.value.findIndex(c => c.id === id);
      if (idx !== -1) {
        conversations.value[idx] = updated;
      }
      if (activeConvId.value === id) {
        activeConvTitle.value = updated.title;
      }
      await loadConversations();
    }
  } catch (err) {
    console.error('修改對話標籤失敗:', err);
  }
}

async function togglePinConversation(id: number, isPinned: boolean) {
  try {
    const res = await fetch(`/api/conversations/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ is_pinned: isPinned }),
    });
    if (res.ok) {
      await loadConversations();
    }
  } catch (err) {
    console.error('置頂狀態更新失敗:', err);
  }
}

async function deleteConversation(id: number) {
  try {
    const res = await fetch(`/api/conversations/${id}`, {
      method: 'DELETE',
    });
    if (res.ok || res.status === 204) {
      conversations.value = conversations.value.filter(c => c.id !== id);
      if (activeConvId.value === id) {
        if (conversations.value.length > 0) {
          await selectConversation(conversations.value[0].id);
        } else {
          activeConvId.value = null;
          activeConvTitle.value = '新對話';
          messages.value = [];
        }
      }
    }
  } catch (err) {
    console.error('刪除對話失敗:', err);
  }
}

async function selectConversation(id: number) {
  activeConvId.value = id;
  const found = conversations.value.find(c => c.id === id);
  activeConvTitle.value = found ? found.title : '對話';
  
  try {
    const res = await fetch(`/api/conversations/${id}/messages`);
    if (res.ok) {
      messages.value = await res.json();
      scrollToBottom();
    }
  } catch (err) {
    console.error('載入訊息失敗:', err);
  }
}

async function sendMessage() {
  const text = inputText.value.trim();
  if (!text || isStreaming.value) return;

  if (!activeConvId.value) {
    await createNewConversation();
  }
  if (!selectedKeyId.value) {
    errorBanner.value = '請先在上方選擇可用的 API Key (若無請至金鑰管理頁建立)';
    return;
  }

  errorBanner.value = '';
  inputText.value = '';
  isStreaming.value = true;
  reset();

  // 樂觀加入使用者訊息
  const tempUserMsg: ChatMessage = {
    id: Date.now(),
    conversation_id: activeConvId.value!,
    role: 'user',
    status: 'completed',
    content_blocks: [{ type: 'text', text }],
    created_at: new Date().toISOString(),
  };
  messages.value.push(tempUserMsg);
  scrollToBottom();

  abortController = new AbortController();

  try {
    await fetchSSE(
      `/api/conversations/${activeConvId.value}/chat`,
      {
        content_blocks: [{ type: 'text', text }],
        api_key_id: selectedKeyId.value,
        model: selectedModel.value,
      },
      {
        onDelta: (data) => {
          appendChunk(data.text);
          scrollToBottom();
        },
        onError: (errData) => {
          const err = errData?.error;
          const upstream = err?.upstream_message ? `：${err.upstream_message}` : '';
          errorBanner.value = `[${err?.code || 'ERROR'}] ${err?.message || '發生錯誤'}${upstream}`;
        },
        onDone: async () => {
          flush();
          isStreaming.value = false;
          // 重新載入最新狀態與標題
          await loadConversations();
          await selectConversation(activeConvId.value!);
        },
      },
      abortController.signal
    );
  } catch (err: any) {
    if (err.name === 'AbortError') {
      console.log('使用者手動中止生成');
    } else {
      errorBanner.value = err.message || '連線錯誤';
    }
    flush();
    isStreaming.value = false;
    await selectConversation(activeConvId.value!);
  } finally {
    abortController = null;
  }
}

function stopGeneration() {
  if (abortController) {
    abortController.abort();
    abortController = null;
  }
}

onMounted(() => {
  try {
    const saved = localStorage.getItem('ai_platform_selected_model');
    if (saved) {
      selectedModel.value = saved;
    }
  } catch (e) {
    // ignore
  }
  loadConversations();
  loadKeys();
});
</script>

<template>
  <div class="chat-container">
    <!-- 左側現代化對話清單側邊欄 -->
    <ConversationSidebar
      :conversations="conversations"
      :active-conv-id="activeConvId"
      @select="selectConversation"
      @create="createNewConversation"
      @rename="renameConversation"
      @toggle-pin="togglePinConversation"
      @delete="deleteConversation"
    />

    <!-- 右側對話區域 -->
    <section class="chat-main">
      <!-- 頂部模型與 Key 控制列 -->
      <header class="chat-header">
        <div class="conv-heading">
          <h2>{{ activeConvTitle }}</h2>
        </div>

        <div class="controls">
          <div class="control-group">
            <label>金鑰：</label>
            <select v-model="selectedKeyId" :disabled="isStreaming">
              <option v-for="k in keys" :key="k.id" :value="k.id">
                {{ k.alias }} ({{ k.provider }})
              </option>
            </select>
          </div>
        </div>
      </header>

      <!-- 錯誤橫幅 -->
      <div v-if="errorBanner" class="error-banner">
        ⚠️ {{ errorBanner }}
      </div>

      <!-- 訊息列表滾動區 -->
      <div class="messages-container" ref="messagesContainer">
        <MessageHistory :messages="messages" />
        <StreamingMessage
          v-if="isStreaming"
          :text="displayedText"
          :model-name="selectedModel"
        />
      </div>

      <!-- 底部輸入列 -->
      <footer class="chat-input-area">
        <div class="input-wrapper">
          <textarea
            v-model="inputText"
            placeholder="輸入訊息... (Enter 發送，Shift+Enter 換行)"
            rows="3"
            @keydown.enter.exact.prevent="sendMessage"
          ></textarea>

          <div class="input-actions">
            <button
              v-if="isStreaming"
              class="stop-btn"
              @click="stopGeneration"
            >
              ⏹ 停止生成
            </button>
            <button
              v-else
              class="send-btn"
              :disabled="!inputText.trim()"
              @click="sendMessage"
            >
              發送 ➔
            </button>
          </div>
        </div>
      </footer>
    </section>

    <!-- 右下角現代化 AI 模型快速選擇器 (每 ROW 2 個，上限 6 個) -->
    <ModelSelectorWidget
      v-model="selectedModel"
      @change="onModelQuickSelect"
    />
  </div>
</template>

<style scoped>
.chat-container {
  display: flex;
  height: calc(100vh - 64px);
  background-color: var(--color-bg-base);
  position: relative;
}

.chat-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  background-color: var(--color-bg-base);
  position: relative;
}

.chat-header {
  height: 64px;
  padding: 0 28px;
  background: rgba(15, 23, 42, 0.75);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.conv-heading h2 {
  font-size: 1.05rem;
  font-weight: 700;
  color: var(--color-text-main);
  letter-spacing: -0.01em;
}

.controls {
  display: flex;
  gap: 14px;
}

.control-group {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.82rem;
  color: var(--color-text-muted);
}

.control-group select {
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid rgba(255, 255, 255, 0.12);
  background-color: var(--color-bg-card);
  color: var(--color-text-main);
  font-family: inherit;
  font-size: 0.84rem;
  cursor: pointer;
  outline: none;
  transition: border-color 0.2s;
}

.control-group select:focus {
  border-color: var(--color-primary);
}

.error-banner {
  background: rgba(239, 68, 68, 0.15);
  color: #f87171;
  padding: 10px 28px;
  border-bottom: 1px solid rgba(239, 68, 68, 0.3);
  font-size: 0.88rem;
  display: flex;
  align-items: center;
  gap: 8px;
}

.messages-container {
  flex: 1;
  overflow-y: auto;
  padding: 24px 28px;
}

.chat-input-area {
  padding: 16px 28px;
  background: rgba(15, 23, 42, 0.85);
  backdrop-filter: blur(16px);
  border-top: 1px solid var(--color-border);
}

.input-wrapper {
  max-width: 960px;
  margin: 0 auto;
  position: relative;
}

.input-wrapper textarea {
  width: 100%;
  padding: 14px 16px 44px 16px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: var(--radius-lg);
  background-color: var(--color-bg-input);
  color: var(--color-text-main);
  font-family: inherit;
  font-size: 0.95rem;
  line-height: 1.5;
  resize: none;
  outline: none;
  box-shadow: 0 10px 30px -10px rgba(0, 0, 0, 0.4);
  transition: border-color 0.2s, box-shadow 0.2s;
}

.input-wrapper textarea:focus {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.25), 0 10px 30px -10px rgba(0, 0, 0, 0.4);
}

.input-actions {
  position: absolute;
  right: 14px;
  bottom: 14px;
}

.send-btn, .stop-btn {
  padding: 7px 16px;
  border-radius: var(--radius-sm);
  border: none;
  font-size: 0.86rem;
  cursor: pointer;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 6px;
  transition: all 0.2s ease;
}

.send-btn {
  background: var(--color-primary-gradient);
  color: #ffffff;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.35);
}

.send-btn:hover:not(:disabled) {
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(37, 99, 235, 0.45);
}

.send-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
  box-shadow: none;
}

.stop-btn {
  background: linear-gradient(135deg, #f59e0b, #d97706);
  color: #ffffff;
  box-shadow: 0 4px 12px rgba(245, 158, 11, 0.35);
}

.stop-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(245, 158, 11, 0.45);
}
</style>
