import { ref } from 'vue';
import '../styles/theme.css';

export type ThemeMode = 'light' | 'dark';

const STORAGE_KEY = 'ai_platform_theme';

function readSaved(): ThemeMode {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    if (v === 'light' || v === 'dark') return v;
  } catch (e) {
    // ignore
  }
  return 'light'; // 預設淺色
}

// 模組層級共用狀態：App 與首頁讀到的是同一份
const theme = ref<ThemeMode>(readSaved());

export function useTheme() {
  function setTheme(next: ThemeMode) {
    theme.value = next;
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch (e) {
      // ignore
    }
  }

  function toggleTheme() {
    setTheme(theme.value === 'light' ? 'dark' : 'light');
  }

  return { theme, setTheme, toggleTheme };
}
