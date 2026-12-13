// D-060：畫面聚焦式新手導覽的步驟內容
// 每一步指定要停在哪個分頁、要聚焦哪個元件（依序嘗試多個選擇器，找到第一個看得見的），
// 以及說明文字。找不到元件時（例如目前模型沒有「思考」按鈕、還沒有回答），
// 改在畫面中央顯示說明與 missingHint，不會卡住導覽。
// 選擇器只用各畫面既有的 class／data-testid，不需要在其他元件加標記。

export type TourTab = 'chat' | 'dashboard' | 'keys' | 'modes' | 'gallery';

export interface TourStep {
  id: string;
  /** 這一步要顯示的分頁；導覽會自動切過去 */
  tab: TourTab;
  /** 要聚焦的元件，依序嘗試；空陣列＝不聚焦，卡片放畫面中央 */
  targets: string[];
  icon: string;
  title: string;
  body: string;
  points?: string[];
  /** 找不到元件時額外顯示的說明 */
  missingHint?: string;
}

export const TOUR_STORAGE_KEY = 'ai_platform_onboarding_completed';
/** 導覽版本：存的值不同時會再自動開一次（舊版新手指引存的是 'true'） */
export const TOUR_VERSION = 'tour-v1';

export const TOUR_STEPS: TourStep[] = [
  {
    id: 'welcome',
    tab: 'chat',
    targets: [],
    icon: '🪐',
    title: '歡迎使用 AI Platform',
    body: '這是只在你電腦上跑的多模型 AI 平台：Gemini、Claude 和本機 LM Studio 都能在同一個對話室使用，還能分析 PDF、看圖、生圖、搜尋網頁、看用量。接下來會一個一個把功能框出來介紹。',
    points: [
      '按「下一步」或鍵盤 → 前進，← 回上一步',
      '按「跳過」或 Esc 可隨時離開',
      '之後隨時按右上角「新手指引」再看一次',
    ],
  },
  {
    id: 'nav-tabs',
    tab: 'chat',
    targets: ['.nav-tabs'],
    icon: '🧭',
    title: '上方五個分頁',
    body: '平台的功能分成五個分頁，切換分頁不會中止正在生成的回覆。',
    points: [
      '對話室：聊天、PDF、圖片、生圖、搜尋都在這裡',
      '限流儀表板：看額度和用量',
      '圖片庫：所有上傳與生成的圖片',
      '金鑰管理、模式設定：使用前的設定',
    ],
  },
  {
    id: 'keys',
    tab: 'keys',
    targets: ['.keys-page .add-btn', '.keys-page .page-header'],
    icon: '🔑',
    title: '第一步：新增金鑰',
    body: '使用雲端模型（Gemini、Claude）或網頁搜尋（Tavily）前，先在這裡按「＋ 新增金鑰」。金鑰會在本機加密保存，畫面只顯示末 4 碼。',
    points: [
      '本機 LM Studio 不需要金鑰',
      '可選免費額度或付費方案，付費可設花費上限',
      '每把金鑰都能按「測試連線」確認是否可用',
    ],
  },
  {
    id: 'sidebar',
    tab: 'chat',
    targets: ['.sidebar'],
    icon: '🗂️',
    title: '左側對話清單',
    body: '在這裡新增、搜尋、切換對話。按「新增對話」只會回到空白畫面，送出第一則訊息後對話才會出現在清單，標題自動取訊息開頭。',
    points: [
      '每個對話的選單可置頂、改名、刪除',
      '正在背景生成的對話會標「生成中」',
      '上方的收合按鈕可把清單縮成窄條，讓輸入區更寬',
    ],
  },
  {
    id: 'model',
    tab: 'chat',
    targets: ['.floating-trigger-btn', '.model-widget-container'],
    icon: '⚡',
    title: '右下角：選擇模型',
    body: '點這裡打開模型選擇器，可切換 Gemini、Claude，或在「自架 API」分頁填 LM Studio 等本機網址。點選後立即生效。',
    points: [
      '換模型時會自動挑對應供應商的金鑰',
      '自架 API 有常用範本，可按「🔍 搜尋模型」列出可用模型',
    ],
  },
  {
    id: 'header-controls',
    tab: 'chat',
    targets: ['.chat-header .controls'],
    icon: '🎛️',
    title: '模式與金鑰',
    body: '對話上方可以選這次要用的「模式」（帶入預先寫好的 System Prompt）和「金鑰」。淺色／深色主題在最上方導覽列右側（新手指引旁）切換，所有分頁一起變。',
    points: [
      '模式要先在「模式設定」分頁建立才會出現',
      '生成中不能切換金鑰與模式',
    ],
  },
  {
    id: 'composer',
    tab: 'chat',
    targets: ['.chat-input-area .input-wrapper', '.chat-input-area'],
    icon: '💬',
    title: '輸入框',
    body: '在這裡輸入問題，Enter 送出、Shift + Enter 換行。回答會一個字一個字即時顯示，生成中右側會出現「停止生成」。',
    points: [
      '可以直接 Ctrl+V 貼上截圖，或把圖片、PDF 拖進對話區',
      '自己送出的訊息之後可以編輯再重送',
    ],
  },
  {
    id: 'pdf',
    tab: 'chat',
    targets: ['[data-testid="toggle-pdf-panel-btn"]'],
    icon: '📄',
    title: 'PDF 功能',
    body: '打開 PDF 文件分析工作區：上傳 PDF 後可選摘要、重點結論、行動項目、翻譯、分類關鍵字、問答、自訂指令。執行前會先顯示預估卡（Token、呼叫次數、費用）。',
    points: [
      '長文件問答會用本機段落檢索，只送相關段落',
      '掃描型 PDF 要先做 OCR 文字辨識（本機 Tesseract 免費）',
      '單檔上限 20 MB、500 頁',
    ],
  },
  {
    id: 'image',
    tab: 'chat',
    targets: ['[data-testid="attach-image-btn"]'],
    icon: '🖼️',
    title: '圖片：讓模型看圖',
    body: '附加圖片讓模型一起看（png／jpg／webp，每則最多 4 張、單張 10 MB）。雲端模型會自動判斷能不能看圖。',
    points: [
      '本機模型第一次要勾「這個模型支援看圖」，之後會記住',
      'PDF 和圖片不能放在同一則訊息',
    ],
  },
  {
    id: 'image-gen',
    tab: 'chat',
    targets: ['[data-testid="image-gen-toggle"]'],
    icon: '🎨',
    title: '生圖',
    body: '切換成生圖模式後，輸入框的文字會拿去本機生圖伺服器（例如 sd-server）產生圖片，不計費。',
    points: [
      '第一次要填生圖網址（例如 http://127.0.0.1:7860/v1）、模型名稱與尺寸',
      '再按一次回到一般對話',
    ],
  },
  {
    id: 'web-search',
    tab: 'chat',
    targets: ['[data-testid="web-search-toggle"]'],
    icon: '🌐',
    title: '網頁搜尋',
    body: '開啟後，這則訊息會先用 Tavily 搜尋網頁再回答，回答會標 [1]、[2] 並在下方列出來源。',
    points: [
      '需要先新增 Tavily 金鑰，每次搜尋用掉一次額度',
      '每則訊息手動開啟，送出後自動關回去',
      '可讓模型先把問題整理成搜尋關鍵字',
    ],
  },
  {
    id: 'thinking',
    tab: 'chat',
    targets: ['[data-testid="thinking-toggle"]'],
    icon: '🧠',
    title: '思考',
    body: '讓支援思考的模型先想過再回答（比較慢）。思考過程會顯示在回覆上方，開始回答後自動收起，可以再點開來看。',
    missingHint: '目前選的模型沒有思考功能，所以輸入列沒有顯示這個按鈕；換成支援思考的模型後就會出現在「搜尋」旁邊。',
  },
  {
    id: 'quick-actions',
    tab: 'chat',
    targets: ['[data-testid="quick-action-area"]'],
    icon: '🔁',
    title: '回答下方的快捷欄',
    body: '最新一則回答下方會出現快捷欄，也會顯示 Token 用量與生成耗時。',
    points: [
      '重新生成：用同一個模型重答一次',
      '換模型再跑：用別的模型回答同一個問題，並排比較',
      '模型建議的下一步：點了會把文字放進輸入框',
    ],
    missingHint: '目前畫面還沒有回答，所以看不到快捷欄；送出第一則訊息、回答完成後就會出現在回答下方。',
  },
  {
    id: 'dashboard',
    tab: 'dashboard',
    targets: ['.dashboard-page .dash-tabs', '.dashboard-page'],
    icon: '📊',
    title: '限流儀表板',
    body: '「限流監控」顯示每個模型的每分鐘請求、每分鐘 Token、每日請求還剩多少，每 5 秒更新；「用量分析」看一段時間的 Token、費用與呼叫次數，可匯出 CSV。',
    points: [
      'Gemini 每日額度在美國太平洋時間午夜重置（台北下午 3～4 點）',
      '費用都是本機估算，實際以供應商帳單為準',
    ],
  },
  {
    id: 'gallery',
    tab: 'gallery',
    targets: ['.gallery-page .page-header', '.gallery-page'],
    icon: '🖼️',
    title: '圖片庫',
    body: '所有對話中上傳或生成的圖片都在這裡，新的在前，附提示詞與所屬對話。可依來源與對話篩選。',
    points: ['刪除要按兩次確認；刪除對話時，該對話的圖片也會一起刪除'],
  },
  {
    id: 'modes',
    tab: 'modes',
    targets: ['[data-testid="add-mode-btn"]', '.modes-page .page-header'],
    icon: '✨',
    title: '模式設定',
    body: '按「＋ 新增模式」建立常用的角色或寫作風格（名稱＋System Prompt），之後在對話室上方的「模式」選單選用。',
  },
  {
    id: 'finish',
    tab: 'chat',
    targets: ['.guide-btn'],
    icon: '🚀',
    title: '準備好了！',
    body: '介紹完畢。建議先到「金鑰管理」新增金鑰，再回到對話室開始第一個對話。忘記功能時，隨時按這裡重看導覽。',
  },
];
