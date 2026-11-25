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
}>();

const emit = defineEmits<{
  (e: 'select', id: number): void;
  (e: 'create'): void;
  (e: 'rename', id: number, title: string): void;
  (e: 'toggle-pin', id: number, isPinned: boolean): void;
  (e: 'delete', id: number): void;
}>();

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
  document.addEventListener('click', handleDocumentClick);
  document.addEventListener('keydown', handleDocumentKeydown);
});

onUnmounted(() => {
  document.removeEventListener('click', handleDocumentClick);
  document.removeEventListener('keydown', handleDocumentKeydown);
});
</script>

<template>
  <aside ref="sidebarRef" class="sidebar">
    <!-- 頂部標題與新增對話區 -->
    <div class="sidebar-header">
      <div class="sidebar-title-row">
        <div class="sidebar-heading">
          <span class="heading-dot"></span>
          <span class="heading-text">對話紀錄</span>
        </div>
        <span class="conv-count-pill">{{ conversations.length }}</span>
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
              <span v-if="c.updated_at" class="conv-meta">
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
              <span v-if="c.updated_at" class="conv-meta">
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
  </aside>
</template>

<style scoped>
.sidebar {
  width: 288px;
  background: linear-gradient(180deg, rgba(11, 17, 32, 0.98) 0%, rgba(15, 23, 42, 0.96) 100%);
  border-right: 1px solid var(--color-border);
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  user-select: none;
}

.sidebar-header {
  padding: 16px 14px 12px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.06);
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
  background: #3b82f6;
  box-shadow: 0 0 8px rgba(59, 130, 246, 0.7);
}

.heading-text {
  font-size: 0.82rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: #cbd5e1;
  text-transform: uppercase;
}

.conv-count-pill {
  font-size: 0.72rem;
  font-weight: 600;
  color: #93c5fd;
  background: rgba(59, 130, 246, 0.14);
  border: 1px solid rgba(59, 130, 246, 0.25);
  padding: 1px 8px;
  border-radius: 9999px;
}

.new-chat-btn {
  width: 100%;
  padding: 10px 14px;
  background: var(--color-primary-gradient);
  color: #ffffff;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 10px;
  cursor: pointer;
  font-weight: 600;
  font-size: 0.88rem;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  box-shadow: 0 4px 14px rgba(37, 99, 235, 0.35);
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

.new-chat-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 18px rgba(37, 99, 235, 0.48);
}

.search-box {
  position: relative;
  display: flex;
  align-items: center;
}

.search-icon {
  position: absolute;
  left: 10px;
  color: #64748b;
  pointer-events: none;
}

.search-input {
  width: 100%;
  padding: 7px 28px 7px 30px;
  background: rgba(15, 23, 42, 0.8);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 8px;
  color: var(--color-text-main);
  font-size: 0.8rem;
  font-family: inherit;
  outline: none;
  transition: border-color 0.18s, background-color 0.18s;
}

.search-input::placeholder {
  color: #64748b;
}

.search-input:focus {
  border-color: rgba(59, 130, 246, 0.55);
  background: rgba(19, 28, 46, 0.95);
}

.search-clear-btn {
  position: absolute;
  right: 6px;
  background: transparent;
  border: none;
  color: #64748b;
  cursor: pointer;
  padding: 3px;
  border-radius: 4px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.search-clear-btn:hover {
  color: #e2e8f0;
  background: rgba(255, 255, 255, 0.08);
}

.conv-list {
  flex: 1;
  overflow-y: auto;
  padding: 10px 10px 24px;
}

.section-label {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 0.71rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: #64748b;
  padding: 6px 8px 4px;
  margin-top: 4px;
}

.empty-state {
  text-align: center;
  padding: 32px 16px;
  color: #64748b;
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
  border-radius: 10px;
  border: 1px solid transparent;
  cursor: pointer;
  margin-bottom: 4px;
  color: var(--color-text-muted);
  transition: background-color 0.16s ease, border-color 0.16s ease, color 0.16s ease;
}

.conv-item:hover {
  background: rgba(255, 255, 255, 0.045);
  border-color: rgba(255, 255, 255, 0.06);
  color: var(--color-text-main);
}

.conv-item.is-pinned {
  background: rgba(245, 158, 11, 0.05);
  border-color: rgba(245, 158, 11, 0.14);
}

.conv-item.is-pinned:hover {
  background: rgba(245, 158, 11, 0.09);
  border-color: rgba(245, 158, 11, 0.28);
}

.conv-item.active {
  background: linear-gradient(135deg, rgba(59, 130, 246, 0.18), rgba(37, 99, 235, 0.1));
  border-color: rgba(59, 130, 246, 0.42);
  color: #93c5fd;
  box-shadow: inset 3px 0 0 #3b82f6;
}

.conv-item.menu-open {
  z-index: 40;
  border-color: rgba(96, 165, 250, 0.45);
  background: rgba(30, 41, 59, 0.85);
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
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.04);
  color: #64748b;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  transition: color 0.16s, background-color 0.16s;
}

.conv-item.active .conv-icon-wrap {
  background: rgba(59, 130, 246, 0.22);
  color: #60a5fa;
}

.conv-icon-wrap.pinned {
  background: rgba(245, 158, 11, 0.14);
  color: #fbbf24;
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
  color: #eff6ff;
}

.conv-meta {
  font-size: 0.7rem;
  color: #64748b;
  line-height: 1.25;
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
  border-radius: 6px;
  border: 1px solid #3b82f6;
  background: #0f172a;
  color: #f8fafc;
  font-size: 0.83rem;
  font-family: inherit;
  outline: none;
}

.rename-action-btn {
  width: 22px;
  height: 22px;
  border-radius: 5px;
  border: none;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
}

.rename-action-btn.confirm {
  background: rgba(16, 185, 129, 0.2);
  color: #34d399;
}

.rename-action-btn.confirm:hover {
  background: rgba(16, 185, 129, 0.35);
}

.rename-action-btn.cancel {
  background: rgba(148, 163, 184, 0.16);
  color: #cbd5e1;
}

.rename-action-btn.cancel:hover {
  background: rgba(148, 163, 184, 0.28);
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
  border-radius: 7px;
  border: 1px solid rgba(255, 255, 255, 0.06);
  background: rgba(15, 23, 42, 0.55);
  color: #94a3b8;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all 0.16s ease;
}

.conv-item:hover .conv-menu-btn,
.conv-item.active .conv-menu-btn {
  color: #cbd5e1;
  border-color: rgba(255, 255, 255, 0.12);
}

.conv-menu-btn:hover,
.conv-menu-btn.active {
  background: rgba(59, 130, 246, 0.22);
  border-color: rgba(59, 130, 246, 0.45);
  color: #f8fafc;
}

.conv-action-popover {
  position: absolute;
  right: 0;
  top: calc(100% + 6px);
  width: max-content;
  min-width: 116px;
  padding: 5px;
  border-radius: 12px;
  background: rgba(15, 23, 42, 0.97);
  backdrop-filter: blur(18px);
  border: 1px solid rgba(148, 163, 184, 0.22);
  box-shadow: 0 16px 36px rgba(0, 0, 0, 0.55);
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
  color: #e2e8f0;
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
  background: rgba(59, 130, 246, 0.16);
  color: #ffffff;
}

.popover-item.danger {
  color: #f87171;
}

.popover-item.danger:hover {
  background: rgba(239, 68, 68, 0.18);
  color: #fca5a5;
}

.popover-divider {
  height: 1px;
  margin: 3px 4px;
  background: rgba(255, 255, 255, 0.08);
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
  color: #fca5a5;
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
  background: rgba(255, 255, 255, 0.08);
  color: #cbd5e1;
}

.cancel-delete-btn:hover {
  background: rgba(255, 255, 255, 0.14);
}
</style>
