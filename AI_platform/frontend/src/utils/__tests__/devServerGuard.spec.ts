import { describe, expect, it } from 'vitest';
import { isBlockedDevRequest } from '../devServerGuard';

// D-070：Vite 開發伺服器的跨站請求防護
describe('isBlockedDevRequest (D-070)', () => {
  it('擋其他網站觸發的開啟編輯器請求（img、fetch、甚至直接導向）', () => {
    const url = '/__open-in-editor?file=C:/Windows/win.ini';
    expect(isBlockedDevRequest({ 'sec-fetch-site': 'cross-site', 'sec-fetch-mode': 'no-cors', 'sec-fetch-dest': 'image' }, url)).toBe(true);
    expect(isBlockedDevRequest({ 'sec-fetch-site': 'cross-site', 'sec-fetch-mode': 'navigate', 'sec-fetch-dest': 'document' }, url)).toBe(true);
    expect(isBlockedDevRequest({ 'sec-fetch-site': 'same-site', 'sec-fetch-mode': 'cors', 'sec-fetch-dest': 'empty' }, url)).toBe(true);
  });

  it('擋其他網站讀取原始碼與 /@fs/ 檔案、送 /api', () => {
    const cross = { 'sec-fetch-site': 'cross-site', 'sec-fetch-mode': 'cors', 'sec-fetch-dest': 'empty' };
    expect(isBlockedDevRequest(cross, '/src/main.ts')).toBe(true);
    expect(isBlockedDevRequest(cross, '/@fs/D:/agentfolder/AI_AGENT_PlANT/README.md')).toBe(true);
    expect(isBlockedDevRequest(cross, '/api/conversations')).toBe(true);
    expect(isBlockedDevRequest({ 'sec-fetch-site': ['Same-Site'] }, '/api/keys')).toBe(true);
  });

  it('從其他網站點連結打開首頁仍然可以', () => {
    expect(
      isBlockedDevRequest({ 'sec-fetch-site': 'cross-site', 'sec-fetch-mode': 'navigate', 'sec-fetch-dest': 'document' }, '/'),
    ).toBe(false);
  });

  it('本機介面自己的請求、網址列直接開、命令列工具都不擋', () => {
    expect(isBlockedDevRequest({ 'sec-fetch-site': 'same-origin' }, '/__open-in-editor?file=src/App.vue')).toBe(false);
    expect(isBlockedDevRequest({ 'sec-fetch-site': 'same-origin' }, '/api/conversations')).toBe(false);
    expect(isBlockedDevRequest({ 'sec-fetch-site': 'none', 'sec-fetch-mode': 'navigate', 'sec-fetch-dest': 'document' }, '/')).toBe(false);
    expect(isBlockedDevRequest({}, '/@vite/client')).toBe(false);
    expect(isBlockedDevRequest({}, undefined)).toBe(false);
  });
});
