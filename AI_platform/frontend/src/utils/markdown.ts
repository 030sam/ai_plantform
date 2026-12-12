import MarkdownIt from 'markdown-it';
import hljs from 'highlight.js';
import DOMPurify from 'dompurify';

const md: MarkdownIt = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
  highlight: (str: string, lang: string) => {
    if (lang && hljs.getLanguage(lang)) {
      try {
        return `<pre class="hljs"><code>${hljs.highlight(str, { language: lang, ignoreIllegals: true }).value}</code></pre>`;
      } catch (__) {
        // ignore
      }
    }
    return `<pre class="hljs"><code>${md.utils.escapeHtml(str)}</code></pre>`;
  },
});

// D-065：模型回答裡的 Markdown 圖片 ![說明](網址) 不轉成 <img>（改成一般連結，要點了才會開）。
// 原因：瀏覽器一顯示 <img> 就會自動去載入那個網址；網頁搜尋結果或 PDF 內容若夾帶提示注入，
// 模型可能把對話內容寫進圖片網址，畫面一顯示就把資料送到外部網站（#22）。
md.disable('image');

// D-065：回答裡的連結一律開新分頁，且不帶來源資訊（不把本機平台的網址或分頁控制權交給外部網站）
let linkHookInstalled = false;
function installLinkHook() {
  if (linkHookInstalled) return;
  linkHookInstalled = true;
  DOMPurify.addHook('afterSanitizeAttributes', (node) => {
    const el = node as Element;
    if (el.tagName === 'A' && typeof el.getAttribute === 'function' && el.getAttribute('href')) {
      el.setAttribute('target', '_blank');
      el.setAttribute('rel', 'noopener noreferrer nofollow');
    }
  });
}

export function renderMarkdown(raw: string): string {
  if (!raw) return '';
  installLinkHook();
  const html = md.render(raw);
  // 雙重保險：就算其他規則產生了圖片、影音、內嵌框架或表單，也一律移除
  return DOMPurify.sanitize(html, {
    FORBID_TAGS: ['img', 'picture', 'source', 'video', 'audio', 'iframe', 'form', 'input', 'style'],
    FORBID_ATTR: ['style', 'srcset'],
    ADD_ATTR: ['target'],
  }) as string;
}
