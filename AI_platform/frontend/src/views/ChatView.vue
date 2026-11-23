<script setup lang="ts">
import { ref, onMounted, nextTick } from 'vue';
import MessageHistory, { ChatMessage } from '../components/MessageHistory.vue';
import StreamingMessage from '../components/StreamingMessage.vue';
import { useThrottledStream } from '../composables/useThrottledStream';
import { fetchSSE } from '../api/sse';

interface ConversationItem {
  id: number;
  title: str;
}

interface APIKeyItem {
  id: number;
  alias: str;
  provider: str;
  billing_mode: str;
}

const conversations = ref<ConversationItem[]>([]);
const activeConvId = ref<number | null>(null);
const activeConvTitle = ref('新對話');
const messages = ref<ChatMessage[]>([]);

const keys = ref<APIKeyItem[]>([]);
const selectedKeyId = ref<number | null>(null);
const selectedModel = ref('gemini-3.5-flash-lite');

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
        selectedKeyId.value = keys.value[0].id;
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
      conversations.value.unshift(newConv);
      selectConversation(newConv.id);
    }
  } catch (err) {
    console.error('建立對話失敗:', err);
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
          errorBanner.value = `[${err?.code || 'ERROR'}] ${err?.message || '發生錯誤'}`;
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
  loadConversations();
  loadKeys();
});
</script>

<template>
  <div class="chat-container">
    <!-- 左側對話清單側邊欄 -->
    <aside class="sidebar">
      <div class="sidebar-header">
        <button class="new-chat-btn" @click="createNewConversation">
          <span>＋</span> 新增對話
        </button>
      </div>

      <div class="conv-list">
        <div
          v-for="c in conversations"
          :key="c.id"
          :class="['conv-item', { active: c.id === activeConvId }]"
          @click="selectConversation(c.id)"
        >
          <span class="chat-icon">💬</span>
          <span class="conv-title">{{ c.title }}</span>
        </div>
      </div>
    </aside>

    <!-- 右側對話區域 -->
    <section class="chat-main">
      <!-- 頂部模型與 Key 控制列 -->
      <header class="chat-header">
        <div class="conv-heading">
          <h2>{{ activeConvTitle }}</h2>
        </div>

        <div class="controls">
          <div class="control-group">
            <label>模型：</label>
            <select v-model="selectedModel" :disabled="isStreaming">
              <option value="gemini-3.5-flash-lite">Gemini 3.5 Flash-Lite (免費額度)</option>
              <option value="claude-sonnet-5-5">Claude Sonnet 5.5 (付費/Mock)</option>
            </select>
          </div>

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
  </div>
</template>

<style scoped>
.chat-container {
  display: flex;
  height: calc(100vh - 60px);
}

.sidebar {
  width: 260px;
  background-color: var(--color-bg-sidebar);
  border-right: 1px solid var(--color-border);
  display: flex;
  flex-direction: column;
}

.sidebar-header {
  padding: 16px;
}

.new-chat-btn {
  width: 100%;
  padding: 10px 14px;
  background-color: var(--color-primary);
  color: white;
  border: none;
  border-radius: var(--radius-md);
  cursor: pointer;
  font-weight: 500;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
}

.new-chat-btn:hover {
  background-color: var(--color-primary-hover);
}

.conv-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
}

.conv-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  cursor: pointer;
  margin-bottom: 4px;
  font-size: 0.9rem;
  color: var(--color-text-main);
}

.conv-item:hover {
  background-color: var(--color-bg-surface);
}

.conv-item.active {
  background-color: var(--color-primary-subtle);
  color: var(--color-primary);
  font-weight: 500;
}

.conv-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  background-color: var(--color-bg-base);
}

.chat-header {
  height: 60px;
  padding: 0 24px;
  background-color: var(--color-bg-surface);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.conv-heading h2 {
  font-size: 1.1rem;
}

.controls {
  display: flex;
  gap: 16px;
}

.control-group {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 0.85rem;
}

.control-group select {
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--color-border);
  background-color: var(--color-bg-surface);
  color: var(--color-text-main);
}

.error-banner {
  background-color: #fef2f2;
  color: var(--color-error);
  padding: 10px 24px;
  border-bottom: 1px solid #fecaca;
  font-size: 0.9rem;
}

.messages-container {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}

.chat-input-area {
  padding: 16px 24px;
  background-color: var(--color-bg-surface);
  border-top: 1px solid var(--color-border);
}

.input-wrapper {
  max-width: 900px;
  margin: 0 auto;
  position: relative;
}

.input-wrapper textarea {
  width: 100%;
  padding: 12px 14px;
  padding-bottom: 40px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background-color: var(--color-bg-base);
  color: var(--color-text-main);
  font-family: inherit;
  font-size: 0.95rem;
  resize: none;
  outline: none;
}

.input-wrapper textarea:focus {
  border-color: var(--color-primary);
}

.input-actions {
  position: absolute;
  right: 12px;
  bottom: 12px;
}

.send-btn, .stop-btn {
  padding: 6px 14px;
  border-radius: var(--radius-md);
  border: none;
  font-size: 0.85rem;
  cursor: pointer;
  font-weight: 500;
}

.send-btn {
  background-color: var(--color-primary);
  color: white;
}

.send-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.stop-btn {
  background-color: var(--color-warning);
  color: white;
}
</style>
