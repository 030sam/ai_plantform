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
  Sun,
  Moon,
} from 'lucide-vue-next';
import MessageHistory, { ChatMessage } from '../components/MessageHistory.vue';
import StreamingMessage from '../components/StreamingMessage.vue';
import ModelSelectorWidget from '../components/ModelSelectorWidget.vue';
import ConversationSidebar, { SidebarConversationItem } from '../components/ConversationSidebar.vue';
import { useThrottledStream } from '../composables/useThrottledStream';
import { fetchSSE } from '../api/sse';
import { useTheme } from '../composables/useTheme';

type ConversationItem = SidebarConversationItem;

interface APIKeyItem {
  id: number;
  alias: string;
  provider: string;
  billing_mode: string;
  base_url?: string | null;
}

const conversations = ref<ConversationItem[]>([]);
const activeConvId = ref<number | null>(null);
const activeConvTitle = ref('新對話');
const messages = ref<ChatMessage[]>([]);

const keys = ref<APIKeyItem[]>([]);
const selectedKeyId = ref<number | null>(null);
const selectedModel = ref('gemini-2.5-flash');
const customBaseUrl = ref('');

watch(selectedKeyId, (newVal) => {
  try {
    if (newVal !== null) {
      localStorage.setItem('ai_platform_selected_key_id', String(newVal));
    }
  } catch (e) {
    // ignore
  }
});

watch(customBaseUrl, (newUrl) => {
  try {
    if (newUrl) {
      localStorage.setItem('ai_platform_custom_base_url', newUrl);
    } else {
      localStorage.removeItem('ai_platform_custom_base_url');
    }
  } catch (e) {
    // ignore
  }
});

// ---- 介面狀態 (雙主題 + 新版首頁互動) ----
const { theme, setTheme } = useTheme();
const textareaEl = ref<HTMLTextAreaElement | null>(null);

const suggestions = [
  { icon: Code, hue: 'blue', title: '協助除錯', desc: '貼上錯誤訊息，一起找出原因', prompt: '我遇到一個錯誤，請幫我分析可能的原因與修正方式：\n\n' },
  { icon: Languages, hue: 'violet', title: '翻譯與潤飾', desc: '中英互譯，讓語氣更自然', prompt: '請幫我把下面這段文字翻譯並潤飾成自然流暢的英文：\n\n' },
  { icon: FileText, hue: 'green', title: '整理摘要', desc: '把長文濃縮成重點', prompt: '請幫我把以下內容整理成條列式重點摘要：\n\n' },
  { icon: Lightbulb, hue: 'amber', title: '激發靈感', desc: '腦力激盪與方案比較', prompt: '我想做一個新專案，請給我 5 個不同方向的點子並比較優缺點。' },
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

function onModelQuickSelect(newModelId: string, newBaseUrl?: string) {
  selectedModel.value = newModelId;
  if (newBaseUrl !== undefined) {
    customBaseUrl.value = newBaseUrl.trim();
  }
  try {
    localStorage.setItem('ai_platform_selected_model', newModelId);
  } catch (e) {
    // ignore
  }
  // 若非自架端點，自動適配相符供應商的金鑰
  if (!customBaseUrl.value) {
    const lower = newModelId.toLowerCase();
    const provider =
      lower.includes('gemini') || lower.includes('gemma') || lower === 'antigravity'
        ? 'gemini'
        : 'anthropic';
    const matchingKey = keys.value.find(k => k.provider.toLowerCase() === provider);
    if (matchingKey) {
      selectedKeyId.value = matchingKey.id;
    }
  } else {
    const customKey = keys.value.find(k => ['custom', 'openai'].includes(k.provider.toLowerCase()));
    if (customKey) {
      selectedKeyId.value = customKey.id;
    }
  }
}

const inputText = ref('');
const isStreaming = ref(false);
const errorBanner = ref('');
const warningBanner = ref('');
let abortController: AbortController | null = null;

const { displayedText, appendChunk, flush, reset } = useThrottledStream(50);
const messagesContainer = ref<HTMLElement | null>(null);

const customEndpointKeyId = computed(() => {
  const selectedKeyObj = keys.value.find(k => k.id === selectedKeyId.value);
  if (!selectedKeyObj) return null;
  if (['custom', 'openai'].includes(selectedKeyObj.provider.toLowerCase()) || Boolean(selectedKeyObj.base_url)) {
    return selectedKeyObj.id;
  }
  return null;
});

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
  if (!selectedKeyId.value && !customBaseUrl.value.trim()) {
    errorBanner.value = '請先在上方選擇可用的 API Key，或於右下角「自架 API」設定自架端點位置';
    return;
  }

  errorBanner.value = '';
  warningBanner.value = '';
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
    const trimmedCustomBaseUrl = customBaseUrl.value.trim();
    const selectedKeyObj = keys.value.find(k => k.id === selectedKeyId.value);
    const effectiveApiKeyId = trimmedCustomBaseUrl
      ? (selectedKeyObj && (['custom', 'openai'].includes(selectedKeyObj.provider.toLowerCase()) || Boolean(selectedKeyObj.base_url))
          ? selectedKeyObj.id
          : null)
      : selectedKeyId.value;

    await fetchSSE(
      `/api/conversations/${activeConvId.value}/chat`,
      {
        content_blocks: [{ type: 'text', text }],
        api_key_id: effectiveApiKeyId,
        model: selectedModel.value,
        base_url: trimmedCustomBaseUrl || undefined,
      },
      {
        onDelta: (data) => {
          appendChunk(data.text);
          scrollToBottom();
        },
        onWarning: (warnData) => {
          warningBanner.value = warnData?.message || `[${warnData?.code || 'WARNING'}] 額度警示`;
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
    const savedBaseUrl = localStorage.getItem('ai_platform_custom_base_url');
    if (savedBaseUrl) {
      customBaseUrl.value = savedBaseUrl;
    }
  } catch (e) {
    // ignore
  }
  loadConversations();
  loadKeys();
});
</script>

<template>
  <div class="chat-container" :data-theme="theme">
    <!-- 左側現代化對話清單側邊欄 (含漢堡選單：置頂 / 修改標籤 / 刪除，並支援雙主題) -->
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
      <!-- 頂部標題、模型、Key 與主題切換 -->
      <header class="chat-header">
        <div class="conv-heading">
          <h2>{{ activeConvTitle }}</h2>
          <span class="model-chip" :title="'目前模型：' + selectedModel">
            <span class="model-dot"></span>{{ selectedModel }}
          </span>
          <span v-if="customBaseUrl" class="model-chip custom-url-chip" :title="'自架 API 位置：' + customBaseUrl">
            🖥️ {{ customBaseUrl }}
          </span>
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

          <!-- 淺色 / 深色切換 -->
          <div class="theme-switch" role="group" aria-label="切換淺色或深色模式">
            <button
              type="button"
              :class="['theme-btn', { active: theme === 'light' }]"
              :aria-pressed="theme === 'light'"
              title="淺色模式"
              @click="setTheme('light')"
            >
              <Sun :size="15" />
            </button>
            <button
              type="button"
              :class="['theme-btn', { active: theme === 'dark' }]"
              :aria-pressed="theme === 'dark'"
              title="深色模式"
              @click="setTheme('dark')"
            >
              <Moon :size="15" />
            </button>
          </div>
        </div>
      </header>

      <!-- 錯誤橫幅 (含 HTTP 403 QUOTA_HARD_LIMIT / PRICE_UNKNOWN 提示) -->
      <div v-if="errorBanner" class="error-banner" role="alert">
        <CircleAlert :size="16" />
        <span>{{ errorBanner }}</span>
        <button class="banner-close" type="button" title="關閉" @click="errorBanner = ''">
          <X :size="15" />
        </button>
      </div>

      <!-- 軟上限 / 限流警告橫幅 (SSE warning 事件) -->
      <div v-if="warningBanner" class="warning-banner" role="status">
        <CircleAlert :size="16" />
        <span>{{ warningBanner }}</span>
        <button class="banner-close" type="button" title="關閉" @click="warningBanner = ''">
          <X :size="15" />
        </button>
      </div>

      <!-- 訊息列表滾動區 -->
      <div class="messages-container" ref="messagesContainer">
        <div class="thread">
          <!-- 空狀態：歡迎畫面 + 快速開始 -->
          <div v-if="showEmptyState" class="empty-state">
            <span class="eyebrow"><span class="eyebrow-dot"></span>AI PLATFORM · BYOK</span>

            <div class="hero-orb">
              <Sparkles :size="30" :stroke-width="2" />
            </div>
            <h3>今天想聊些什麼？</h3>
            <p>選擇一個起點，或直接在下方輸入你的問題</p>

            <div class="suggestion-grid">
              <button
                v-for="s in suggestions"
                :key="s.title"
                type="button"
                :class="['suggestion-card', 'hue-' + s.hue]"
                @click="applySuggestion(s.prompt)"
              >
                <span class="s-icon"><component :is="s.icon" :size="19" /></span>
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

    <!-- 右下角現代化 AI 模型快速選擇器 (每 ROW 2 個，上限 6 個，含自架 API 位置設定) -->
    <ModelSelectorWidget
      v-model="selectedModel"
      v-model:base-url="customBaseUrl"
      :api-key-id="customEndpointKeyId"
      @change="onModelQuickSelect"
    />
  </div>
</template>

<style scoped>
.chat-container {
  display: flex;
  height: calc(100vh - 64px);
  background-color: var(--t-bg);
  color: var(--t-text);
  position: relative;
  transition: background-color 0.25s ease;
}

/* ───────── 主對話區 ───────── */
.chat-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  background: var(--t-bg);
  position: relative;
  transition: background-color 0.25s ease;
}

/* 科技感背景：頂部彩色光暈 + 點陣格線，往下淡出 */
.chat-main::before {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background:
    radial-gradient(720px 340px at 18% -90px, var(--t-glow-a), transparent 70%),
    radial-gradient(620px 320px at 88% -70px, var(--t-glow-b), transparent 70%),
    radial-gradient(var(--t-dot) 1px, transparent 1.2px);
  background-size: auto, auto, 24px 24px;
  -webkit-mask-image: linear-gradient(to bottom, #000 0%, #000 30%, transparent 80%);
  mask-image: linear-gradient(to bottom, #000 0%, #000 30%, transparent 80%);
}

.chat-header,
.error-banner,
.messages-container,
.chat-input-area {
  position: relative;
  z-index: 1;
}

.chat-header {
  height: 60px;
  flex-shrink: 0;
  padding: 0 28px;
  background: var(--t-glass);
  backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--t-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  transition: background-color 0.25s ease, border-color 0.25s ease;
}

.conv-heading {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 12px;
}

.conv-heading h2 {
  font-size: 1rem;
  font-weight: 650;
  color: var(--t-text);
  letter-spacing: -0.01em;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.model-chip {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex-shrink: 0;
  padding: 3px 10px;
  border-radius: 9999px;
  border: 1px solid var(--t-border);
  background: var(--t-surface-2);
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: var(--t-text-muted);
}

.model-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--t-ok-dot);
  box-shadow: 0 0 8px var(--t-ok-dot);
}

.controls {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}

.key-select {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 0 6px 0 12px;
  height: 36px;
  border-radius: 9999px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface);
  box-shadow: var(--t-shadow-card);
  font-size: 0.8rem;
  color: var(--t-text-muted);
  transition: border-color 0.2s, box-shadow 0.2s;
}

.key-select:hover {
  border-color: var(--t-border-accent);
}

.key-select:focus-within {
  border-color: var(--t-border-accent);
  box-shadow: 0 0 0 3px var(--t-ring);
}

.key-icon {
  color: var(--t-primary);
}

.key-select select {
  max-width: 220px;
  height: 100%;
  padding: 0 8px 0 2px;
  border: none;
  background: transparent;
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.84rem;
  font-weight: 500;
  cursor: pointer;
  outline: none;
}

.key-select select option {
  background: var(--t-surface);
  color: var(--t-text);
}

.key-select select:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* 淺色 / 深色 切換開關 */
.theme-switch {
  display: flex;
  padding: 3px;
  gap: 2px;
  height: 36px;
  border-radius: 9999px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-seg-bg);
}

.theme-btn {
  width: 30px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: var(--t-text-subtle);
  cursor: pointer;
  transition: all 0.25s cubic-bezier(0.16, 1, 0.3, 1);
}

.theme-btn:hover {
  color: var(--t-text);
}

.theme-btn.active {
  background: var(--t-surface);
  color: var(--t-primary);
  box-shadow: 0 2px 8px -2px rgba(15, 23, 42, 0.3);
}

.error-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 12px 28px 0;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  color: var(--t-err-fg);
  font-size: 0.86rem;
}

.error-banner span,
.warning-banner span {
  flex: 1;
}

.warning-banner {
  margin: 12px 24px 0;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.84rem;
  display: flex;
  align-items: center;
  gap: 10px;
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
  background: var(--t-hover-fill);
}

.messages-container {
  flex: 1;
  overflow-y: auto;
  padding: 20px 28px;
}

.thread {
  width: 100%;
  min-height: 100%;
  display: flex;
  flex-direction: column;
}

/* ───────── 空狀態 ───────── */
.empty-state {
  flex: 1;
  width: 100%;
  max-width: 820px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 20px 0 12px;
  animation: rise 0.5s cubic-bezier(0.16, 1, 0.3, 1);
}

.eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px;
  margin-bottom: 26px;
  border-radius: 9999px;
  border: 1px solid var(--t-border-accent);
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
  font-family: var(--font-mono);
  font-size: 0.68rem;
  font-weight: 600;
  letter-spacing: 0.12em;
}

.eyebrow-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--t-primary);
  box-shadow: 0 0 10px var(--t-primary);
}

.hero-orb {
  position: relative;
  width: 76px;
  height: 76px;
  border-radius: 24px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #ffffff;
  background: var(--t-primary-grad);
  box-shadow: 0 18px 44px -10px var(--t-primary-shadow), inset 0 1px 0 rgba(255, 255, 255, 0.35);
  margin-bottom: 24px;
}

.hero-orb::before,
.hero-orb::after {
  content: '';
  position: absolute;
  border-radius: 30px;
  border: 1px solid var(--t-border-accent);
  pointer-events: none;
}

.hero-orb::before {
  inset: -9px;
  opacity: 0.55;
}

.hero-orb::after {
  inset: -19px;
  border-radius: 36px;
  opacity: 0.25;
}

.empty-state h3 {
  font-size: 1.9rem;
  font-weight: 750;
  letter-spacing: -0.025em;
  line-height: 1.25;
  background: var(--t-title-grad);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}

.empty-state p {
  margin-top: 10px;
  font-size: 0.96rem;
  color: var(--t-text-muted);
}

.suggestion-grid {
  margin-top: 36px;
  width: 100%;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.suggestion-card {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 16px 18px;
  text-align: left;
  font-family: inherit;
  border-radius: 18px;
  border: 1px solid var(--t-border);
  background: var(--t-surface);
  box-shadow: var(--t-shadow-card);
  color: var(--t-text);
  cursor: pointer;
  transition: transform 0.22s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.2s, box-shadow 0.2s;
}

.suggestion-card:hover {
  transform: translateY(-3px);
  border-color: var(--t-border-accent);
  box-shadow: 0 18px 36px -16px var(--t-primary-shadow);
}

.s-icon {
  width: 38px;
  height: 38px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
}

.hue-blue .s-icon { background: var(--t-hue-blue-bg); color: var(--t-hue-blue-fg); }
.hue-violet .s-icon { background: var(--t-hue-violet-bg); color: var(--t-hue-violet-fg); }
.hue-green .s-icon { background: var(--t-hue-green-bg); color: var(--t-hue-green-fg); }
.hue-amber .s-icon { background: var(--t-hue-amber-bg); color: var(--t-hue-amber-fg); }

.s-text {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.s-title {
  font-size: 0.93rem;
  font-weight: 650;
}

.s-desc {
  font-size: 0.8rem;
  color: var(--t-text-muted);
  line-height: 1.45;
}

@keyframes rise {
  from { opacity: 0; transform: translateY(14px); }
  to { opacity: 1; transform: translateY(0); }
}

/* ───────── 輸入區 ───────── */
.chat-input-area {
  flex-shrink: 0;
  padding: 10px 28px 18px;
  background: linear-gradient(to top, var(--t-bg) 75%, transparent);
}

.input-wrapper {
  max-width: 960px;
  margin: 0 auto;
  padding: 12px 12px 10px 18px;
  border-radius: 22px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-input-bg);
  box-shadow: var(--t-shadow-card);
  transition: border-color 0.2s, box-shadow 0.2s, background-color 0.25s;
}

.input-wrapper:focus-within {
  border-color: var(--t-border-accent);
  box-shadow: 0 0 0 4px var(--t-ring), var(--t-shadow-card);
}

.input-wrapper textarea {
  display: block;
  width: 100%;
  min-height: 28px;
  max-height: 200px;
  padding: 4px 0;
  border: none;
  background: transparent;
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.97rem;
  line-height: 1.6;
  resize: none;
  outline: none;
}

.input-wrapper textarea::placeholder {
  color: var(--t-text-subtle);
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
  color: var(--t-text-subtle);
}

.input-hint kbd {
  font-family: var(--font-mono);
  font-size: 0.68rem;
  padding: 1px 6px;
  border-radius: 5px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface-2);
  color: var(--t-text-muted);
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
  width: 38px;
  height: 38px;
  border-radius: 50%;
  background: var(--t-primary-grad);
  color: var(--t-on-primary);
  box-shadow: 0 8px 18px -6px var(--t-primary-shadow), inset 0 1px 0 rgba(255, 255, 255, 0.3);
}

.send-btn:hover:not(:disabled) {
  transform: translateY(-1px) scale(1.05);
}

.send-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
  box-shadow: none;
}

.stop-btn {
  gap: 7px;
  height: 38px;
  padding: 0 16px;
  border-radius: 9999px;
  font-size: 0.84rem;
  font-weight: 600;
  color: var(--t-warn-fg);
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
}

.stop-btn:hover {
  transform: translateY(-1px);
}

@media (max-width: 1700px) {
  .chat-input-area {
    padding-right: 236px;
  }
}

@media (max-width: 900px) {
  .chat-input-area {
    padding: 10px 18px 72px;
  }
  .suggestion-grid {
    grid-template-columns: 1fr;
  }
  .model-chip {
    display: none;
  }
}
</style>
