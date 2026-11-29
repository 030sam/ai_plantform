<script setup lang="ts">
import { ref, computed, onMounted } from 'vue';
import { Orbit, MessageSquare, ChartColumn, KeyRound, Settings2, Lightbulb } from 'lucide-vue-next';
import ChatView from './views/ChatView.vue';
import DashboardView from './views/DashboardView.vue';
import KeysView from './views/KeysView.vue';
import ModesView from './views/ModesView.vue';
import OnboardingModal from './components/OnboardingModal.vue';
import { useTheme } from './composables/useTheme';

interface HealthData {
  status: string;
  app: string;
  version: string;
  llm_mode: string;
  litellm?: {
    offline_mode: boolean;
    local_cost_map: boolean;
    litellm_version?: string | null;
    message: string;
  };
}

const currentTab = ref<'chat' | 'dashboard' | 'keys' | 'modes'>('chat');
const health = ref<HealthData | null>(null);
const showOnboarding = ref(false);

// 目前只有首頁(對話室)支援淺色/深色；其他頁面維持原本的深色
const { theme } = useTheme();
const layoutTheme = computed(() => (currentTab.value === 'chat' ? theme.value : 'dark'));

function handleNavigateTab(tab: 'chat' | 'dashboard' | 'keys' | 'modes') {
  currentTab.value = tab;
}

onMounted(async () => {
  // 檢查是否初次進入 (若尚未完成則自動展開新手指引)
  try {
    const completed = localStorage.getItem('ai_platform_onboarding_completed');
    if (!completed) {
      showOnboarding.value = true;
    }
  } catch (err) {
    console.error('檢查新手指引紀錄失敗:', err);
  }

  try {
    const res = await fetch('/api/health');
    if (res.ok) {
      health.value = await res.json();
    }
  } catch (err) {
    console.error('無法連線後端:', err);
  }
});
</script>

<template>
  <div class="layout" :data-theme="layoutTheme">
    <!-- 頂部全域現代化導航列 -->
    <header class="header">
      <div class="header-left">
        <div class="brand-logo">
          <Orbit :size="20" :stroke-width="2.2" />
        </div>
        <div class="brand-info">
          <h1 class="app-title">AI Platform <span class="byok-tag">BYOK</span></h1>
          <span class="app-sub">Multi-Model Local Console</span>
        </div>
        <div v-if="health" :class="['mode-indicator', health.llm_mode]">
          <span class="status-dot"></span>
          <span class="mode-text">{{ health.llm_mode === 'mock' ? 'MOCK 本機模擬' : 'LIVE 正式模式' }}</span>
        </div>
        <!-- D-034：LiteLLM 離線模式標示 -->
        <div
          v-if="health && health.litellm"
          :class="['offline-indicator', { online: !(health.litellm.offline_mode || health.litellm.local_cost_map) }]"
          data-testid="litellm-offline-indicator"
          :title="`${health.litellm.message}（LiteLLM ${health.litellm.litellm_version || '版本未知'}）。價格與 context 資料只會隨套件升級更新。`"
        >
          {{ (health.litellm.offline_mode || health.litellm.local_cost_map) ? '離線模式：不連外更新價格表' : '注意：價格表可能連外更新' }}
        </div>
      </div>

      <div class="header-right">
        <nav class="nav-tabs">
          <button
            :class="['nav-btn', { active: currentTab === 'chat' }]"
            @click="currentTab = 'chat'"
          >
            <MessageSquare :size="16" class="btn-icon" /> 對話室
          </button>
          <button
            :class="['nav-btn', { active: currentTab === 'dashboard' }]"
            @click="currentTab = 'dashboard'"
          >
            <ChartColumn :size="16" class="btn-icon" /> 限流儀表板
          </button>
          <button
            :class="['nav-btn', { active: currentTab === 'keys' }]"
            @click="currentTab = 'keys'"
          >
            <KeyRound :size="16" class="btn-icon" /> 金鑰管理
          </button>
          <button
            :class="['nav-btn', { active: currentTab === 'modes' }]"
            @click="currentTab = 'modes'"
          >
            <Settings2 :size="16" class="btn-icon" /> 模式設定
          </button>
        </nav>

        <button
          class="guide-btn"
          @click="showOnboarding = true"
          title="開啟新手指引教學"
        >
          <Lightbulb :size="15" class="guide-icon" /> 新手指引
        </button>
      </div>
    </header>

    <!-- 主頁面視圖 -->
    <main class="main-body">
      <ChatView v-if="currentTab === 'chat'" @navigate-tab="handleNavigateTab" />
      <DashboardView v-else-if="currentTab === 'dashboard'" />
      <KeysView v-else-if="currentTab === 'keys'" />
      <ModesView v-else-if="currentTab === 'modes'" />
    </main>

    <!-- 新手引導互動視窗 (初次開啟或點擊指引觸發，可隨時跳過) -->
    <OnboardingModal
      :is-open="showOnboarding"
      @close="showOnboarding = false"
      @navigate-tab="handleNavigateTab"
    />
  </div>
</template>

<style scoped>
.layout {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  background-color: var(--t-bg, var(--color-bg-base));
  transition: background-color 0.25s ease;
}

.header {
  height: 64px;
  background: var(--t-glass);
  backdrop-filter: blur(16px);
  border-bottom: 1px solid var(--t-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 28px;
  position: sticky;
  top: 0;
  z-index: 50;
  transition: background-color 0.25s ease, border-color 0.25s ease;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 14px;
}

.brand-logo {
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: var(--t-primary-grad);
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 6px 16px -4px var(--t-primary-shadow), inset 0 1px 0 rgba(255, 255, 255, 0.3);
}

.brand-info {
  display: flex;
  flex-direction: column;
}

.app-title {
  font-size: 1.05rem;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--t-text);
  display: flex;
  align-items: center;
  gap: 6px;
  line-height: 1.2;
}

.byok-tag {
  font-family: var(--font-mono);
  font-size: 0.62rem;
  padding: 1px 6px;
  border-radius: 5px;
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
  border: 1px solid var(--t-border-accent);
  font-weight: 700;
  letter-spacing: 0.04em;
}

.app-sub {
  font-size: 0.7rem;
  color: var(--t-text-subtle);
  line-height: 1.2;
}

.mode-indicator {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 9999px;
  font-size: 0.72rem;
  font-weight: 600;
  letter-spacing: 0.02em;
  border: 1px solid transparent;
  margin-left: 8px;
}

.mode-indicator.mock {
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
  border-color: var(--t-warn-border);
}

.mode-indicator.live {
  background: var(--t-ok-bg);
  color: var(--t-ok-fg);
  border-color: var(--t-ok-border);
}

.offline-indicator {
  display: flex;
  align-items: center;
  padding: 4px 10px;
  border-radius: 9999px;
  font-size: 0.72rem;
  font-weight: 600;
  margin-left: 6px;
  border: 1px solid var(--t-ok-border);
  background: var(--t-ok-bg);
  color: var(--t-ok-fg);
  cursor: help;
}

.offline-indicator.online {
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
  border-color: var(--t-warn-border);
}

.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.mode-indicator.mock .status-dot {
  background: var(--t-warn-dot);
  box-shadow: 0 0 8px var(--t-warn-dot);
}

.mode-indicator.live .status-dot {
  background: var(--t-ok-dot);
  box-shadow: 0 0 8px var(--t-ok-dot);
}

.header-right {
  display: flex;
  align-items: center;
  gap: 14px;
}

.guide-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  background: var(--t-primary-soft);
  border: 1px solid var(--t-border-accent);
  border-radius: 10px;
  color: var(--t-primary-text);
  font-family: inherit;
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

.guide-btn:hover {
  box-shadow: 0 6px 16px -6px var(--t-primary-shadow);
  transform: translateY(-1px);
}

.nav-tabs {
  display: flex;
  gap: 4px;
  background: var(--t-seg-bg);
  padding: 4px;
  border-radius: 12px;
  border: 1px solid var(--t-border);
}

.nav-btn {
  padding: 7px 16px;
  border-radius: 9px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--t-text-muted);
  cursor: pointer;
  font-family: inherit;
  font-size: 0.86rem;
  font-weight: 500;
  display: flex;
  align-items: center;
  gap: 7px;
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

.nav-btn:hover {
  color: var(--t-text);
  background: var(--t-hover-fill);
}

.nav-btn.active {
  background: var(--t-primary-grad);
  color: var(--t-on-primary);
  font-weight: 600;
  box-shadow: 0 6px 14px -4px var(--t-primary-shadow);
}

.main-body {
  flex: 1;
  position: relative;
}
</style>
