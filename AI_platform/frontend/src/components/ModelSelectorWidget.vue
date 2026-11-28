<script setup lang="ts">
import { ref, computed, watch } from 'vue';

interface ModelInfo {
  id: string;
  name: string;
  tagline: string;
  context: string;
  badge: string;
  badgeType: 'flagship' | 'recommended' | 'fast' | 'light' | 'stable';
  speed: string;
  isFreeEligible: boolean;
  freeQuota?: string;
  provider: 'gemini' | 'anthropic' | 'custom';
}

interface DiscoveredModel {
  id: string;
  status: 'running' | 'available' | string;
  model_type?: string;
  owned_by?: string | null;
  source?: string;
}

const props = defineProps<{
  modelValue: string;
  baseUrl?: string;
  apiKeyId?: number | null;
}>();

const emit = defineEmits<{
  (e: 'update:modelValue', value: string): void;
  (e: 'update:baseUrl', value: string): void;
  (e: 'change', value: string, baseUrl?: string): void;
}>();

const isOpen = ref(false);
const activeProviderTab = ref<'gemini' | 'anthropic' | 'custom'>(
  props.baseUrl ? 'custom' : 'gemini'
);
const searchQuery = ref('');
const onlyFreeFilter = ref(false);
const customModelInput = ref(props.baseUrl ? props.modelValue : '');
const customBaseUrlInput = ref(props.baseUrl || '');
const customFormError = ref('');
const discoveredModels = ref<DiscoveredModel[]>([]);
const isDiscovering = ref(false);
const hasDiscovered = ref(false);
const discoverError = ref('');

const isNonLocalCustomUrl = computed(() => {
  const raw = customBaseUrlInput.value.trim();
  if (!raw) return false;
  try {
    const parsed = new URL(raw);
    const host = parsed.hostname.toLowerCase();
    return host !== 'localhost' && host !== '127.0.0.1' && host !== '::1' && host !== '[::1]';
  } catch {
    return false;
  }
});

watch(
  [() => props.baseUrl, () => props.modelValue],
  ([newUrl, newModel]) => {
    if (!isOpen.value) {
      if (newUrl) {
        activeProviderTab.value = 'custom';
        customBaseUrlInput.value = newUrl;
        customModelInput.value = newModel;
      } else {
        customBaseUrlInput.value = '';
        customModelInput.value = '';
      }
    }
  }
);

watch(customBaseUrlInput, (newVal, oldVal) => {
  if (newVal.trim() !== oldVal.trim()) {
    discoveredModels.value = [];
    hasDiscovered.value = false;
    discoverError.value = '';
  }
});

// 供應商模型定義 (依官方發布時間由新到舊排序，依官方 AI Studio 配額表核實是否具備免費額度)
const ALL_MODELS: Record<'gemini' | 'anthropic', ModelInfo[]> = {
  gemini: [
    // === Gemini 4 世代 (最新) ===
    {
      id: 'gemini-4-hydrogen',
      name: 'Gemini 4 Hydrogen',
      tagline: '最新 4 代多模態旗艦 · 免費額度 5 RPM / 20 RPD',
      context: '2,000,000 Tokens (2M)',
      badge: '4代旗艦',
      badgeType: 'flagship',
      speed: '極快',
      isFreeEligible: true,
      freeQuota: '5 RPM / 20 RPD',
      provider: 'gemini',
    },
    {
      id: 'gemini-4-argon',
      name: 'Gemini 4 Argon',
      tagline: '4 代專業架構推理 (無免費配額 0/0/0 · 需付費帳戶)',
      context: '2,000,000 Tokens (2M)',
      badge: '4代推理',
      badgeType: 'flagship',
      speed: '均衡',
      isFreeEligible: false,
      provider: 'gemini',
    },
    {
      id: 'gemini-4-carbon',
      name: 'Gemini 4 Carbon',
      tagline: '4 代資料密集型長文分析 (無免費配額 0/0/0 · 需付費帳戶)',
      context: '2,000,000 Tokens (2M)',
      badge: '4代長文',
      badgeType: 'stable',
      speed: '均衡',
      isFreeEligible: false,
      provider: 'gemini',
    },
    {
      id: 'gemini-4-neon',
      name: 'Gemini 4 Neon',
      tagline: '4 代超低延遲實時串流 (無免費配額 0/0/0 · 需付費帳戶)',
      context: '1,000,000 Tokens (1M)',
      badge: '4代極速',
      badgeType: 'fast',
      speed: '光速',
      isFreeEligible: false,
      provider: 'gemini',
    },
    {
      id: 'gemma-4-31b',
      name: 'Gemma 4 31B',
      tagline: '大參數量開源模型 · 免費額度 30 RPM / 14.4K RPD',
      context: '128,000 Tokens',
      badge: '開源旗艦',
      badgeType: 'recommended',
      speed: '極快',
      isFreeEligible: true,
      freeQuota: '30 RPM / 14.4K RPD',
      provider: 'gemini',
    },
    {
      id: 'gemma-4-26b',
      name: 'Gemma 4 26B',
      tagline: '高頻經濟開源模型 · 免費額度 30 RPM / 14.4K RPD',
      context: '128,000 Tokens',
      badge: '開源高頻',
      badgeType: 'fast',
      speed: '極快',
      isFreeEligible: true,
      freeQuota: '30 RPM / 14.4K RPD',
      provider: 'gemini',
    },

    // === Gemini 3.8 世代 ===
    {
      id: 'gemini-3.8-flash',
      name: 'Gemini 3.8 Flash',
      tagline: '3.8 世代極速主力 · 免費額度 5 RPM / 20 RPD',
      context: '1,000,000 Tokens (1M)',
      badge: '3.8極速',
      badgeType: 'fast',
      speed: '極快',
      isFreeEligible: true,
      freeQuota: '5 RPM / 20 RPD',
      provider: 'gemini',
    },

    // === Gemini 3.6 世代 ===
    {
      id: 'gemini-3.6-flash',
      name: 'Gemini 3.6 Flash',
      tagline: '3.6 世代極速多模態 · 免費額度 5 RPM / 20 RPD',
      context: '1,000,000 Tokens (1M)',
      badge: '3.6推薦',
      badgeType: 'recommended',
      speed: '極快',
      isFreeEligible: true,
      freeQuota: '5 RPM / 20 RPD',
      provider: 'gemini',
    },

    // === Gemini 3.5 世代 ===
    {
      id: 'gemini-3.5-flash-lite',
      name: 'Gemini 3.5 Flash Lite',
      tagline: '超高免費配額主力 · 免費額度 15 RPM / 500 RPD',
      context: '1,000,000 Tokens (1M)',
      badge: '高額度主力',
      badgeType: 'recommended',
      speed: '光速',
      isFreeEligible: true,
      freeQuota: '15 RPM / 500 RPD',
      provider: 'gemini',
    },

    // === Gemini 3.1 世代 ===
    {
      id: 'gemini-3.1-flash-lite',
      name: 'Gemini 3.1 Flash Lite',
      tagline: '3.1 高配額輕量模型 · 免費額度 15 RPM / 500 RPD',
      context: '1,000,000 Tokens (1M)',
      badge: '高額度',
      badgeType: 'light',
      speed: '光速',
      isFreeEligible: true,
      freeQuota: '15 RPM / 500 RPD',
      provider: 'gemini',
    },
    {
      id: 'gemini-3.1-pro',
      name: 'Gemini 3.1 Pro',
      tagline: '3.1 深度專業思維 (無免費配額 0/0/0 · 需付費帳戶)',
      context: '2,000,000 Tokens (2M)',
      badge: '3.1推理',
      badgeType: 'flagship',
      speed: '均衡',
      isFreeEligible: false,
      provider: 'gemini',
    },

    // === Gemini 3 世代 ===
    {
      id: 'gemini-3-flash',
      name: 'Gemini 3 Flash',
      tagline: '3.0 旗艦多模態 · 免費額度 5 RPM / 20 RPD',
      context: '1,000,000 Tokens (1M)',
      badge: '3代經典',
      badgeType: 'fast',
      speed: '極快',
      isFreeEligible: true,
      freeQuota: '5 RPM / 20 RPD',
      provider: 'gemini',
    },

    // === Gemini 2.5 世代 ===
    {
      id: 'gemini-2.5-pro',
      name: 'Gemini 2.5 Pro',
      tagline: '頂級邏輯與深度推理 (無免費配額 0/0/0 · 需付費帳戶)',
      context: '2,000,000 Tokens (2M)',
      badge: '旗艦推理',
      badgeType: 'flagship',
      speed: '均衡',
      isFreeEligible: false,
      provider: 'gemini',
    },
    {
      id: 'gemini-2.5-flash',
      name: 'Gemini 2.5 Flash',
      tagline: '綜合旗艦平衡首選 · 免費額度 5 RPM / 20 RPD',
      context: '1,000,000 Tokens (1M)',
      badge: '熱門旗艦',
      badgeType: 'recommended',
      speed: '極快',
      isFreeEligible: true,
      freeQuota: '5 RPM / 20 RPD',
      provider: 'gemini',
    },
    {
      id: 'gemini-2.5-flash-lite',
      name: 'Gemini 2.5 Flash Lite',
      tagline: '極致低延遲省配額 · 免費額度 10 RPM / 20 RPD',
      context: '1,000,000 Tokens (1M)',
      badge: '超輕量',
      badgeType: 'light',
      speed: '光速',
      isFreeEligible: true,
      freeQuota: '10 RPM / 20 RPD',
      provider: 'gemini',
    },

    // === Gemini 2.0 世代 ===
    {
      id: 'gemini-2.0-flash',
      name: 'Gemini 2.0 Flash',
      tagline: '2.0 多模態極速響應 (無免費配額 0/0/0 · 需付費帳戶)',
      context: '1,000,000 Tokens (1M)',
      badge: '極速穩定',
      badgeType: 'fast',
      speed: '超快',
      isFreeEligible: false,
      provider: 'gemini',
    },
    {
      id: 'gemini-2.0-flash-lite',
      name: 'Gemini 2.0 Flash-Lite',
      tagline: '2.0 極致低延遲模型 (無免費配額 0/0/0 · 需付費帳戶)',
      context: '1,000,000 Tokens (1M)',
      badge: '省配額',
      badgeType: 'light',
      speed: '光速',
      isFreeEligible: false,
      provider: 'gemini',
    },

    // === Gemini 1.5 世代 ===
    {
      id: 'gemini-1.5-pro',
      name: 'Gemini 1.5 Pro',
      tagline: '百萬長上下文穩定模型 (官方已無免費額度 · 需付費帳戶)',
      context: '2,000,000 Tokens (2M)',
      badge: '穩定長文',
      badgeType: 'stable',
      speed: '一般',
      isFreeEligible: false,
      provider: 'gemini',
    },
    {
      id: 'gemini-1.5-flash',
      name: 'Gemini 1.5 Flash',
      tagline: '經典高性價比模型 (官方已無免費額度 · 需付費帳戶)',
      context: '1,000,000 Tokens (1M)',
      badge: '經典高頻',
      badgeType: 'recommended',
      speed: '極快',
      isFreeEligible: false,
      provider: 'gemini',
    },

    // === Agents 與特化模型 ===
    {
      id: 'antigravity',
      name: 'Antigravity',
      tagline: '自主代理調度 · 免費額度 60 RPM / 100 RPD',
      context: '1,000,000 Tokens (1M)',
      badge: '代理模型',
      badgeType: 'recommended',
      speed: '極快',
      isFreeEligible: true,
      freeQuota: '60 RPM / 100 RPD',
      provider: 'gemini',
    },
    {
      id: 'deep-research-pro-preview',
      name: 'Deep Research Pro',
      tagline: '深度研究專用預覽 (無免費配額 0/0/0 · 需付費帳戶)',
      context: '2,000,000 Tokens (2M)',
      badge: '深度研究',
      badgeType: 'flagship',
      speed: '深度思考',
      isFreeEligible: false,
      provider: 'gemini',
    },
    {
      id: 'gemini-decision-1',
      name: 'Gemini Decision 1',
      tagline: '高併發決策特化 · 免費額度 200 RPM / 10K RPD',
      context: '128,000 Tokens',
      badge: '決策特化',
      badgeType: 'fast',
      speed: '光速',
      isFreeEligible: true,
      freeQuota: '200 RPM / 10K RPD',
      provider: 'gemini',
    },
    {
      id: 'gemini-robotics-er-2-preview',
      name: 'Gemini Robotics ER 2',
      tagline: '實體感知專用模型 · 免費額度 5 RPM / 20 RPD',
      context: '250,000 Tokens',
      badge: '機器人感知',
      badgeType: 'stable',
      speed: '均衡',
      isFreeEligible: true,
      freeQuota: '5 RPM / 20 RPD',
      provider: 'gemini',
    },
  ],
  anthropic: [
    {
      id: 'claude-3-7-sonnet',
      name: 'Claude 3.7 Sonnet',
      tagline: '最新混合思考 · 尖端編程 (Anthropic 僅支援付費 Key)',
      context: '200,000 Tokens',
      badge: '旗艦推理',
      badgeType: 'flagship',
      speed: '中等',
      isFreeEligible: false,
      provider: 'anthropic',
    },
    {
      id: 'claude-3-5-sonnet',
      name: 'Claude 3.5 Sonnet',
      tagline: '行業程式碼黃金標準 (Anthropic 僅支援付費 Key)',
      context: '200,000 Tokens',
      badge: '編程推薦',
      badgeType: 'recommended',
      speed: '快',
      isFreeEligible: false,
      provider: 'anthropic',
    },
    {
      id: 'claude-3-5-haiku',
      name: 'Claude 3.5 Haiku',
      tagline: '高性價比輕量模型 (Anthropic 僅支援付費 Key)',
      context: '200,000 Tokens',
      badge: '輕快',
      badgeType: 'fast',
      speed: '極快',
      isFreeEligible: false,
      provider: 'anthropic',
    },
    {
      id: 'claude-3-opus',
      name: 'Claude 3 Opus',
      tagline: '複雜哲理深邃創作 (Anthropic 僅支援付費 Key)',
      context: '200,000 Tokens',
      badge: '深度思考',
      badgeType: 'stable',
      speed: '普通',
      isFreeEligible: false,
      provider: 'anthropic',
    },
    {
      id: 'claude-sonnet-5-5',
      name: 'Claude Sonnet 5.5',
      tagline: '規範測試相容標準 (Anthropic 僅支援付費 Key)',
      context: '200,000 Tokens',
      badge: '相容標準',
      badgeType: 'recommended',
      speed: '快',
      isFreeEligible: false,
      provider: 'anthropic',
    },
  ],
};

const freeModelsCount = computed(() => {
  if (activeProviderTab.value === 'custom') return 0;
  return ALL_MODELS[activeProviderTab.value].filter(m => m.isFreeEligible).length;
});

const currentModelList = computed(() => {
  if (activeProviderTab.value === 'custom') return [];
  let list = ALL_MODELS[activeProviderTab.value];
  if (onlyFreeFilter.value) {
    list = list.filter(m => m.isFreeEligible);
  }
  if (!searchQuery.value.trim()) {
    return list;
  }
  const q = searchQuery.value.toLowerCase().trim();
  return list.filter(m =>
    m.name.toLowerCase().includes(q) ||
    m.id.toLowerCase().includes(q) ||
    m.tagline.toLowerCase().includes(q) ||
    m.badge.toLowerCase().includes(q)
  );
});

const currentModelObj = computed(() => {
  if (props.baseUrl) {
    return {
      id: props.modelValue,
      name: props.modelValue,
      tagline: `自架 API：${props.baseUrl}`,
      context: '自訂端點',
      badge: '自架',
      badgeType: 'recommended' as const,
      speed: '本機/自架',
      isFreeEligible: true,
      provider: 'custom' as const,
    };
  }
  for (const prov of ['gemini', 'anthropic'] as const) {
    const found = ALL_MODELS[prov].find(m => m.id === props.modelValue);
    if (found) return found;
  }
  // 歷史相容退回
  return {
    id: props.modelValue,
    name: props.modelValue,
    tagline: '自訂配置模型',
    context: '自訂',
    badge: '使用中',
    badgeType: 'recommended' as const,
    speed: '未知',
    isFreeEligible: false,
    provider: 'gemini' as const,
  };
});

function selectModel(model: ModelInfo) {
  customFormError.value = '';
  emit('update:baseUrl', '');
  emit('update:modelValue', model.id);
  emit('change', model.id, '');
  // 短暫延遲後關閉或保留由使用者決定
  setTimeout(() => {
    isOpen.value = false;
  }, 220);
}

function applyCustomPreset(presetUrl: string, sampleModel: string) {
  customBaseUrlInput.value = presetUrl;
  if (!customModelInput.value.trim()) {
    customModelInput.value = sampleModel;
  }
  customFormError.value = '';
}

async function discoverCustomModels() {
  const url = customBaseUrlInput.value.trim();
  if (!url) {
    discoverError.value = '請先輸入或從上方選擇自架 API 位置';
    hasDiscovered.value = false;
    discoveredModels.value = [];
    return;
  }

  isDiscovering.value = true;
  discoverError.value = '';
  hasDiscovered.value = false;

  try {
    const res = await fetch('/api/models/discover', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        base_url: url,
        api_key_id: props.apiKeyId ?? null,
      }),
    });

    if (!res.ok) {
      let errMsg = `搜尋失敗（HTTP ${res.status}）`;
      try {
        const errData = await res.json();
        if (errData?.detail) errMsg = String(errData.detail);
      } catch {
        // ignore JSON parse failure
      }
      discoverError.value = errMsg;
      discoveredModels.value = [];
      return;
    }

    const data = await res.json();
    const list: DiscoveredModel[] = Array.isArray(data?.models) ? data.models : [];
    discoveredModels.value = list;
    hasDiscovered.value = true;

    if (list.length > 0) {
      const currentInput = customModelInput.value.trim();
      if (!currentInput || !list.some(m => m.id === currentInput)) {
        const preferred =
          list.find(m => m.status === 'running' && m.model_type !== 'embeddings') ||
          list.find(m => m.model_type !== 'embeddings') ||
          list[0];
        if (preferred) {
          customModelInput.value = preferred.id;
        }
      }
    }
  } catch (err: any) {
    discoverError.value = err?.message || '搜尋模型時發生連線錯誤';
    discoveredModels.value = [];
  } finally {
    isDiscovering.value = false;
  }
}

function selectDiscoveredModel(modelId: string) {
  customModelInput.value = modelId;
  customFormError.value = '';
}

function applyCustomModel() {
  const url = customBaseUrlInput.value.trim();
  const model = customModelInput.value.trim();
  if (!url) {
    customFormError.value = '請輸入自架 API 位置（例如 http://127.0.0.1:11434/v1）';
    return;
  }
  if (!model) {
    customFormError.value = '請輸入模型名稱（例如 qwen2.5:14b 或 llama3.3）';
    return;
  }
  customFormError.value = '';
  emit('update:baseUrl', url);
  emit('update:modelValue', model);
  emit('change', model, url);
  setTimeout(() => {
    isOpen.value = false;
  }, 180);
}

function clearCustomEndpoint() {
  customBaseUrlInput.value = '';
  customFormError.value = '';
  emit('update:baseUrl', '');
  const fallback = ALL_MODELS.gemini[0].id;
  emit('update:modelValue', fallback);
  emit('change', fallback, '');
  activeProviderTab.value = 'gemini';
}

function toggleWidget() {
  if (!isOpen.value && props.baseUrl) {
    activeProviderTab.value = 'custom';
    customBaseUrlInput.value = props.baseUrl;
    customModelInput.value = props.modelValue;
  }
  isOpen.value = !isOpen.value;
}
</script>

<template>
  <!-- 右下角現代化浮動切換器 -->
  <div class="model-widget-container">
    <!-- 展開時之面板 (右下角懸浮卡片) -->
    <transition name="widget-pop">
      <div v-if="isOpen" class="model-picker-panel">
        <!-- 頂部 Header 與 供應商分頁 -->
        <div class="panel-header">
          <div class="header-left">
            <span class="icon-sparkles">✨</span>
            <div class="header-titles">
              <span class="panel-title">快速選擇 AI 模型</span>
              <span class="panel-sub">支援即時熱切換 · 點選立即生效</span>
            </div>
          </div>
          <button class="close-btn" title="關閉" @click="isOpen = false">✕</button>
        </div>

        <!-- 供應商切換 Tab -->
        <div class="provider-tabs">
          <button
            type="button"
            :class="['tab-btn', { active: activeProviderTab === 'gemini' }]"
            @click="activeProviderTab = 'gemini'; searchQuery = ''"
          >
            <span class="tab-icon">🌐</span>
            Google Gemini
            <span class="count-pill">{{ ALL_MODELS.gemini.length }}</span>
          </button>
          <button
            type="button"
            :class="['tab-btn', { active: activeProviderTab === 'anthropic' }]"
            @click="activeProviderTab = 'anthropic'; searchQuery = ''"
          >
            <span class="tab-icon">🧠</span>
            Anthropic Claude
            <span class="count-pill">{{ ALL_MODELS.anthropic.length }}</span>
          </button>
          <button
            type="button"
            :class="['tab-btn', { active: activeProviderTab === 'custom' }]"
            data-tab="custom"
            @click="activeProviderTab = 'custom'"
          >
            <span class="tab-icon">🖥️</span>
            自架 API
          </button>
        </div>

        <!-- 自架模型與 API 位置設定面板 -->
        <div v-if="activeProviderTab === 'custom'" class="custom-endpoint-panel">
          <div class="custom-presets">
            <span class="preset-label">常用範本：</span>
            <button
              type="button"
              class="preset-chip"
              @click="applyCustomPreset('http://127.0.0.1:11434/v1', 'qwen2.5:14b')"
            >
              Ollama (11434)
            </button>
            <button
              type="button"
              class="preset-chip"
              @click="applyCustomPreset('http://localhost:1235/v1', 'google/gemma-4-e2b')"
            >
              LM Studio (1235)
            </button>
            <button
              type="button"
              class="preset-chip"
              @click="applyCustomPreset('http://127.0.0.1:8000/v1', 'meta-llama/Llama-3.3-70B-Instruct')"
            >
              vLLM / OpenAI相容
            </button>
          </div>

          <div class="custom-field">
            <label for="custom-api-base-url">自架 API 位置 (Base URL)</label>
            <div class="custom-url-row">
              <input
                id="custom-api-base-url"
                v-model="customBaseUrlInput"
                type="url"
                class="model-search-input custom-input"
                placeholder="例如：http://127.0.0.1:11434/v1"
              />
              <button
                type="button"
                class="discover-models-btn"
                data-testid="discover-models-btn"
                :disabled="isDiscovering"
                @click="discoverCustomModels"
              >
                {{ isDiscovering ? '搜尋中...' : '🔍 搜尋模型' }}
              </button>
            </div>
            <div v-if="isNonLocalCustomUrl" class="custom-remote-warning" role="alert">
              ⚠️ 注意：此為非本機外部位址，對話內容與相關憑證將傳送至該遠端伺服器。
            </div>
          </div>

          <!-- 探測到的運作中 / 可用模型選擇區 -->
          <div
            v-if="isDiscovering || discoverError || hasDiscovered"
            class="discovered-models-box"
          >
            <div v-if="isDiscovering" class="discovered-status-msg">
              ⏳ 正在向來源查詢目前運作與可用的模型...
            </div>
            <div v-else-if="discoverError" class="discovered-error-msg">
              {{ discoverError }}
            </div>
            <div v-else-if="discoveredModels.length === 0" class="discovered-status-msg">
              已連線至此來源，但目前未回傳任何運行或可用模型（請確認服務端是否已載入模型）。
            </div>
            <template v-else>
              <div class="discovered-header">
                <span>偵測到 {{ discoveredModels.length }} 個模型（點擊填入下方欄位）</span>
              </div>
              <div class="discovered-models-list">
                <button
                  v-for="item in discoveredModels"
                  :key="item.id"
                  type="button"
                  :class="['discovered-model-option', { selected: customModelInput.trim() === item.id }]"
                  @click="selectDiscoveredModel(item.id)"
                >
                  <span class="discovered-model-id">{{ item.id }}</span>
                  <span class="discovered-model-badges">
                    <span v-if="item.model_type === 'embeddings'" class="discovered-type-pill">
                      Embedding
                    </span>
                    <span
                      :class="[
                        'discovered-state-pill',
                        item.status === 'running' ? 'running' : 'available',
                      ]"
                    >
                      {{ item.status === 'running' ? '運作中' : '可用' }}
                    </span>
                    <span v-if="customModelInput.trim() === item.id" class="discovered-check">✓</span>
                  </span>
                </button>
              </div>
            </template>
          </div>

          <div class="custom-field">
            <label for="custom-model-id">自架模型名稱 (Model ID)</label>
            <input
              id="custom-model-id"
              v-model="customModelInput"
              type="text"
              class="model-search-input custom-input"
              placeholder="例如：google/gemma-4-e2b、qwen2.5:14b 或 ollama/llama3.2"
              @keydown.enter.prevent="applyCustomModel"
            />
            <p class="custom-hint">
              💡 若設定了自架 API 位置，無論無斜線（如 <code>qwen2.5:14b</code>）或含組織名稱的模型 ID（如 LM Studio 的 <code>google/gemma-4-e2b</code>），都會自動以 OpenAI 相容協議呼叫；若要改用其他協定可手動加上 <code>ollama/...</code> 等前綴。
            </p>
          </div>

          <div v-if="customFormError" class="custom-form-error">{{ customFormError }}</div>

          <div class="custom-actions">
            <button
              v-if="baseUrl"
              type="button"
              class="clear-custom-btn"
              @click="clearCustomEndpoint"
            >
              清除自架位置
            </button>
            <button
              type="button"
              class="apply-custom-btn"
              @click="applyCustomModel"
            >
              套用自架模型與 API 位置
            </button>
          </div>
        </div>

        <template v-else>
          <!-- 快速搜尋與免費篩選 -->
          <div class="search-and-filter-row">
            <div class="search-box">
              <input
                v-model="searchQuery"
                type="text"
                class="model-search-input"
                placeholder="🔍 搜尋模型名稱、特色..."
              />
              <button v-if="searchQuery" class="clear-search-btn" title="清除搜尋" @click="searchQuery = ''">✕</button>
            </div>
            <button
              :class="['filter-free-btn', { active: onlyFreeFilter }]"
              :title="onlyFreeFilter ? '顯示全部模型' : '只顯示有免費配額的模型'"
              @click="onlyFreeFilter = !onlyFreeFilter"
            >
              🎁 僅看免費 ({{ freeModelsCount }})
            </button>
          </div>

          <!-- 現代化卡片網格 (依時間由新到舊排序) -->
          <div class="models-grid">
            <div v-if="currentModelList.length === 0" class="empty-models">
              查無符合{{ onlyFreeFilter ? '免費' : '' }}條件的模型
            </div>
            <div
              v-for="model in currentModelList"
              :key="model.id"
              :class="['model-card', { selected: model.id === modelValue && !baseUrl }]"
              @click="selectModel(model)"
            >
              <div class="card-top">
                <div class="model-name-box">
                  <span class="name">{{ model.name }}</span>
                  <span :class="['badge', model.badgeType]">{{ model.badge }}</span>
                </div>
                <div v-if="model.id === modelValue && !baseUrl" class="active-check">✓</div>
              </div>

              <p class="tagline">{{ model.tagline }}</p>

              <div class="card-footer">
                <span class="chip context-chip" title="上下文視窗大小">
                  📏 {{ model.context }}
                </span>
                <span class="chip speed-chip">
                  ⚡ {{ model.speed }}
                </span>
                <span
                  v-if="model.isFreeEligible"
                  class="chip free-chip"
                  :title="model.freeQuota ? '官方免費配額：' + model.freeQuota : 'Google AI Studio 支援免費額度'"
                >
                  🎁 免費 {{ model.freeQuota ? `(${model.freeQuota})` : '' }}
                </span>
                <span
                  v-else
                  class="chip paid-chip"
                  title="官方後台顯示此模型無免費配額 (0/0/0)，需使用付費 Key"
                >
                  💳 付費限定
                </span>
              </div>
            </div>
          </div>
        </template>

        <!-- 底部狀態列 -->
        <div class="panel-footer">
          <span class="current-label">目前使用：</span>
          <span class="current-model-tag">{{ currentModelObj.name }}</span>
          <span class="hint-text">
            {{ baseUrl ? `自架：${baseUrl}` : `共 ${currentModelList.length} 款 (${onlyFreeFilter ? '僅顯示免費可用' : '依發布時間由新到舊'})` }}
          </span>
        </div>
      </div>
    </transition>

    <!-- 右下角觸發按鈕 (Floating Pill Button) -->
    <button
      :class="['floating-trigger-btn', { active: isOpen }]"
      @click="toggleWidget"
    >
      <span class="trigger-icon">⚡</span>
      <div class="trigger-text">
        <span class="trigger-sub">目前模型</span>
        <span class="trigger-main">{{ currentModelObj.name }}</span>
      </div>
      <span class="chevron">{{ isOpen ? '▼' : '▲' }}</span>
    </button>
  </div>
</template>

<style scoped>
.model-widget-container {
  position: fixed;
  bottom: 24px;
  right: 24px;
  z-index: 1000;
  font-family: inherit;
}

/* 浮動主按鈕 (右下角常駐) */
.floating-trigger-btn {
  display: flex;
  align-items: center;
  gap: 12px;
  background: var(--t-pop-bg-alt);
  backdrop-filter: blur(12px);
  color: var(--t-text);
  border: 1px solid var(--t-border-strong);
  border-radius: 9999px;
  padding: 8px 18px 8px 14px;
  box-shadow: var(--t-shadow-pop);
  cursor: pointer;
  font-family: inherit;
  transition: all 0.25s cubic-bezier(0.16, 1, 0.3, 1);
}

.floating-trigger-btn:hover {
  border-color: var(--t-border-accent);
  transform: translateY(-2px);
}

.floating-trigger-btn.active {
  border-color: var(--t-border-accent);
  box-shadow: 0 0 0 4px var(--t-ring), var(--t-shadow-pop);
}

.trigger-icon {
  font-size: 1.25rem;
  background: linear-gradient(135deg, #fbbf24, #f59e0b);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
}

.trigger-text {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  text-align: left;
}

.trigger-sub {
  font-size: 0.65rem;
  color: var(--t-text-subtle);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  line-height: 1;
}

.trigger-main {
  font-size: 0.88rem;
  font-weight: 600;
  color: var(--t-text);
  line-height: 1.3;
}

.chevron {
  font-size: 0.75rem;
  color: var(--t-text-subtle);
  margin-left: 4px;
}

/* 展開懸浮面板 (放置於右下角按鈕正上方) */
.model-picker-panel {
  position: absolute;
  bottom: 60px;
  right: 0;
  width: 540px;
  max-height: calc(100vh - 96px);
  overflow-y: auto;
  background: var(--t-pop-bg);
  border: 1px solid var(--t-border-strong);
  border-radius: 22px;
  box-shadow: var(--t-shadow-pop);
  padding: 20px;
  backdrop-filter: blur(16px);
  color: var(--t-text);
}

/* 頂部標題 */
.panel-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 14px;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.icon-sparkles {
  font-size: 1.3rem;
}

.header-titles {
  display: flex;
  flex-direction: column;
}

.panel-title {
  font-size: 1rem;
  font-weight: 700;
  color: var(--t-text);
}

.panel-sub {
  font-size: 0.75rem;
  color: var(--t-text-muted);
}

.close-btn {
  background: transparent;
  border: none;
  color: var(--t-text-subtle);
  font-size: 1rem;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 8px;
  transition: all 0.15s;
}

.close-btn:hover {
  background: var(--t-hover-fill);
  color: var(--t-text);
}

/* 供應商切換 Tab */
.provider-tabs {
  display: flex;
  gap: 6px;
  margin-bottom: 14px;
  background: var(--t-seg-bg);
  padding: 4px;
  border-radius: 14px;
}

.tab-btn {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  background: transparent;
  border: none;
  color: var(--t-text-muted);
  font-family: inherit;
  font-size: 0.82rem;
  font-weight: 500;
  padding: 8px 12px;
  border-radius: 10px;
  cursor: pointer;
  transition: all 0.2s;
}

.tab-btn:hover {
  color: var(--t-text);
}

.tab-btn.active {
  background: var(--t-primary-grad);
  color: var(--t-on-primary);
  font-weight: 600;
  box-shadow: 0 6px 14px -4px var(--t-primary-shadow);
}

.count-pill {
  background: rgba(255, 255, 255, 0.25);
  padding: 1px 6px;
  border-radius: 9999px;
  font-size: 0.7rem;
}

.tab-btn:not(.active) .count-pill {
  background: var(--t-hover-fill);
}

/* 搜尋與篩選列 */
.search-and-filter-row {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}

.search-box {
  position: relative;
  flex: 1;
  margin-bottom: 0;
}

.model-search-input {
  width: 100%;
  padding: 9px 30px 9px 12px;
  background: var(--t-surface-2);
  border: 1px solid var(--t-border-strong);
  border-radius: 12px;
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.8rem;
  outline: none;
  box-sizing: border-box;
  transition: all 0.2s;
}

.model-search-input:focus {
  border-color: var(--t-border-accent);
  background: var(--t-surface);
  box-shadow: 0 0 0 3px var(--t-ring);
}

.model-search-input::placeholder {
  color: var(--t-text-subtle);
}

.clear-search-btn {
  position: absolute;
  right: 8px;
  top: 50%;
  transform: translateY(-50%);
  background: transparent;
  border: none;
  color: var(--t-text-subtle);
  cursor: pointer;
  font-size: 0.8rem;
  padding: 2px 6px;
  border-radius: 4px;
}

.clear-search-btn:hover {
  color: var(--t-text);
}

.filter-free-btn {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 9px 12px;
  background: var(--t-surface-2);
  border: 1px solid var(--t-border-strong);
  border-radius: 12px;
  color: var(--t-text-muted);
  font-family: inherit;
  font-size: 0.76rem;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.2s;
}

.filter-free-btn:hover {
  color: var(--t-text);
  border-color: var(--t-ok-dot);
}

.filter-free-btn.active {
  background: var(--t-ok-bg);
  color: var(--t-ok-fg);
  border-color: var(--t-ok-dot);
  font-weight: 600;
  box-shadow: 0 0 0 3px var(--t-ok-bg);
}

.empty-models {
  grid-column: span 2;
  text-align: center;
  padding: 32px 16px;
  color: var(--t-text-muted);
  font-size: 0.85rem;
}

/* 自架 API 面板 */
.custom-endpoint-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 6px 2px 4px;
}

.custom-presets {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.preset-label {
  font-size: 0.75rem;
  color: var(--t-text-muted);
}

.preset-chip {
  padding: 4px 10px;
  border-radius: 9999px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface-2);
  color: var(--t-text-muted);
  font-size: 0.72rem;
  font-family: inherit;
  cursor: pointer;
  transition: all 0.16s ease;
}

.preset-chip:hover {
  border-color: var(--t-border-accent);
  color: var(--t-primary-text);
  background: var(--t-primary-soft);
}

.custom-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.custom-field label {
  font-size: 0.78rem;
  font-weight: 600;
  color: var(--t-text);
}

.custom-input {
  padding: 9px 12px;
}

.custom-url-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.custom-url-row .custom-input {
  flex: 1;
  min-width: 0;
}

.custom-remote-warning {
  font-size: 0.72rem;
  line-height: 1.4;
  padding: 6px 9px;
  border-radius: 8px;
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
  border: 1px solid var(--t-warn-border);
}

.discover-models-btn {
  padding: 9px 12px;
  border-radius: 10px;
  border: 1px solid var(--t-border-accent);
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
  font-family: inherit;
  font-size: 0.76rem;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition: all 0.16s ease;
}

.discover-models-btn:hover:not(:disabled) {
  background: var(--t-primary-grad);
  color: var(--t-on-primary);
  border-color: transparent;
}

.discover-models-btn:disabled {
  opacity: 0.6;
  cursor: wait;
}

.discovered-models-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 10px;
  border-radius: 12px;
  background: var(--t-surface-2);
  border: 1px solid var(--t-border-strong);
}

.discovered-header {
  font-size: 0.72rem;
  font-weight: 600;
  color: var(--t-text-muted);
}

.discovered-status-msg {
  font-size: 0.74rem;
  color: var(--t-text-muted);
  line-height: 1.4;
}

.discovered-error-msg {
  font-size: 0.74rem;
  color: var(--t-err-fg);
  line-height: 1.4;
}

.discovered-models-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
  max-height: 148px;
  overflow-y: auto;
  padding-right: 2px;
}

.discovered-model-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 7px 10px;
  border-radius: 9px;
  border: 1px solid var(--t-border);
  background: var(--t-card-bg);
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.76rem;
  text-align: left;
  cursor: pointer;
  transition: all 0.15s ease;
}

.discovered-model-option:hover {
  border-color: var(--t-border-accent);
  background: var(--t-card-hover);
}

.discovered-model-option.selected {
  border-color: var(--t-primary);
  background: var(--t-card-selected-bg);
}

.discovered-model-id {
  font-family: var(--font-mono);
  font-size: 0.75rem;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.discovered-model-badges {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
}

.discovered-state-pill {
  font-size: 0.66rem;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 9999px;
}

.discovered-state-pill.running {
  background: var(--t-ok-bg);
  color: var(--t-ok-fg);
  border: 1px solid var(--t-ok-border);
}

.discovered-state-pill.available {
  background: var(--t-chip-bg);
  color: var(--t-chip-fg);
  border: 1px solid var(--t-border);
}

.discovered-type-pill {
  font-size: 0.64rem;
  padding: 1px 5px;
  border-radius: 5px;
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
  border: 1px solid var(--t-warn-border);
}

.discovered-check {
  color: var(--t-primary-text);
  font-weight: 700;
  font-size: 0.76rem;
}

.custom-hint {
  font-size: 0.72rem;
  color: var(--t-text-subtle);
  line-height: 1.45;
  margin-top: 2px;
}

.custom-hint code {
  font-family: var(--font-mono);
  background: var(--t-inline-code-bg);
  color: var(--t-inline-code-fg);
  padding: 1px 5px;
  border-radius: 4px;
}

.custom-form-error {
  font-size: 0.76rem;
  color: var(--t-err-fg);
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  padding: 6px 10px;
  border-radius: 8px;
}

.custom-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 4px;
}

.apply-custom-btn {
  padding: 8px 14px;
  border-radius: 10px;
  border: none;
  background: var(--t-primary-grad);
  color: var(--t-on-primary);
  font-family: inherit;
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
  box-shadow: 0 6px 14px -4px var(--t-primary-shadow);
}

.clear-custom-btn {
  padding: 8px 12px;
  border-radius: 10px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface-2);
  color: var(--t-text-muted);
  font-family: inherit;
  font-size: 0.78rem;
  cursor: pointer;
}

/* 核心卡片網格：每 ROW 最多 2 個 */
.models-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px;
  max-height: 420px;
  overflow-y: auto;
  padding-right: 4px;
}

.models-grid::-webkit-scrollbar {
  width: 5px;
}
.models-grid::-webkit-scrollbar-thumb {
  background: var(--t-scroll);
  border-radius: 4px;
}

/* 個別模型卡片 */
.model-card {
  background: var(--t-card-bg);
  border: 1px solid var(--t-border);
  border-radius: 16px;
  padding: 12px 14px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
  position: relative;
}

.model-card:hover {
  background: var(--t-card-hover);
  border-color: var(--t-border-accent);
  transform: translateY(-2px);
  box-shadow: 0 14px 26px -14px var(--t-primary-shadow);
}

.model-card.selected {
  background: var(--t-card-selected-bg);
  border-color: var(--t-primary);
  box-shadow: 0 0 0 3px var(--t-ring), 0 14px 26px -14px var(--t-primary-shadow);
}

.card-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 6px;
}

.model-name-box {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.name {
  font-size: 0.88rem;
  font-weight: 700;
  color: var(--t-text);
}

.badge {
  font-size: 0.65rem;
  padding: 1px 7px;
  border-radius: 5px;
  font-weight: 600;
}

.badge.flagship {
  background: linear-gradient(135deg, #8b5cf6, #6366f1);
  color: #ffffff;
}

.badge.recommended {
  background: linear-gradient(135deg, #3b82f6, #06b6d4);
  color: #ffffff;
}

.badge.fast {
  background: linear-gradient(135deg, #10b981, #059669);
  color: #ffffff;
}

.badge.light {
  background: var(--t-badge-light-bg);
  color: var(--t-badge-light-fg);
}

.badge.stable {
  background: var(--t-badge-stable-bg);
  color: var(--t-badge-stable-fg);
}

.active-check {
  background: var(--t-primary);
  color: #ffffff;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 0.7rem;
  font-weight: bold;
}

.tagline {
  font-size: 0.74rem;
  color: var(--t-text-muted);
  margin: 0 0 10px 0;
  line-height: 1.4;
}

.card-footer {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.chip {
  font-size: 0.65rem;
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--t-chip-bg);
  color: var(--t-chip-fg);
  border: 1px solid var(--t-border);
}

.context-chip {
  color: var(--t-chip-ctx);
}

.speed-chip {
  color: var(--t-chip-speed);
}

.free-chip {
  background: var(--t-ok-bg);
  color: var(--t-ok-fg);
  border-color: var(--t-ok-border);
  font-weight: 600;
}

.paid-chip {
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
  border-color: var(--t-warn-border);
  font-weight: 500;
}

/* 底部狀態列 */
.panel-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--t-border);
  font-size: 0.75rem;
}

.current-label {
  color: var(--t-text-muted);
}

.current-model-tag {
  font-family: var(--font-mono);
  color: var(--t-primary-text);
  font-weight: 600;
}

.hint-text {
  color: var(--t-text-subtle);
  font-size: 0.7rem;
}

/* 動畫效果 */
.widget-pop-enter-active,
.widget-pop-leave-active {
  transition: all 0.25s cubic-bezier(0.16, 1, 0.3, 1);
}

.widget-pop-enter-from,
.widget-pop-leave-to {
  opacity: 0;
  transform: translateY(16px) scale(0.96);
}

@media (max-width: 640px) {
  .model-picker-panel {
    width: calc(100vw - 32px);
    right: -8px;
  }
  .models-grid {
    grid-template-columns: 1fr;
  }
}
</style>
