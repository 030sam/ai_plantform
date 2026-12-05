import type { ChatMessage } from '../components/MessageHistory.vue';

/**
 * D-048：同一個問題的多份回答（換模型重跑／重新生成）。
 * 規則與後端 app/services/answer_groups.py 相同：
 * - 重跑出來的回答 metadata.rerun_of = 組長 id；組長 metadata.context_answer_id = 「後續用這份」選的回答
 * - 被取代的訊息後端已經濾掉（隱藏保留在資料庫），這裡收到的都是看得到的訊息
 */
export const MAX_ANSWERS_PER_QUESTION = 4;

export function rerunRootId(msg: ChatMessage): number | null {
  const v = msg.metadata?.rerun_of;
  return typeof v === 'number' ? v : null;
}

export function groupRootId(msg: ChatMessage): number {
  return rerunRootId(msg) ?? msg.id;
}

function textOf(msg: ChatMessage): string {
  return (msg.content_blocks || [])
    .filter((b) => b.type === 'text')
    .map((b) => b.text || '')
    .join('');
}

export function isUsableAnswer(msg: ChatMessage): boolean {
  return msg.role === 'assistant' && (msg.status === 'completed' || msg.status === 'aborted') && !!textOf(msg).trim();
}

export function isPdfAnswer(msg: ChatMessage): boolean {
  return !!msg.metadata?.action_id;
}

/** D-049：生圖的提示詞與結果（要用「生圖」重新產生，不能重跑、重新生成或編輯） */
export function isImageGenMessage(msg: ChatMessage | null | undefined): boolean {
  return !!msg?.metadata?.image_generation;
}

export function hasFileBlock(msg: ChatMessage): boolean {
  return (msg.content_blocks || []).some((b) => b.type === 'file');
}

export interface AnswerGroup {
  rootId: number;
  answers: ChatMessage[];
  /** 後續對話會送給模型的那一份 */
  contextAnswerId: number | null;
  /** 組長（被重新生成取代時已隱藏，這時為 null，選擇記錄由後端保存） */
  root: ChatMessage | null;
}

export type DisplayItem =
  | { kind: 'message'; msg: ChatMessage }
  | { kind: 'answers'; group: AnswerGroup };

/** 與後端 choose_context_answer 相同；優先採用後端回傳的 is_context_answer */
export function chooseContextAnswer(root: ChatMessage | null, answers: ChatMessage[]): number | null {
  if (answers.length === 0) return null;
  // 後端已算好（GET /messages 的 is_context_answer，組長被隱藏時也正確）就直接用
  const flagged = answers.find((a) => a.is_context_answer === true);
  if (flagged) return flagged.id;
  const byId = new Map(answers.map((a) => [a.id, a]));
  if (root) {
    const chosen = root.metadata?.context_answer_id;
    if (typeof chosen === 'number' && byId.has(chosen) && isUsableAnswer(byId.get(chosen)!)) return chosen;
    if (byId.has(root.id) && isUsableAnswer(root)) return root.id;
  }
  const usable = [...answers].sort((a, b) => a.id - b.id).find(isUsableAnswer);
  return usable ? usable.id : Math.min(...answers.map((a) => a.id));
}

/** 把訊息清單整理成畫面要顯示的項目：連續、同一組的回答併成一組（並排顯示）。 */
export function buildDisplayItems(messages: ChatMessage[]): DisplayItem[] {
  const items: DisplayItem[] = [];
  for (const msg of messages) {
    if (msg.role !== 'assistant') {
      items.push({ kind: 'message', msg });
      continue;
    }
    const rootId = groupRootId(msg);
    const last = items[items.length - 1];
    if (last && last.kind === 'answers' && last.group.rootId === rootId) {
      last.group.answers.push(msg);
    } else {
      items.push({ kind: 'answers', group: { rootId, answers: [msg], contextAnswerId: null, root: null } });
    }
  }
  for (const item of items) {
    if (item.kind !== 'answers') continue;
    const g = item.group;
    g.root = g.answers.find((a) => a.id === g.rootId) ?? null;
    g.contextAnswerId = chooseContextAnswer(g.root, g.answers);
  }
  return items;
}

/** 每份回答的標題：模型名稱；同一組裡同一個模型出現第 2 次以後加「（第 N 次）」 */
export function answerLabels(answers: ChatMessage[]): Record<number, string> {
  const seen: Record<string, number> = {};
  const labels: Record<number, string> = {};
  for (const a of answers) {
    const name = a.model || 'AI 助手';
    seen[name] = (seen[name] || 0) + 1;
    labels[a.id] = seen[name] > 1 ? `${name}（第 ${seen[name]} 次）` : name;
  }
  return labels;
}

/** 目前對話最新一輪的回答組（最後一項是回答時才有） */
export function latestAnswerGroup(messages: ChatMessage[]): AnswerGroup | null {
  const items = buildDisplayItems(messages);
  const last = items[items.length - 1];
  return last && last.kind === 'answers' ? last.group : null;
}

/** 一組裡算進上限的回答數（失敗的不算，與後端相同） */
export function countedAnswers(group: AnswerGroup): number {
  return group.answers.filter((a) => a.status !== 'failed').length;
}
