<script setup lang="ts">
import { ref, onMounted } from 'vue';
import ChatView from './views/ChatView.vue';
import DashboardView from './views/DashboardView.vue';
import KeysView from './views/KeysView.vue';
import ModesView from './views/ModesView.vue';
import OnboardingModal from './components/OnboardingModal.vue';

interface HealthData {
  status: string;
  app: string;
  version: string;
  llm_mode: string;
}

const currentTab = ref<'chat' | 'dashboard' | 'keys' | 'modes'>('chat');
const health = ref<HealthData | null>(null);
const showOnboarding = ref(false);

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
  <div class="layout">
    <!-- 頂部全域現代化導航列 -->
    <header class="header">
      <div class="header-left">
        <div class="brand-logo">
          <span class="logo-icon">🪐</span>
        </div>
        <div class="brand-info">
          <h1 class="app-title">AI Platform <span class="byok-tag">BYOK</span></h1>
          <span class="app-sub">Multi-Model Local Console</span>
        </div>
        <div v-if="health" :class="['mode-indicator', health.llm_mode]">
          <span class="status-dot"></span>
          <span class="mode-text">{{ health.llm_mode === 'mock' ? 'MOCK 本機模擬' : 'LIVE 正式模式' }}</span>
        </div>
      </div>

      <div class="header-right">
        <nav class="nav-tabs">
          <button
            :class="['nav-btn', { active: currentTab === 'chat' }]"
            @click="currentTab = 'chat'"
          >
            <span class="btn-icon">💬</span> 對話室
          </button>
          <button
            :class="['nav-btn', { active: currentTab === 'dashboard' }]"
            @click="currentTab = 'dashboard'"
          >
            <span class="btn-icon">📊</span> 限流儀表板
          </button>
          <button
            :class="['nav-btn', { active: currentTab === 'keys' }]"
            @click="currentTab = 'keys'"
          >
            <span class="btn-icon">🔑</span> 金鑰管理
          </button>
          <button
            :class="['nav-btn', { active: currentTab === 'modes' }]"
            @click="currentTab = 'modes'"
          >
            <span class="btn-icon">⚙️</span> 模式設定
          </button>
        </nav>

        <button
          class="guide-btn"
          @click="showOnboarding = true"
          title="開啟新手指引教學"
        >
          <span class="guide-icon">💡</span> 新手指引
        </button>
      </div>
    </header>

    <!-- 主頁面視圖 -->
    <main class="main-body">
      <ChatView v-if="currentTab === 'chat'" />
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
  background-color: var(--color-bg-base);
}

.header {
  height: 64px;
  background: rgba(15, 23, 42, 0.85);
  backdrop-filter: blur(16px);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 28px;
  position: sticky;
  top: 0;
  z-index: 50;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 14px;
}

.brand-logo {
  width: 38px;
  height: 38px;
  border-radius: 10px;
  background: linear-gradient(135deg, rgba(59, 130, 246, 0.2), rgba(139, 92, 246, 0.2));
  border: 1px solid rgba(255, 255, 255, 0.12);
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 4px 12px rgba(59, 130, 246, 0.15);
}

.logo-icon {
  font-size: 1.25rem;
}

.brand-info {
  display: flex;
  flex-direction: column;
}

.app-title {
  font-size: 1.05rem;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: #f8fafc;
  display: flex;
  align-items: center;
  gap: 6px;
  line-height: 1.2;
}

.byok-tag {
  font-size: 0.65rem;
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(59, 130, 246, 0.2);
  color: #60a5fa;
  border: 1px solid rgba(59, 130, 246, 0.3);
  font-weight: 700;
}

.app-sub {
  font-size: 0.7rem;
  color: #64748b;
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
  background: rgba(245, 158, 11, 0.12);
  color: #fbbf24;
  border-color: rgba(245, 158, 11, 0.25);
}

.mode-indicator.live {
  background: rgba(16, 185, 129, 0.12);
  color: #34d399;
  border-color: rgba(16, 185, 129, 0.25);
}

.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.mode-indicator.mock .status-dot {
  background: #f59e0b;
  box-shadow: 0 0 8px #f59e0b;
}

.mode-indicator.live .status-dot {
  background: #10b981;
  box-shadow: 0 0 8px #10b981;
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
  padding: 6px 14px;
  background: rgba(59, 130, 246, 0.12);
  border: 1px solid rgba(59, 130, 246, 0.3);
  border-radius: 8px;
  color: #60a5fa;
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

.guide-btn:hover {
  background: rgba(59, 130, 246, 0.22);
  color: #93c5fd;
  border-color: rgba(59, 130, 246, 0.5);
  box-shadow: 0 0 14px rgba(59, 130, 246, 0.25);
  transform: translateY(-1px);
}

.guide-icon {
  font-size: 0.92rem;
}

.nav-tabs {
  display: flex;
  gap: 6px;
  background: rgba(15, 23, 42, 0.6);
  padding: 4px;
  border-radius: 12px;
  border: 1px solid var(--color-border);
}

.nav-btn {
  padding: 7px 16px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: #94a3b8;
  cursor: pointer;
  font-size: 0.86rem;
  font-weight: 500;
  display: flex;
  align-items: center;
  gap: 6px;
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

.nav-btn:hover {
  color: #f8fafc;
  background: rgba(255, 255, 255, 0.05);
}

.nav-btn.active {
  background: #2563eb;
  color: #ffffff;
  font-weight: 600;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.35);
}

.main-body {
  flex: 1;
  position: relative;
}
</style>
