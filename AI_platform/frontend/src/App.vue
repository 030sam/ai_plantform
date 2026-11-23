<script setup lang="ts">
import { ref, onMounted } from 'vue';

interface HealthData {
  status: string;
  app: string;
  version: string;
  llm_mode: string;
  bind_host: string;
}

const health = ref<HealthData | null>(null);
const loading = ref(true);
const errorMsg = ref('');

onMounted(async () => {
  try {
    const res = await fetch('/api/health');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    health.value = await res.json();
  } catch (err: any) {
    errorMsg.value = err.message || '無法連線至後端服務';
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <div class="layout">
    <header class="header">
      <div class="logo">
        <span class="icon">✨</span>
        <h1>AI 綜合平台 (BYOK)</h1>
      </div>
      <div class="badge" v-if="health">
        模式：<span class="mode-tag">{{ health.llm_mode }}</span>
      </div>
    </header>

    <main class="main-content">
      <div class="card">
        <h2>系統初始化就緒</h2>
        <p class="description">
          本平台為純本機（Localhost）運行的多模型 AI 控制台，支援 Gemini 與 Anthropic。
        </p>

        <div class="status-box">
          <div v-if="loading" class="status-item">
            <span class="dot pending"></span> 正在偵測後端服務狀態...
          </div>
          <div v-else-if="health" class="status-item success">
            <span class="dot success"></span> 後端連線正常 ({{ health.app }} v{{ health.version }})
          </div>
          <div v-else class="status-item error">
            <span class="dot error"></span> 後端連線中斷：{{ errorMsg }}
          </div>
        </div>
      </div>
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

.logo {
  display: flex;
  align-items: center;
  gap: 10px;
}

.logo h1 {
  font-size: 1.1rem;
  font-weight: 600;
}

.mode-tag {
  background-color: var(--color-primary-subtle);
  color: var(--color-primary);
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  font-size: 0.85rem;
  font-family: var(--font-mono);
}

.main-content {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}

.card {
  max-width: 520px;
  width: 100%;
  background-color: var(--color-bg-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 32px;
  box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);
}

.card h2 {
  font-size: 1.4rem;
  margin-bottom: 12px;
}

.description {
  color: var(--color-text-muted);
  font-size: 0.95rem;
  margin-bottom: 24px;
}

.status-box {
  background-color: var(--color-bg-base);
  border-radius: var(--radius-md);
  padding: 16px;
  font-size: 0.9rem;
}

.status-item {
  display: flex;
  align-items: center;
  gap: 8px;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}

.dot.success { background-color: var(--color-success); }
.dot.pending { background-color: var(--color-warning); }
.dot.error { background-color: var(--color-error); }
</style>
