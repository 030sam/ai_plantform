<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed } from 'vue';

const STORAGE_KEY = 'ai_platform_onboarding_completed';

const props = defineProps<{
  isOpen: boolean;
}>();

const emit = defineEmits<{
  (e: 'close'): void;
  (e: 'navigateTab', tab: 'chat' | 'dashboard' | 'keys' | 'modes'): void;
}>();

interface Step {
  step: number;
  icon: string;
  badge: string;
  title: string;
  summary: string;
  highlights: string[];
  actionLabel?: string;
  actionTab?: 'chat' | 'dashboard' | 'keys' | 'modes';
}

const steps: Step[] = [
  {
    step: 1,
    icon: '🪐',
    badge: '核心架構',
    title: '歡迎使用 AI Platform (BYOK Console)',
    summary: '專為個人隱私與彈性打造的 Multi-Model 本機 AI 控制台。所有金鑰、歷史對話與用量皆儲存於本機資料庫，零第三方中介洩漏。',
    highlights: [
      '純本機部署：前端 Vite + 後端 FastAPI 於本機 127.0.0.1 安全運行',
      'BYOK 精神：自備 API Key，直接由本機呼叫官方供應商 API',
      '資料安全：對話紀錄與金鑰資料庫全程保留在您的裝置上',
    ],
  },
  {
    step: 2,
    icon: '🔑',
    badge: '第一步設定',
    title: '金鑰管理 (BYOK Setup)',
    summary: '在開始對話前，請先配置您的供應商 API Key。系統採用 Fernet 本機對稱加密，明文永不落地，介面僅顯示末 4 碼遮罩。',
    highlights: [
      '支援 Google Gemini 與 Anthropic Claude 雙供應商',
      '區分 Free 免費層與 Paid 付費層計費方案',
      '支援金鑰軟刪除 (Soft-delete) 機制，保障歷史統計紀錄不遺失',
    ],
    actionLabel: '前往配置金鑰 →',
    actionTab: 'keys',
  },
  {
    step: 3,
    icon: '⚡',
    badge: '核心亮點',
    title: '首頁右下角快速模型選擇器',
    summary: '在對話頁面的右下角，我們為您設計了現代科技風格的浮動切換面板，點擊隨時展開最新模型卡片。',
    highlights: [
      '單供應商最多 6 款模型，雙欄（每行 2 款）清晰網格',
      '精選 Gemini 2.5 Flash / Pro、Claude 3.7 / 3.5 等最新型號',
      '選取模型時自動適配同供應商的可用金鑰，無需手動切換',
    ],
    actionLabel: '返回對話室預覽 →',
    actionTab: 'chat',
  },
  {
    step: 4,
    icon: '📊',
    badge: '額度監控',
    title: '限流與用量儀表板 (Rate Limits)',
    summary: '即時掌握各 API 的消耗狀況，防範 429 配額超額。完整追蹤 RPM（每分鐘請求）、TPM（Token 速率）與 RPD（每日請求）配額。',
    highlights: [
      '太平洋時間 (PT) 午夜重置倒數，自動即時換算為台灣本機時間',
      '進度條於 80% 變更警告色，100% 耗盡警示並記錄錯誤詳情',
      'Google Gemini 免費層專屬資料條款提示，保護隱私無死角',
    ],
    actionLabel: '查看限流儀表板 →',
    actionTab: 'dashboard',
  },
  {
    step: 5,
    icon: '💬',
    badge: '準備就緒',
    title: '開始您的第一次極速對話！',
    summary: '所有配置已經就緒！點擊「新增對話」即可發送訊息，享受 50ms 節流的流暢打字動效與即時 Markdown 渲染。',
    highlights: [
      '支援 SSE (Server-Sent Events) 即時分段串流與打字動態',
      '具備中途停止生成 (Abort) 與 80% 智慧滑動視窗防爆機制',
      '隨時可點擊右上角「💡 新手指引」重新開啟本教學',
    ],
    actionLabel: '進入對話室開始使用 🚀',
    actionTab: 'chat',
  },
];

const currentStepIndex = ref(0);
const currentStep = computed(() => steps[currentStepIndex.value]);
const isFirstStep = computed(() => currentStepIndex.value === 0);
const isLastStep = computed(() => currentStepIndex.value === steps.length - 1);

function nextStep() {
  if (!isLastStep.value) {
    currentStepIndex.value++;
  } else {
    completeOnboarding();
  }
}

function prevStep() {
  if (!isFirstStep.value) {
    currentStepIndex.value--;
  }
}

function goToStep(index: number) {
  if (index >= 0 && index < steps.length) {
    currentStepIndex.value = index;
  }
}

function completeOnboarding() {
  try {
    localStorage.setItem(STORAGE_KEY, 'true');
  } catch (e) {
    console.error('無法寫入 localStorage:', e);
  }
  emit('close');
}

function skipOnboarding() {
  completeOnboarding();
}

function onActionClick() {
  if (currentStep.value.actionTab) {
    emit('navigateTab', currentStep.value.actionTab);
  }
  if (isLastStep.value) {
    completeOnboarding();
  }
}

function handleKeydown(e: KeyboardEvent) {
  if (!props.isOpen) return;
  if (e.key === 'Escape') {
    skipOnboarding();
  } else if (e.key === 'ArrowRight') {
    nextStep();
  } else if (e.key === 'ArrowLeft') {
    prevStep();
  }
}

onMounted(() => {
  window.addEventListener('keydown', handleKeydown);
});

onUnmounted(() => {
  window.removeEventListener('keydown', handleKeydown);
});
</script>

<template>
  <div v-if="isOpen" class="onboarding-overlay" @click.self="skipOnboarding">
    <div class="onboarding-card" role="dialog" aria-modal="true">
      <!-- 頂部標頭與跳過按鈕 -->
      <header class="card-header">
        <div class="step-badge">
          <span class="badge-icon">{{ currentStep.icon }}</span>
          <span class="badge-text">{{ currentStep.badge }} · 步驟 {{ currentStep.step }} / {{ steps.length }}</span>
        </div>
        <button class="skip-btn" @click="skipOnboarding" title="跳過新手指引 (Esc)">
          跳過指引 ✕
        </button>
      </header>

      <!-- 主要內容區 -->
      <div class="card-content">
        <div class="step-icon-large">{{ currentStep.icon }}</div>
        <h2 class="step-title">{{ currentStep.title }}</h2>
        <p class="step-summary">{{ currentStep.summary }}</p>

        <!-- 亮點清單 -->
        <div class="highlights-box">
          <div
            v-for="(item, idx) in currentStep.highlights"
            :key="idx"
            class="highlight-item"
          >
            <span class="check-bullet">✔</span>
            <span class="highlight-text">{{ item }}</span>
          </div>
        </div>

        <!-- 動作跳轉按鈕 (若該步有特定導引) -->
        <div v-if="currentStep.actionLabel" class="action-row">
          <button class="step-action-btn" @click="onActionClick">
            {{ currentStep.actionLabel }}
          </button>
        </div>
      </div>

      <!-- 底部導覽與指示器 -->
      <footer class="card-footer">
        <!-- 步驟圓點指示器 -->
        <div class="dots-stepper">
          <button
            v-for="(s, idx) in steps"
            :key="s.step"
            :class="['dot-btn', { active: idx === currentStepIndex }]"
            @click="goToStep(idx)"
            :title="`前往第 ${s.step} 步: ${s.title}`"
          >
            <span class="dot-inner"></span>
          </button>
        </div>

        <!-- 控制按鈕組 -->
        <div class="footer-buttons">
          <button
            class="nav-btn prev-btn"
            :disabled="isFirstStep"
            @click="prevStep"
          >
            上一步
          </button>

          <button
            v-if="!isLastStep"
            class="nav-btn next-btn"
            @click="nextStep"
          >
            下一步 →
          </button>

          <button
            v-else
            class="nav-btn finish-btn"
            @click="completeOnboarding"
          >
            開始使用 🚀
          </button>
        </div>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.onboarding-overlay {
  position: fixed;
  inset: 0;
  z-index: 2000;
  background-color: rgba(4, 7, 14, 0.78);
  backdrop-filter: blur(14px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  animation: fadeIn 0.25s ease-out;
}

@keyframes fadeIn {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

.onboarding-card {
  width: 100%;
  max-width: 580px;
  background: linear-gradient(145deg, rgba(15, 23, 42, 0.95), rgba(9, 13, 22, 0.98));
  border: 1px solid rgba(59, 130, 246, 0.28);
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.6), 0 0 40px rgba(59, 130, 246, 0.12);
  border-radius: var(--radius-lg, 16px);
  padding: 28px 32px;
  color: var(--color-text-main, #f8fafc);
  display: flex;
  flex-direction: column;
  position: relative;
  overflow: hidden;
  animation: scaleIn 0.28s cubic-bezier(0.16, 1, 0.3, 1);
}

@keyframes scaleIn {
  from {
    transform: scale(0.94) translateY(10px);
    opacity: 0;
  }
  to {
    transform: scale(1) translateY(0);
    opacity: 1;
  }
}

.onboarding-card::before {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 3px;
  background: linear-gradient(90deg, #3b82f6, #60a5fa, #818cf8);
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
}

.step-badge {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 4px 12px;
  background: rgba(59, 130, 246, 0.12);
  border: 1px solid rgba(59, 130, 246, 0.25);
  border-radius: 9999px;
  font-size: 0.78rem;
  font-weight: 600;
  color: #60a5fa;
}

.badge-icon {
  font-size: 0.95rem;
}

.skip-btn {
  background: transparent;
  border: none;
  color: var(--color-text-muted, #94a3b8);
  font-size: 0.82rem;
  cursor: pointer;
  padding: 6px 10px;
  border-radius: var(--radius-sm, 6px);
  transition: all 0.18s ease;
}

.skip-btn:hover {
  background: rgba(255, 255, 255, 0.06);
  color: #f8fafc;
}

.card-content {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  margin-bottom: 28px;
}

.step-icon-large {
  font-size: 2.8rem;
  margin-bottom: 14px;
  filter: drop-shadow(0 4px 12px rgba(59, 130, 246, 0.3));
}

.step-title {
  font-size: 1.35rem;
  font-weight: 700;
  color: #f8fafc;
  margin: 0 0 10px 0;
  letter-spacing: -0.01em;
}

.step-summary {
  font-size: 0.92rem;
  color: #94a3b8;
  line-height: 1.6;
  margin: 0 0 20px 0;
  max-width: 490px;
}

.highlights-box {
  width: 100%;
  background: rgba(15, 23, 42, 0.65);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: var(--radius-md, 10px);
  padding: 16px 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  text-align: left;
  margin-bottom: 16px;
}

.highlight-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  font-size: 0.86rem;
  color: #cbd5e1;
  line-height: 1.45;
}

.check-bullet {
  color: #10b981;
  font-weight: 700;
  font-size: 0.88rem;
  flex-shrink: 0;
  margin-top: 1px;
}

.action-row {
  margin-top: 4px;
}

.step-action-btn {
  background: rgba(59, 130, 246, 0.15);
  border: 1px solid rgba(59, 130, 246, 0.4);
  color: #60a5fa;
  padding: 7px 18px;
  border-radius: 9999px;
  font-size: 0.84rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s ease;
}

.step-action-btn:hover {
  background: rgba(59, 130, 246, 0.3);
  color: #93c5fd;
  transform: translateY(-1px);
}

.card-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  padding-top: 20px;
}

.dots-stepper {
  display: flex;
  align-items: center;
  gap: 8px;
}

.dot-btn {
  background: transparent;
  border: none;
  padding: 4px;
  cursor: pointer;
  outline: none;
}

.dot-inner {
  display: block;
  width: 8px;
  height: 8px;
  border-radius: 9999px;
  background: rgba(255, 255, 255, 0.2);
  transition: all 0.2s ease;
}

.dot-btn.active .dot-inner {
  width: 22px;
  background: #3b82f6;
  box-shadow: 0 0 10px rgba(59, 130, 246, 0.6);
}

.footer-buttons {
  display: flex;
  align-items: center;
  gap: 12px;
}

.nav-btn {
  padding: 8px 18px;
  border-radius: var(--radius-sm, 6px);
  font-size: 0.86rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.18s ease;
  outline: none;
}

.prev-btn {
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.1);
  color: #94a3b8;
}

.prev-btn:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.1);
  color: #f8fafc;
}

.prev-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.next-btn {
  background: var(--gradient-primary, linear-gradient(135deg, #3b82f6, #1d4ed8));
  border: none;
  color: #ffffff;
  box-shadow: 0 4px 14px rgba(37, 99, 235, 0.3);
}

.next-btn:hover {
  box-shadow: 0 6px 18px rgba(37, 99, 235, 0.45);
  transform: translateY(-1px);
}

.finish-btn {
  background: linear-gradient(135deg, #10b981, #059669);
  border: none;
  color: #ffffff;
  box-shadow: 0 4px 14px rgba(16, 185, 129, 0.3);
}

.finish-btn:hover {
  box-shadow: 0 6px 18px rgba(16, 185, 129, 0.45);
  transform: translateY(-1px);
}
</style>
