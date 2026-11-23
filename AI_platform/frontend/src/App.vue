<script setup lang="ts">
import { ref, onMounted } from 'vue';
import ChatView from './views/ChatView.vue';
import DashboardView from './views/DashboardView.vue';
import KeysView from './views/KeysView.vue';
import ModesView from './views/ModesView.vue';

interface HealthData {
  status: string;
  app: string;
  version: string;
  llm_mode: string;
}

const currentTab = ref<'chat' | 'dashboard' | 'keys' | 'modes'>('chat');
const health = ref<HealthData | null>(null);

onMounted(async () => {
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
    <!-- 頂部全域導航列 -->
    <header class="header">
      <div class="header-left">
        <span class="app-icon">✨</span>
        <h1 class="app-title">AI 綜合平台 (BYOK)</h1>
        <span v-if="health" class="mode-badge" :class="health.llm_mode">
          {{ health.llm_mode.toUpperCase() }}
        </span>
      </div>

      <nav class="nav-tabs">
        <button
          :class="['nav-btn', { active: currentTab === 'chat' }]"
          @click="currentTab = 'chat'"
        >
          💬 對話室
        </button>
        <button
          :class="['nav-btn', { active: currentTab === 'dashboard' }]"
          @click="currentTab = 'dashboard'"
        >
          📊 限流儀表板
        </button>
        <button
          :class="['nav-btn', { active: currentTab === 'keys' }]"
          @click="currentTab = 'keys'"
        >
          🔑 金鑰管理
        </button>
        <button
          :class="['nav-btn', { active: currentTab === 'modes' }]"
          @click="currentTab = 'modes'"
        >
          ⚙️ 模式管理
        </button>
      </nav>
    </header>

    <!-- 主頁面視圖 -->
    <main class="main-body">
      <ChatView v-if="currentTab === 'chat'" />
      <DashboardView v-else-if="currentTab === 'dashboard'" />
      <KeysView v-else-if="currentTab === 'keys'" />
      <ModesView v-else-if="currentTab === 'modes'" />
    </main>
  </div>
</template>

<style scoped>
.layout {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}

.header {
  height: 60px;
  background-color: var(--color-bg-surface);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.app-icon {
  font-size: 1.3rem;
}

.app-title {
  font-size: 1.1rem;
  font-weight: 600;
}

.mode-badge {
  font-size: 0.75rem;
  font-family: var(--font-mono);
  padding: 2px 6px;
  border-radius: var(--radius-sm);
  font-weight: 600;
}

.mode-badge.mock {
  background-color: #fef3c7;
  color: #b45309;
}

.mode-badge.live {
  background-color: #dcfce7;
  color: #15803d;
}

.nav-tabs {
  display: flex;
  gap: 8px;
}

.nav-btn {
  padding: 6px 14px;
  border-radius: var(--radius-md);
  border: 1px solid transparent;
  background: transparent;
  color: var(--color-text-muted);
  cursor: pointer;
  font-size: 0.9rem;
  font-weight: 500;
}

.nav-btn:hover {
  background-color: var(--color-bg-base);
  color: var(--color-text-main);
}

.nav-btn.active {
  background-color: var(--color-primary-subtle);
  color: var(--color-primary);
  border-color: var(--color-primary);
}

.main-body {
  flex: 1;
  position: relative;
}

.tab-placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 60px 24px;
}

.placeholder-card {
  max-width: 600px;
  width: 100%;
  background-color: var(--color-bg-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 32px;
  text-align: center;
}

.placeholder-card h2 {
  font-size: 1.3rem;
  margin-bottom: 12px;
}

.placeholder-card p {
  color: var(--color-text-muted);
}
</style>
