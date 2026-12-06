<script setup lang="ts">
import { ref, computed, nextTick, onMounted, onUnmounted } from 'vue';
import {
  Menu,
  Pin,
  PinOff,
  Pencil,
  Trash2,
  Plus,
  Search,
  MessageSquare,
  Check,
  X,
  ChevronsLeft,
  ChevronsRight,
} from 'lucide-vue-next';

export interface SidebarConversationItem {
  id: number;
  title: string;
  is_pinned?: boolean;
  created_at?: string;
  updated_at?: string;
}

const props = defineProps<{
  conversations: SidebarConversationItem[];
  activeConvId: number | null;
  streamingConvIds?: number[];
}>();

const streamingSet = computed(() => new Set(props.streamingConvIds ?? []));

const emit = defineEmits<{
  (e: 'select', id: number): void;
  (e: 'create'): void;
  (e: 'rename', id: number, title: string): void;
  (e: 'toggle-pin', id: number, isPinned: boolean): void;
  (e: 'delete', id: number): void;
  (e: 'collapse-change', collapsed: boolean): void;
}>();

// ───────── 側欄收合（記在瀏覽器 localStorage，重新整理後維持） ─────────
const COLLAPSE_STORAGE_KEY = 'ai_platform_sidebar_collapsed';

function readCollapsedPref(): boolean {
  try {
    return localStorage.getItem(COLLAPSE_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

const collapsed = ref(readCollapsedPref());

function setCollapsed(next: boolean) {
  collapsed.value = next;
  try {
    localStorage.setItem(COLLAPSE_STORAGE_KEY, next ? '1' : '0');
  } catch {
    // localStorage 不可用時只影響「記住狀態」，不影響收合本身
  }
  emit('collapse-change', next);
}

function toggleCollapsed() {
  if (!collapsed.value) {
    closeMenu();
    cancelRename();
  }
  setCollapsed(!collapsed.value);
}

/** 收合狀態下點搜尋：展開側欄並把游標放進搜尋框 */
function expandAndFocusSearch() {
  setCollapsed(false);
  nextTick(() => {
    sidebarRef.value?.querySelector<HTMLInputElement>('.search-input')?.focus();
  });
}

/** 收合列上的對話圖示：取標題第一個字 */
function railInitial(title?: string): string {
  const t = (title || '').trim();
  return t ? Array.from(t)[0] : '?';
}

/** 收合列用：置頂在前、其餘在後（不套用搜尋字） */
const railConversations = computed(() => [
  ...props.conversations.filter((c) => Boolean(c.is_pinned)),
  ...props.conversations.filter((c) => !c.is_pinned),
]);

const searchQuery = ref('');
const openMenuId = ref<number | null>(null);
const confirmDeleteId = ref<number | null>(null);
const editingConvId = ref<number | null>(null);
const editingTitle = ref('');
const sidebarRef = ref<HTMLElement | null>(null);

const filteredConversations = computed(() => {
  const q = searchQuery.value.trim().toLowerCase();
  if (!q) return props.conversations;
  return props.conversations.filter((c) =>
    (c.title || '').toLowerCase().includes(q)
  );
});

const pinnedConversations = computed(() =>
  filteredConversations.value.filter((c) => Boolean(c.is_pinned))
);

const regularConversations = computed(() =>
  filteredConversations.value.filter((c) => !c.is_pinned)
);

function formatRelativeTime(isoStr?: string): string {
  if (!isoStr) return '';
  const ts = Date.parse(isoStr);
  if (Number.isNaN(ts)) return '';
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return '剛剛';
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin} 分鐘前`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr} 小時前`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 7) return `${diffDay} 天前`;
  const d = new Date(ts);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

function toggleMenu(id: number) {
  if (openMenuId.value === id) {
    closeMenu();
  } else {
    openMenuId.value = id;
    confirmDeleteId.value = null;
  }
}

function closeMenu() {
  openMenuId.value = null;
  confirmDeleteId.value = null;
}

function handleSelect(id: number) {
  if (editingConvId.value === id) return;
  closeMenu();
  emit('select', id);
}

function startRename(conv: SidebarConversationItem) {
  closeMenu();
  editingConvId.value = conv.id;
  editingTitle.value = conv.title;
  nextTick(() => {
    const inputEl = sidebarRef.value?.querySelector<HTMLInputElement>(
      `[data-rename-input="${conv.id}"]`
    );
    if (inputEl) {
      inputEl.focus();
      inputEl.select();
    }
  });
}

function commitRename(id: number) {
  const trimmed = editingTitle.value.trim();
  if (trimmed) {
    emit('rename', id, trimmed);
  }
  editingConvId.value = null;
  editingTitle.value = '';
}

function cancelRename() {
  editingConvId.value = null;
  editingTitle.value = '';
}

function handleTogglePin(conv: SidebarConversationItem) {
  const nextPinned = !Boolean(conv.is_pinned);
  closeMenu();
  emit('toggle-pin', conv.id, nextPinned);
}

function requestDeleteConfirm(id: number) {
  confirmDeleteId.value = id;
}

function confirmDelete(id: number) {
  closeMenu();
  emit('delete', id);
}

function handleDocumentClick(event: MouseEvent) {
  if (openMenuId.value === null) return;
  const target = event.target as HTMLElement | null;
  if (!target) return;
  if (target.closest('.conv-actions-col')) return;
  closeMenu();
}

function handleDocumentKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    if (openMenuId.value !== null) closeMenu();
    if (editingConvId.value !== null) cancelRename();
  }
}

onMounted(() => {
  // 讓父層（ChatView）在載入時就拿到記住的收合狀態，調整聊天區版面
  emit('collapse-change', collapsed.value);
  document.addEventListener('click', handleDocumentClick);
  document.addEventListener('keydown', handleDocumentKeydown);
});

onUnmounted(() => {
  document.removeEventListener('click', handleDocumentClick);
  document.removeEventListener('keydown', handleDocumentKeydown);
});
</script>

<template>
  <aside
    ref="sidebarRef"
    :class="['sidebar', { collapsed }]"
    :data-collapsed="collapsed ? 'true' : 'false'"
  >
    <!-- 收合狀態：窄條，只留展開、新增、搜尋與對話圖示 -->
    <div v-if="collapsed" class="sidebar-rail" data-testid="sidebar-rail">
      <button
        type="button"
        class="rail-btn rail-toggle"
        data-testid="sidebar-toggle"
        title="展開對話紀錄"
        aria-label="展開對話紀錄"
        aria-expanded="false"
        @click="toggleCollapsed"
      >
        <ChevronsRight :size="17" />
      </button>
      <button
        type="button"
        class="rail-btn rail-new"
        data-testid="rail-new-chat"
        title="新增對話"
        aria-label="新增對話"
        @click="emit('create')"
      >
        <Plus :size="17" :stroke-width="2.4" />
      </button>
      <button
        type="button"
        class="rail-btn"
        data-testid="rail-search"
        title="搜尋對話（會展開側欄）"
        aria-label="搜尋對話"
        @click="expandAndFocusSearch"
      >
        <Search :size="16" />
      </button>

      <div class="rail-divider"></div>

      <div class="rail-list">
        <button
          v-for="c in railConversations"
          :key="c.id"
          type="button"
          :class="['rail-conv', { active: c.id === activeConvId, pinned: c.is_pinned }]"
          :title="c.title"
          :aria-label="c.title"
          data-testid="rail-conv"
          @click="handleSelect(c.id)"
        >
          {{ railInitial(c.title) }}
          <span v-if="streamingSet.has(c.id)" class="rail-streaming-dot" title="正在背景生成回覆"></span>
        </button>
      </div>
    </div>

    <template v-else>
    <!-- 頂部標題與新增對話區 -->
    <div class="sidebar-header">
      <div class="sidebar-title-row">
        <div class="sidebar-heading">
          <span class="heading-dot"></span>
          <span class="heading-text">對話紀錄</span>
        </div>
        <div class="title-row-right">
          <span class="conv-count-pill">{{ conversations.length }}</span>
          <button
            type="button"
            class="collapse-btn"
            data-testid="sidebar-toggle"
            title="收合對話紀錄"
            aria-label="收合對話紀錄"
            aria-expanded="true"
            @click="toggleCollapsed"
          >
            <ChevronsLeft :size="16" />
          </button>
        </div>
      </div>

      <button class="new-chat-btn" type="button" @click="emit('create')">
        <Plus :size="16" :stroke-width="2.4" />
        <span>新增對話</span>
      </button>

      <div class="search-box">
        <Search :size="14" class="search-icon" />
        <input
          v-model="searchQuery"
          type="text"
          class="search-input"
          placeholder="搜尋對話標籤..."
          aria-label="搜尋對話標籤"
        />
        <button
          v-if="searchQuery"
          type="button"
          class="search-clear-btn"
          aria-label="清除搜尋"
          @click="searchQuery = ''"
        >
          <X :size="13" />
        </button>
      </div>
    </div>

    <!-- 對話列表區 -->
    <div class="conv-list">
      <!-- 空狀態 -->
      <div v-if="filteredConversations.length === 0" class="empty-state">
        <MessageSquare :size="24" class="empty-icon" />
        <p v-if="searchQuery">找不到符合「{{ searchQuery }}」的對話</p>
        <p v-else>尚無對話紀錄，點擊上方開始新對話</p>
      </div>

      <!-- 已置頂區段 -->
      <template v-if="pinnedConversations.length > 0">
        <div class="section-label">
          <Pin :size="12" />
          <span>已置頂 ({{ pinnedConversations.length }})</span>
        </div>

        <div
          v-for="(c, idx) in pinnedConversations"
          :key="c.id"
          :class="[
            'conv-item',
            'is-pinned',
            {
              active: c.id === activeConvId,
              'menu-open': openMenuId === c.id,
            },
          ]"
          @click="handleSelect(c.id)"
        >
          <div class="conv-main">
            <span class="conv-icon-wrap pinned">
              <Pin :size="14" />
            </span>

            <div v-if="editingConvId === c.id" class="rename-inline" @click.stop>
              <input
                v-model="editingTitle"
                :data-rename-input="c.id"
                type="text"
                class="conv-rename-input"
                maxlength="128"
                @keydown.enter.prevent="commitRename(c.id)"
                @keydown.escape.prevent="cancelRename"
              />
              <button
                type="button"
                class="rename-action-btn confirm"
                title="儲存標籤"
                aria-label="儲存標籤"
                @click.stop="commitRename(c.id)"
              >
                <Check :size="13" />
              </button>
              <button
                type="button"
                class="rename-action-btn cancel"
                title="取消"
                aria-label="取消修改"
                @click.stop="cancelRename"
              >
                <X :size="13" />
              </button>
            </div>

            <div v-else class="conv-text-wrap">
              <span class="conv-title" :title="c.title">{{ c.title }}</span>
              <span v-if="streamingSet.has(c.id)" class="conv-streaming-pill" title="正在背景生成回覆">
                <span class="streaming-dot"></span>生成中
              </span>
              <span v-else-if="c.updated_at" class="conv-meta">
                {{ formatRelativeTime(c.updated_at) }}
              </span>
            </div>
          </div>

          <!-- 右側漢堡選單欄位 -->
          <div class="conv-actions-col" @click.stop>
            <button
              type="button"
              class="conv-menu-btn"
              :class="{ active: openMenuId === c.id }"
              :aria-expanded="openMenuId === c.id"
              aria-label="對話操作選單"
              title="對話選項（置頂 / 修改標籤 / 刪除）"
              @click="toggleMenu(c.id)"
            >
              <Menu :size="15" />
            </button>

            <div
              v-if="openMenuId === c.id"
              :class="[
                'conv-action-popover',
                {
                  'open-above':
                    regularConversations.length === 0 &&
                    pinnedConversations.length >= 3 &&
                    idx >= pinnedConversations.length - 2,
                },
              ]"
              role="menu"
            >
              <template v-if="confirmDeleteId === c.id">
                <div class="delete-confirm-box">
                  <p class="delete-confirm-text">確定刪除此對話？</p>
                  <div class="delete-confirm-actions">
                    <button
                      type="button"
                      class="confirm-delete-btn"
                      @click="confirmDelete(c.id)"
                    >
                      確認刪除
                    </button>
                    <button
                      type="button"
                      class="cancel-delete-btn"
                      @click="confirmDeleteId = null"
                    >
                      取消
                    </button>
                  </div>
                </div>
              </template>
              <template v-else>
                <button
                  type="button"
                  class="popover-item"
                  data-action="pin"
                  role="menuitem"
                  @click="handleTogglePin(c)"
                >
                  <PinOff :size="14" />
                  <span>取消置頂</span>
                </button>
                <button
                  type="button"
                  class="popover-item"
                  data-action="rename"
                  role="menuitem"
                  @click="startRename(c)"
                >
                  <Pencil :size="14" />
                  <span>修改標籤</span>
                </button>
                <div class="popover-divider"></div>
                <button
                  type="button"
                  class="popover-item danger"
                  data-action="delete"
                  role="menuitem"
                  @click="requestDeleteConfirm(c.id)"
                >
                  <Trash2 :size="14" />
                  <span>刪除</span>
                </button>
              </template>
            </div>
          </div>
        </div>
      </template>

      <!-- 一般對話區段 -->
      <template v-if="regularConversations.length > 0">
        <div v-if="pinnedConversations.length > 0" class="section-label">
          <MessageSquare :size="12" />
          <span>近期對話</span>
        </div>

        <div
          v-for="(c, idx) in regularConversations"
          :key="c.id"
          :class="[
            'conv-item',
            {
              active: c.id === activeConvId,
              'menu-open': openMenuId === c.id,
            },
          ]"
          @click="handleSelect(c.id)"
        >
          <div class="conv-main">
            <span class="conv-icon-wrap">
              <MessageSquare :size="14" />
            </span>

            <div v-if="editingConvId === c.id" class="rename-inline" @click.stop>
              <input
                v-model="editingTitle"
                :data-rename-input="c.id"
                type="text"
                class="conv-rename-input"
                maxlength="128"
                @keydown.enter.prevent="commitRename(c.id)"
                @keydown.escape.prevent="cancelRename"
              />
              <button
                type="button"
                class="rename-action-btn confirm"
                title="儲存標籤"
                aria-label="儲存標籤"
                @click.stop="commitRename(c.id)"
              >
                <Check :size="13" />
              </button>
              <button
                type="button"
                class="rename-action-btn cancel"
                title="取消"
                aria-label="取消修改"
                @click.stop="cancelRename"
              >
                <X :size="13" />
              </button>
            </div>

            <div v-else class="conv-text-wrap">
              <span class="conv-title" :title="c.title">{{ c.title }}</span>
              <span v-if="streamingSet.has(c.id)" class="conv-streaming-pill" title="正在背景生成回覆">
                <span class="streaming-dot"></span>生成中
              </span>
              <span v-else-if="c.updated_at" class="conv-meta">
                {{ formatRelativeTime(c.updated_at) }}
              </span>
            </div>
          </div>

          <!-- 右側漢堡選單欄位 -->
          <div class="conv-actions-col" @click.stop>
            <button
              type="button"
              class="conv-menu-btn"
              :class="{ active: openMenuId === c.id }"
              :aria-expanded="openMenuId === c.id"
              aria-label="對話操作選單"
              title="對話選項（置頂 / 修改標籤 / 刪除）"
              @click="toggleMenu(c.id)"
            >
              <Menu :size="15" />
            </button>

            <div
              v-if="openMenuId === c.id"
              :class="[
                'conv-action-popover',
                {
                  'open-above':
                    regularConversations.length >= 3 &&
                    idx >= regularConversations.length - 2,
                },
              ]"
              role="menu"
            >
              <template v-if="confirmDeleteId === c.id">
                <div class="delete-confirm-box">
                  <p class="delete-confirm-text">確定刪除此對話？</p>
                  <div class="delete-confirm-actions">
                    <button
                      type="button"
                      class="confirm-delete-btn"
                      @click="confirmDelete(c.id)"
                    >
                      確認刪除
                    </button>
                    <button
                      type="button"
                      class="cancel-delete-btn"
                      @click="confirmDeleteId = null"
                    >
                      取消
                    </button>
                  </div>
                </div>
              </template>
              <template v-else>
                <button
                  type="button"
                  class="popover-item"
                  data-action="pin"
                  role="menuitem"
                  @click="handleTogglePin(c)"
                >
                  <Pin :size="14" />
                  <span>置頂</span>
                </button>
                <button
                  type="button"
                  class="popover-item"
                  data-action="rename"
                  role="menuitem"
                  @click="startRename(c)"
                >
                  <Pencil :size="14" />
                  <span>修改標籤</span>
                </button>
                <div class="popover-divider"></div>
                <button
                  type="button"
                  class="popover-item danger"
                  data-action="delete"
                  role="menuitem"
                  @click="requestDeleteConfirm(c.id)"
                >
                  <Trash2 :size="14" />
                  <span>刪除</span>
                </button>
              </template>
            </div>
          </div>
        </div>
      </template>
    </div>
    </template>
  </aside>
</template>

<style scoped>
.sidebar {
  width: 288px;
  background: var(--t-sidebar, #0b1120);
  border-right: 1px solid var(--t-border, rgba(255, 255, 255, 0.08));
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  user-select: none;
  position: relative;
  z-index: 2;
  transition: width 0.22s ease, background-color 0.25s ease, border-color 0.25s ease;
}

/* ───────── 收合狀態（窄條） ───────── */
.sidebar.collapsed {
  width: 60px;
}

.title-row-right {
  display: flex;
  align-items: center;
  gap: 6px;
}

.collapse-btn {
  width: 26px;
  height: 26px;
  border-radius: 8px;
  border: 1px solid var(--t-border, rgba(255, 255, 255, 0.08));
  background: transparent;
  color: var(--t-text-subtle, #64748b);
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: color 0.16s, background-color 0.16s, border-color 0.16s;
}

.collapse-btn:hover {
  color: var(--t-text, #f8fafc);
  background: var(--t-hover-fill, rgba(255, 255, 255, 0.06));
  border-color: var(--t-border-strong, rgba(255, 255, 255, 0.14));
}

.sidebar-rail {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 14px 0 16px;
}

.rail-btn {
  width: 38px;
  height: 38px;
  border-radius: 11px;
  border: 1px solid var(--t-border, rgba(255, 255, 255, 0.08));
  background: var(--t-surface-2, rgba(15, 23, 42, 0.6));
  color: var(--t-text-muted, #94a3b8);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  cursor: pointer;
  transition: color 0.16s, background-color 0.16s, border-color 0.16s;
}

.rail-btn:hover {
  color: var(--t-text, #f8fafc);
  border-color: var(--t-border-accent, rgba(59, 130, 246, 0.45));
  background: var(--t-primary-soft, rgba(59, 130, 246, 0.14));
}

.rail-btn.rail-new {
  background: var(--t-primary-grad, linear-gradient(135deg, #3b82f6, #1d4ed8));
  color: var(--t-on-primary, #ffffff);
  border-color: rgba(255, 255, 255, 0.18);
}

.rail-divider {
  width: 28px;
  height: 1px;
  margin: 2px 0;
  background: var(--t-border, rgba(255, 255, 255, 0.08));
  flex-shrink: 0;
}

.rail-list {
  flex: 1;
  min-height: 0;
  width: 100%;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 2px 0 8px;
}

.rail-conv {
  position: relative;
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  border-radius: 10px;
  border: 1px solid transparent;
  background: var(--t-surface-2, rgba(255, 255, 255, 0.04));
  color: var(--t-text-muted, #94a3b8);
  font-family: inherit;
  font-size: 0.85rem;
  font-weight: 600;
  cursor: pointer;
  transition: color 0.16s, background-color 0.16s, border-color 0.16s;
}

.rail-conv:hover {
  color: var(--t-text, #f8fafc);
  border-color: var(--t-border-strong, rgba(255, 255, 255, 0.12));
}

.rail-conv.pinned {
  background: var(--t-warn-bg, rgba(245, 158, 11, 0.1));
  color: var(--t-warn-fg, #fbbf24);
}

.rail-conv.active {
  background: var(--t-primary-soft, rgba(59, 130, 246, 0.2));
  border-color: var(--t-border-accent, rgba(59, 130, 246, 0.5));
  color: var(--t-primary-text, #93c5fd);
}

.rail-streaming-dot {
  position: absolute;
  top: -2px;
  right: -2px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--t-stream, #38bdf8);
  box-shadow: 0 0 6px var(--t-stream, #38bdf8);
  animation: convPulse 1.1s infinite;
}

.sidebar-header {
  padding: 16px 14px 12px;
  border-bottom: 1px solid var(--t-border, rgba(255, 255, 255, 0.06));
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.sidebar-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 2px;
}

.sidebar-heading {
  display: flex;
  align-items: center;
  gap: 8px;
}

.heading-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--t-primary, #3b82f6);
  box-shadow: 0 0 8px var(--t-primary, rgba(59, 130, 246, 0.7));
}

.heading-text {
  font-size: 0.78rem;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: var(--t-text-muted, #cbd5e1);
  text-transform: uppercase;
}

.conv-count-pill {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 600;
  color: var(--t-primary-text, #93c5fd);
  background: var(--t-primary-soft, rgba(59, 130, 246, 0.14));
  border: 1px solid var(--t-border-accent, rgba(59, 130, 246, 0.25));
  padding: 1px 8px;
  border-radius: 9999px;
}

.new-chat-btn {
  width: 100%;
  padding: 11px 16px;
  background: var(--t-primary-grad, linear-gradient(135deg, #3b82f6, #1d4ed8));
  color: var(--t-on-primary, #ffffff);
  border: 1px solid rgba(255, 255, 255, 0.18);
  border-radius: 12px;
  cursor: pointer;
  font-family: inherit;
  font-weight: 600;
  font-size: 0.9rem;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  box-shadow: 0 8px 20px -6px var(--t-primary-shadow, rgba(37, 99, 235, 0.35)), inset 0 1px 0 rgba(255, 255, 255, 0.25);
  transition: transform 0.2s cubic-bezier(0.16, 1, 0.3, 1), box-shadow 0.2s;
}

.new-chat-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 12px 26px -6px var(--t-primary-shadow, rgba(37, 99, 235, 0.48)), inset 0 1px 0 rgba(255, 255, 255, 0.25);
}

.search-box {
  position: relative;
  display: flex;
  align-items: center;
}

.search-icon {
  position: absolute;
  left: 11px;
  color: var(--t-text-subtle, #64748b);
  pointer-events: none;
}

.search-input {
  width: 100%;
  padding: 8px 30px 8px 33px;
  background: var(--t-surface-2, rgba(15, 23, 42, 0.8));
  border: 1px solid var(--t-border, rgba(255, 255, 255, 0.08));
  border-radius: 12px;
  color: var(--t-text, #f8fafc);
  font-size: 0.83rem;
  font-family: inherit;
  outline: none;
  transition: border-color 0.18s, background-color 0.18s, box-shadow 0.18s;
}

.search-input::placeholder {
  color: var(--t-text-subtle, #64748b);
}

.search-input:focus {
  border-color: var(--t-border-accent, rgba(59, 130, 246, 0.55));
  background: var(--t-surface, rgba(19, 28, 46, 0.95));
  box-shadow: 0 0 0 3px var(--t-ring, rgba(59, 130, 246, 0.2));
}

.search-clear-btn {
  position: absolute;
  right: 6px;
  background: transparent;
  border: none;
  color: var(--t-text-subtle, #64748b);
  cursor: pointer;
  padding: 3px;
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.search-clear-btn:hover {
  color: var(--t-text, #e2e8f0);
  background: var(--t-hover-fill, rgba(255, 255, 255, 0.08));
}

.conv-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px 10px 24px;
}

.section-label {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 0.69rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--t-text-subtle, #64748b);
  padding: 8px 10px 4px;
  margin-top: 4px;
}

.empty-state {
  text-align: center;
  padding: 32px 16px;
  color: var(--t-text-subtle, #64748b);
  font-size: 0.82rem;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.empty-icon {
  opacity: 0.5;
}

.conv-item {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 9px 10px;
  border-radius: 12px;
  border: 1px solid transparent;
  cursor: pointer;
  margin-bottom: 4px;
  color: var(--t-text-muted, #94a3b8);
  transition: background-color 0.16s ease, border-color 0.16s ease, color 0.16s ease;
}

.conv-item:hover {
  background: var(--t-hover-fill, rgba(255, 255, 255, 0.045));
  border-color: var(--t-border, rgba(255, 255, 255, 0.06));
  color: var(--t-text, #f8fafc);
}

.conv-item.is-pinned {
  background: var(--t-warn-bg, rgba(245, 158, 11, 0.06));
  border-color: var(--t-warn-border, rgba(245, 158, 11, 0.16));
}

.conv-item.is-pinned:hover {
  border-color: var(--t-warn-dot, rgba(245, 158, 11, 0.35));
}

.conv-item.active {
  background: var(--t-primary-soft, rgba(59, 130, 246, 0.15));
  border-color: var(--t-border-accent, rgba(59, 130, 246, 0.45));
  color: var(--t-primary-text, #93c5fd);
  box-shadow: inset 3px 0 0 var(--t-primary, #3b82f6);
}

.conv-item.menu-open {
  z-index: 40;
  border-color: var(--t-border-accent, rgba(96, 165, 250, 0.45));
  background: var(--t-surface, rgba(30, 41, 59, 0.85));
}

.conv-main {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 9px;
}

.conv-icon-wrap {
  width: 26px;
  height: 26px;
  border-radius: 8px;
  background: var(--t-surface-2, rgba(255, 255, 255, 0.04));
  color: var(--t-text-subtle, #64748b);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  transition: color 0.16s, background-color 0.16s;
}

.conv-item.active .conv-icon-wrap {
  background: var(--t-primary-soft, rgba(59, 130, 246, 0.22));
  color: var(--t-primary, #60a5fa);
}

.conv-icon-wrap.pinned {
  background: var(--t-warn-bg, rgba(245, 158, 11, 0.14));
  color: var(--t-warn-fg, #fbbf24);
}

.conv-text-wrap {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.conv-title {
  font-size: 0.86rem;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  line-height: 1.3;
}

.conv-item.active .conv-title {
  font-weight: 600;
  color: var(--t-primary-text, #eff6ff);
}

.conv-meta {
  font-size: 0.7rem;
  color: var(--t-text-subtle, #64748b);
  line-height: 1.25;
}

.conv-streaming-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 0.69rem;
  font-weight: 600;
  color: var(--t-stream, #38bdf8);
  line-height: 1.25;
}

.streaming-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--t-stream, #38bdf8);
  box-shadow: 0 0 6px var(--t-stream, #38bdf8);
  animation: convPulse 1.1s infinite;
}

@keyframes convPulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.35; transform: scale(0.8); }
}

.rename-inline {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 4px;
}

.conv-rename-input {
  flex: 1;
  min-width: 0;
  padding: 4px 8px;
  border-radius: 7px;
  border: 1px solid var(--t-primary, #3b82f6);
  background: var(--t-input-bg, #0f172a);
  color: var(--t-text, #f8fafc);
  font-size: 0.83rem;
  font-family: inherit;
  outline: none;
  box-shadow: 0 0 0 2px var(--t-ring, rgba(59, 130, 246, 0.2));
}

.rename-action-btn {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  border: none;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
}

.rename-action-btn.confirm {
  background: var(--t-ok-bg, rgba(16, 185, 129, 0.2));
  color: var(--t-ok-fg, #34d399);
}

.rename-action-btn.confirm:hover {
  opacity: 0.85;
}

.rename-action-btn.cancel {
  background: var(--t-surface-2, rgba(148, 163, 184, 0.16));
  color: var(--t-text-muted, #cbd5e1);
}

.rename-action-btn.cancel:hover {
  background: var(--t-hover-fill, rgba(148, 163, 184, 0.28));
}

.conv-actions-col {
  position: relative;
  flex-shrink: 0;
  display: flex;
  align-items: center;
}

.conv-menu-btn {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  border: 1px solid var(--t-border, rgba(255, 255, 255, 0.06));
  background: var(--t-surface-2, rgba(15, 23, 42, 0.55));
  color: var(--t-text-muted, #94a3b8);
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all 0.16s ease;
}

.conv-item:hover .conv-menu-btn,
.conv-item.active .conv-menu-btn {
  color: var(--t-text, #cbd5e1);
  border-color: var(--t-border-strong, rgba(255, 255, 255, 0.12));
}

.conv-menu-btn:hover,
.conv-menu-btn.active {
  background: var(--t-primary-soft, rgba(59, 130, 246, 0.22));
  border-color: var(--t-border-accent, rgba(59, 130, 246, 0.45));
  color: var(--t-primary-text, #f8fafc);
}

.conv-action-popover {
  position: absolute;
  right: 0;
  top: calc(100% + 6px);
  width: max-content;
  min-width: 116px;
  padding: 5px;
  border-radius: 12px;
  background: var(--t-pop-bg, rgba(15, 23, 42, 0.97));
  backdrop-filter: blur(18px);
  border: 1px solid var(--t-border-strong, rgba(148, 163, 184, 0.22));
  box-shadow: var(--t-shadow-pop, 0 16px 36px rgba(0, 0, 0, 0.55));
  z-index: 60;
  display: flex;
  flex-direction: column;
  gap: 2px;
  animation: popoverFadeIn 0.14s cubic-bezier(0.16, 1, 0.3, 1);
}

.conv-action-popover.open-above {
  top: auto;
  bottom: calc(100% + 6px);
}

@keyframes popoverFadeIn {
  from {
    opacity: 0;
    transform: translateY(-4px) scale(0.97);
  }
  to {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}

.popover-item {
  width: 100%;
  padding: 7px 12px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--t-text, #e2e8f0);
  font-size: 0.82rem;
  font-weight: 500;
  font-family: inherit;
  white-space: nowrap;
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  text-align: left;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.popover-item:hover {
  background: var(--t-primary-soft, rgba(59, 130, 246, 0.16));
  color: var(--t-primary-text, #ffffff);
}

.popover-item.danger {
  color: var(--t-err-fg, #f87171);
}

.popover-item.danger:hover {
  background: var(--t-err-bg, rgba(239, 68, 68, 0.18));
}

.popover-divider {
  height: 1px;
  margin: 3px 4px;
  background: var(--t-border, rgba(255, 255, 255, 0.08));
}

.delete-confirm-box {
  padding: 6px 6px 4px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.delete-confirm-text {
  font-size: 0.78rem;
  color: var(--t-err-fg, #fca5a5);
  font-weight: 600;
  text-align: center;
  white-space: nowrap;
}

.delete-confirm-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
}

.confirm-delete-btn,
.cancel-delete-btn {
  padding: 5px 10px;
  border-radius: 7px;
  font-size: 0.76rem;
  font-weight: 600;
  font-family: inherit;
  white-space: nowrap;
  cursor: pointer;
  border: 1px solid transparent;
}

.confirm-delete-btn {
  background: #dc2626;
  color: #ffffff;
}

.confirm-delete-btn:hover {
  background: #ef4444;
}

.cancel-delete-btn {
  background: var(--t-surface-2, rgba(255, 255, 255, 0.08));
  color: var(--t-text-muted, #cbd5e1);
}

.cancel-delete-btn:hover {
  background: var(--t-hover-fill, rgba(255, 255, 255, 0.14));
}

@media (max-width: 900px) {
  .sidebar {
    width: 230px;
  }
  .sidebar.collapsed {
    width: 56px;
  }
}
</style>
