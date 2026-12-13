<script setup lang="ts">
import { ref, onMounted, watch } from 'vue';
import { Orbit, MessageSquare, ChartColumn, KeyRound, Settings2, Lightbulb, Images, Sun, Moon } from 'lucide-vue-next';
import ChatView from './views/ChatView.vue';
import DashboardView from './views/DashboardView.vue';
import KeysView from './views/KeysView.vue';
import ModesView from './views/ModesView.vue';
import GalleryView from './views/GalleryView.vue';
import GuidedTour from './components/tour/GuidedTour.vue';
import SystemStatusBanner from './components/SystemStatusBanner.vue';
import { TOUR_STORAGE_KEY, TOUR_VERSION } from './components/tour/tourSteps';
import { useTheme } from './composables/useTheme';
import { RESTORE_TAB_KEY, restoredValue, writeRestoreValue } from './utils/pageRestore';

type AppTab = 'chat' | 'dashboard' | 'keys' | 'modes' | 'gallery';
const APP_TABS: AppTab[] = ['chat', 'dashboard', 'keys', 'modes', 'gallery'];

// 重新整理還原（PO 2026-12-05）：重新整理時回到原本的分頁；重新開啟時從首頁（對話室）開始
function initialTab(): AppTab {
  const saved = restoredValue(RESTORE_TAB_KEY);
  return APP_TABS.includes(saved as AppTab) ? (saved as AppTab) : 'chat';
}

const currentTab = ref<AppTab>(initialTab());
watch(currentTab, (tab) => writeRestoreValue(RESTORE_TAB_KEY, tab), { immediate: true });
const showOnboarding = ref(false);
// D-060：導覽會自動切換分頁；按「跳過」時回到開始導覽前的分頁
const tabBeforeTour = ref<AppTab>('chat');

// D-076：淺色／深色套用到所有分頁（原本只有對話室，其他頁固定深色）。
// 切換鈕從對話室標頭移到最上方導覽列，任何分頁都能切換。
// <html data-theme> 由 useTheme 同步，body 底色與捲軸也會跟著變
const { theme, setTheme } = useTheme();

function handleNavigateTab(tab: AppTab) {
  currentTab.value = tab;
}

function openTour() {
  tabBeforeTour.value = currentTab.value;
  showOnboarding.value = true;
}

function closeTour(reason: 'finish' | 'skip') {
  showOnboarding.value = false;
  if (reason === 'skip') currentTab.value = tabBeforeTour.value;
}

onMounted(() => {
  // 檢查是否初次進入 (若尚未完成則自動展開新手指引)
  try {
    // D-060：存的不是目前導覽版本（沒看過，或只看過舊版新手指引）就自動開一次
    const completed = localStorage.getItem(TOUR_STORAGE_KEY);
    if (completed !== TOUR_VERSION) {
      openTour();
    }
  } catch (err) {
    // 讀不到紀錄（例如瀏覽器封鎖儲存空間）時當作第一次使用，一樣開啟導覽
    console.error('檢查新手指引紀錄失敗:', err);
    openTour();
  }
});
</script>

<template>
  <div class="layout" :data-theme="theme">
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
        <!-- LIVE / 離線模式標示已移到「金鑰管理 > 模型單價管理」標題旁（KeysView.vue） -->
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
            :class="['nav-btn', { active: currentTab === 'gallery' }]"
            data-testid="nav-gallery"
            @click="currentTab = 'gallery'"
          >
            <Images :size="16" class="btn-icon" /> 圖片庫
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

        <!-- D-076：淺色 / 深色切換（所有分頁共用） -->
        <div class="theme-switch" role="group" aria-label="切換淺色或深色模式" data-testid="theme-switch">
          <button
            type="button"
            :class="['theme-btn', { active: theme === 'light' }]"
            :aria-pressed="theme === 'light'"
            title="淺色模式"
            data-testid="theme-light"
            @click="setTheme('light')"
          >
            <Sun :size="15" />
          </button>
          <button
            type="button"
            :class="['theme-btn', { active: theme === 'dark' }]"
            :aria-pressed="theme === 'dark'"
            title="深色模式"
            data-testid="theme-dark"
            @click="setTheme('dark')"
          >
            <Moon :size="15" />
          </button>
        </div>

        <button
          class="guide-btn"
          title="開啟新手導覽：逐一框出畫面上的功能並說明"
          @click="openTour"
        >
          <Lightbulb :size="15" class="guide-icon" /> 新手指引
        </button>
      </div>
    </header>

    <!-- D-073：資料庫連不上或後端沒回應時，在頂端說明原因與修法（沒問題時不顯示） -->
    <SystemStatusBanner />

    <!-- 主頁面視圖 -->
    <main class="main-body">
      <ChatView v-if="currentTab === 'chat'" @navigate-tab="handleNavigateTab" />
      <DashboardView v-else-if="currentTab === 'dashboard'" />
      <KeysView v-else-if="currentTab === 'keys'" />
      <ModesView v-else-if="currentTab === 'modes'" />
      <GalleryView v-else-if="currentTab === 'gallery'" />
    </main>

    <!-- D-060：畫面聚焦式新手導覽 (初次開啟或點擊「新手指引」觸發，可隨時跳過) -->
    <GuidedTour
      :is-open="showOnboarding"
      :current-tab="currentTab"
      @close="closeTour"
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
  color: var(--t-on-primary);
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

/* 淺色 / 深色 切換開關（D-076 從 ChatView.css 移過來） */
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
