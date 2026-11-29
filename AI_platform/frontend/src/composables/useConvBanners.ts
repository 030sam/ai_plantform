import { ref, computed, type Ref } from 'vue';

/**
 * 每個對話各自的錯誤／警告橫幅（P-12 第 1 次，自 ChatView.vue 抽出；行為不變）。
 * convId 為 null 時錯誤寫到全域橫幅（例如尚未建立對話時就失敗）。
 */
export function useConvBanners(activeConvId: Ref<number | null>) {
  const convErrorBanners = ref<Record<number, string>>({});
  const convWarningBanners = ref<Record<number, string>>({});
  const globalErrorBanner = ref('');

  const errorBanner = computed(() =>
    activeConvId.value !== null
      ? (convErrorBanners.value[activeConvId.value] || globalErrorBanner.value)
      : globalErrorBanner.value
  );
  const warningBanner = computed(() =>
    activeConvId.value !== null ? (convWarningBanners.value[activeConvId.value] || '') : ''
  );

  function setConvError(convId: number | null, msg: string) {
    if (convId === null) {
      globalErrorBanner.value = msg;
      return;
    }
    if (!msg) {
      const { [convId]: _, ...rest } = convErrorBanners.value;
      convErrorBanners.value = rest;
    } else {
      convErrorBanners.value = { ...convErrorBanners.value, [convId]: msg };
    }
  }

  function setConvWarning(convId: number | null, msg: string) {
    if (convId === null) return;
    if (!msg) {
      const { [convId]: _, ...rest } = convWarningBanners.value;
      convWarningBanners.value = rest;
    } else {
      convWarningBanners.value = { ...convWarningBanners.value, [convId]: msg };
    }
  }

  function clearActiveError() {
    globalErrorBanner.value = '';
    if (activeConvId.value !== null) {
      setConvError(activeConvId.value, '');
    }
  }

  function clearActiveWarning() {
    if (activeConvId.value !== null) {
      setConvWarning(activeConvId.value, '');
    }
  }

  return {
    globalErrorBanner,
    errorBanner,
    warningBanner,
    setConvError,
    setConvWarning,
    clearActiveError,
    clearActiveWarning,
  };
}
