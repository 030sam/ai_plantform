import { ref, onUnmounted } from 'vue';

/**
 * 串流節流更新 Composable (約 50ms)
 * 避免長對話高頻率 delta 重繪造成畫面明顯掉幀
 */
export function useThrottledStream(intervalMs: number = 50) {
  const displayedText = ref('');
  let buffer = '';
  let timer: any = null;

  function appendChunk(chunk: string) {
    buffer += chunk;
    if (!timer) {
      timer = setTimeout(() => {
        displayedText.value += buffer;
        buffer = '';
        timer = null;
      }, intervalMs);
    }
  }

  function flush() {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
    if (buffer) {
      displayedText.value += buffer;
      buffer = '';
    }
  }

  function reset() {
    flush();
    displayedText.value = '';
    buffer = '';
  }

  onUnmounted(() => {
    if (timer) clearTimeout(timer);
  });

  return {
    displayedText,
    appendChunk,
    flush,
    reset,
  };
}
