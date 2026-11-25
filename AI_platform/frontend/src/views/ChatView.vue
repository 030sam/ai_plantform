<script setup lang="ts">
import { ref, computed, watch, onMounted, nextTick } from 'vue';
import {
  KeyRound,
  ArrowUp,
  Square,
  Sparkles,
  CircleAlert,
  X,
  Code,
  Languages,
  FileText,
  Lightbulb,
} from 'lucide-vue-next';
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

// ---- 介面狀態 (新版首頁互動) ----
const textareaEl = ref<HTMLTextAreaElement | null>(null);

const suggestions = [
  { icon: Code, title: '協助除錯', desc: '貼上錯誤訊息，一起找出原因', prompt: '我遇到一個錯誤，請幫我分析可能的原因與修正方式：\n\n' },
  { icon: Languages, title: '翻譯與潤飾', desc: '中英互譯，讓語氣更自然', prompt: '請幫我把下面這段文字翻譯並潤飾成自然流暢的英文：\n\n' },
  { icon: FileText, title: '整理摘要', desc: '把長文濃縮成重點', prompt: '請幫我把以下內容整理成條列式重點摘要：\n\n' },
  { icon: Lightbulb, title: '激發靈感', desc: '腦力激盪與方案比較', prompt: '我想做一個新專案，請給我 5 個不同方向的點子並比較優缺點。' },
];

function autoResize() {
  const el = textareaEl.value;
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, 200) + 'px';
}

function applySuggestion(prompt: string) {
  inputText.value = prompt;
  nextTick(() => {
    autoResize();
    textareaEl.value?.focus();
  });
}

function onModelQuickSelect(newModelId: string) {
  selectedModel.value = newModelId;
  try {
    localStorage.setItem('ai_platform_selected_model', newModelId);
  } catch (e) {
    // ignore
  }
  // 自動適配相符供應商的金鑰
  const lower = newModelId.toLowerCase();
  const provider =
    lower.includes('gemini') || lower.includes('gemma') || lower === 'antigravity'
      ? 'gemini'
      : 'anthropic';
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

const showEmptyState = computed(() => messages.value.length === 0 && !isStreaming.value);

watch(inputText, () => nextTick(autoResize));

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
    <!-- 左側現代化對話清單側邊欄 (保留漢堡選單：置頂 / 修改標籤 / 刪除) -->
    <ConversationSidebar
      :conversations="conversations"
      :active-conv-id="activeConvId"
      @select="selectConversation"
      @create="createNewConversation"
      @rename="renameConversation"
      @toggle-pin="togglePinConversation"
      @delete="deleteConversation"
    />

    <!-- 右側對話區域 (套用 homepage-redesign 現代化版面) -->
    <section class="chat-main">
      <!-- 頂部標題與 Key 控制列 -->
      <header class="chat-header">
        <div class="conv-heading">
          <h2>{{ activeConvTitle }}</h2>
        </div>

        <div class="controls">
          <label class="key-select">
            <KeyRound :size="15" class="key-icon" />
            <span class="key-label">金鑰</span>
            <select v-model="selectedKeyId" :disabled="isStreaming">
              <option v-for="k in keys" :key="k.id" :value="k.id">
                {{ k.alias }} ({{ k.provider }})
              </option>
            </select>
          </label>
        </div>
      </header>

      <!-- 錯誤橫幅 -->
      <div v-if="errorBanner" class="error-banner">
        <CircleAlert :size="16" />
        <span>{{ errorBanner }}</span>
        <button class="banner-close" type="button" title="關閉" @click="errorBanner = ''">
          <X :size="15" />
        </button>
      </div>

      <!-- 訊息列表滾動區 -->
      <div class="messages-container" ref="messagesContainer">
        <div class="thread">
          <!-- 空狀態：歡迎畫面 + 快速開始 -->
          <div v-if="showEmptyState" class="empty-state">
            <div class="hero-icon">
              <Sparkles :size="28" />
            </div>
            <h3>今天想聊些什麼？</h3>
            <p>選擇一個起點，或直接在下方輸入你的問題</p>

            <div class="suggestion-grid">
              <button
                v-for="s in suggestions"
                :key="s.title"
                type="button"
                class="suggestion-card"
                @click="applySuggestion(s.prompt)"
              >
                <span class="s-icon"><component :is="s.icon" :size="18" /></span>
                <span class="s-text">
                  <span class="s-title">{{ s.title }}</span>
                  <span class="s-desc">{{ s.desc }}</span>
                </span>
              </button>
            </div>
          </div>

          <MessageHistory :messages="messages" />
          <StreamingMessage
            v-if="isStreaming"
            :text="displayedText"
            :model-name="selectedModel"
          />
        </div>
      </div>

      <!-- 底部輸入列 -->
      <footer class="chat-input-area">
        <div class="input-wrapper">
          <textarea
            ref="textareaEl"
            v-model="inputText"
            placeholder="輸入訊息…"
            rows="1"
            @keydown.enter.exact.prevent="sendMessage"
          ></textarea>

          <div class="input-bar">
            <span class="input-hint"><kbd>Enter</kbd> 發送　<kbd>Shift</kbd> + <kbd>Enter</kbd> 換行</span>

            <button
              v-if="isStreaming"
              type="button"
              class="stop-btn"
              @click="stopGeneration"
            >
              <Square :size="13" fill="currentColor" />
              停止生成
            </button>
            <button
              v-else
              type="button"
              class="send-btn"
              :disabled="!inputText.trim()"
              title="發送"
              @click="sendMessage"
            >
              <ArrowUp :size="18" :stroke-width="2.6" />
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

/* ───────── 主對話區 ───────── */
.chat-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  background:
    radial-gradient(900px 380px at 50% -120px, rgba(59, 130, 246, 0.08), transparent 70%),
    var(--color-bg-base);
  position: relative;
}

.chat-header {
  height: 60px;
  flex-shrink: 0;
  padding: 0 28px;
  background: rgba(9, 13, 22, 0.6);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.conv-heading {
  min-width: 0;
}

.conv-heading h2 {
  font-size: 1rem;
  font-weight: 650;
  color: var(--color-text-main);
  letter-spacing: -0.01em;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.controls {
  display: flex;
  gap: 12px;
  flex-shrink: 0;
}

.key-select {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 0 6px 0 12px;
  height: 36px;
  border-radius: var(--radius-full);
  border: 1px solid rgba(255, 255, 255, 0.1);
  background: rgba(255, 255, 255, 0.04);
  font-size: 0.8rem;
  color: var(--color-text-muted);
  transition: border-color 0.2s, background 0.2s;
}

.key-select:focus-within,
.key-select:hover {
  border-color: var(--color-border-hover);
  background: rgba(255, 255, 255, 0.06);
}

.key-icon {
  color: var(--color-primary-hover);
}

.key-select select {
  max-width: 220px;
  height: 100%;
  padding: 0 8px 0 2px;
  border: none;
  background: transparent;
  color: var(--color-text-main);
  font-family: inherit;
  font-size: 0.84rem;
  font-weight: 500;
  cursor: pointer;
  outline: none;
}

.key-select select option {
  background: var(--color-bg-card);
  color: var(--color-text-main);
}

.key-select select:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.error-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 12px 28px 0;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: rgba(239, 68, 68, 0.12);
  border: 1px solid rgba(239, 68, 68, 0.3);
  color: #fca5a5;
  font-size: 0.86rem;
}

.error-banner span {
  flex: 1;
}

.banner-close {
  display: flex;
  border: none;
  background: transparent;
  color: inherit;
  cursor: pointer;
  opacity: 0.7;
  border-radius: 6px;
  padding: 2px;
}

.banner-close:hover {
  opacity: 1;
  background: rgba(255, 255, 255, 0.08);
}

.messages-container {
  flex: 1;
  overflow-y: auto;
  padding: 8px 28px 24px;
}

.thread {
  max-width: 820px;
  margin: 0 auto;
  min-height: 100%;
  display: flex;
  flex-direction: column;
}

/* ───────── 空狀態 ───────── */
.empty-state {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 40px 0 24px;
  animation: rise 0.45s cubic-bezier(0.16, 1, 0.3, 1);
}

.hero-icon {
  width: 64px;
  height: 64px;
  border-radius: 20px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #bfdbfe;
  background: linear-gradient(135deg, rgba(59, 130, 246, 0.28), rgba(139, 92, 246, 0.28));
  border: 1px solid rgba(255, 255, 255, 0.14);
  box-shadow: 0 10px 40px -8px rgba(59, 130, 246, 0.5);
  margin-bottom: 22px;
}

.empty-state h3 {
  font-size: 1.7rem;
  font-weight: 700;
  letter-spacing: -0.02em;
  background: linear-gradient(135deg, #f8fafc 30%, #93c5fd);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}

.empty-state p {
  margin-top: 8px;
  font-size: 0.95rem;
  color: var(--color-text-muted);
}

.suggestion-grid {
  margin-top: 34px;
  width: 100%;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.suggestion-card {
  display: flex;
  align-items: flex-start;
  gap: 13px;
  padding: 16px;
  text-align: left;
  font-family: inherit;
  border-radius: var(--radius-lg);
  border: 1px solid var(--color-border);
  background: rgba(255, 255, 255, 0.03);
  color: var(--color-text-main);
  cursor: pointer;
  transition: transform 0.2s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.2s, background 0.2s, box-shadow 0.2s;
}

.suggestion-card:hover {
  transform: translateY(-2px);
  border-color: var(--color-border-hover);
  background: rgba(59, 130, 246, 0.07);
  box-shadow: 0 10px 28px -12px rgba(59, 130, 246, 0.45);
}

.s-icon {
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  color: var(--color-primary-hover);
  background: var(--color-primary-subtle);
}

.s-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.s-title {
  font-size: 0.92rem;
  font-weight: 600;
}

.s-desc {
  font-size: 0.8rem;
  color: var(--color-text-muted);
  line-height: 1.45;
}

@keyframes rise {
  from { opacity: 0; transform: translateY(12px); }
  to { opacity: 1; transform: translateY(0); }
}

/* ───────── 輸入區 ───────── */
/* 底部保留空間，讓右下角的模型選擇器不會蓋住輸入框 */
.chat-input-area {
  flex-shrink: 0;
  padding: 8px 28px 76px;
  background: linear-gradient(to top, var(--color-bg-base) 70%, transparent);
}

.input-wrapper {
  max-width: 820px;
  margin: 0 auto;
  padding: 12px 12px 10px 18px;
  border-radius: 22px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  background: var(--color-bg-input);
  box-shadow: 0 16px 40px -16px rgba(0, 0, 0, 0.6);
  transition: border-color 0.2s, box-shadow 0.2s;
}

.input-wrapper:focus-within {
  border-color: var(--color-border-active);
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.2), 0 16px 40px -16px rgba(0, 0, 0, 0.6);
}

.input-wrapper textarea {
  display: block;
  width: 100%;
  min-height: 28px;
  max-height: 200px;
  padding: 4px 0;
  border: none;
  background: transparent;
  color: var(--color-text-main);
  font-family: inherit;
  font-size: 0.97rem;
  line-height: 1.6;
  resize: none;
  outline: none;
}

.input-wrapper textarea::placeholder {
  color: var(--color-text-subtle);
}

.input-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 6px;
}

.input-hint {
  font-size: 0.72rem;
  color: var(--color-text-subtle);
}

.input-hint kbd {
  font-family: var(--font-mono);
  font-size: 0.68rem;
  padding: 1px 5px;
  border-radius: 4px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.05);
  color: var(--color-text-muted);
}

.send-btn,
.stop-btn {
  border: none;
  cursor: pointer;
  font-family: inherit;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: transform 0.2s cubic-bezier(0.16, 1, 0.3, 1), box-shadow 0.2s, opacity 0.2s;
}

.send-btn {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: var(--color-primary-gradient);
  color: #ffffff;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.4);
}

.send-btn:hover:not(:disabled) {
  transform: translateY(-1px) scale(1.04);
  box-shadow: 0 6px 16px rgba(37, 99, 235, 0.5);
}

.send-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
  box-shadow: none;
}

.stop-btn {
  gap: 7px;
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-full);
  font-size: 0.84rem;
  font-weight: 600;
  color: #fde68a;
  background: rgba(245, 158, 11, 0.15);
  border: 1px solid rgba(245, 158, 11, 0.4);
}

.stop-btn:hover {
  background: rgba(245, 158, 11, 0.25);
}

@media (max-width: 900px) {
  .suggestion-grid {
    grid-template-columns: 1fr;
  }
}
</style>
