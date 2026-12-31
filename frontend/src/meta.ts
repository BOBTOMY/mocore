/** 线路 / 状态的共享展示元数据（书架与工作台共用）。 */
export interface LineMeta {
  name: string
  cls: string
  hue: number
}

export const LINE_META: Record<string, LineMeta> = {
  'shuang-gan': { name: '爽感线', cls: 'tag-accent', hue: 12 },
  'zhi-gan': { name: '质感线', cls: 'tag-jade', hue: 168 },
  'qing-gan': { name: '情感女频线', cls: 'tag-gold', hue: 38 },
}

export const STATUS_LABEL: Record<string, string> = {
  ideating: '构思中',
  writing: '写作中',
  paused: '暂停',
  completed: '已完本',
}

export const STAGE_STATUS_LABEL: Record<string, string> = {
  pending: '未开始',
  generating: '生成中',
  awaiting_confirm: '待确认',
  confirmed: '已确认',
  blocked: '被拦截',
  needs_human: '需人工处理',
}

export function lineMetaOf(id: string | undefined | null): LineMeta {
  return LINE_META[id ?? ''] ?? { name: id ?? '未知线路', cls: 'tag-gray', hue: 30 }
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

export function countChars(text: string): number {
  return text.replace(/\s+/g, '').length
}
