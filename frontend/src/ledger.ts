import type { LedgerEntry, LedgerKind } from './api'

export const LEDGER_KINDS: LedgerKind[] = ['characters', 'facts', 'foreshadows', 'summaries']
export const LEDGER_LABEL: Record<LedgerKind, string> = {
  characters: '人物',
  facts: '事实',
  foreshadows: '伏笔',
  summaries: '摘要',
}
export const CONFIRM_LABEL: Record<string, string> = {
  pending: '待确认',
  confirmed: '已确认',
  rejected: '已驳回',
}
export const CHAR_STATUS_LABEL: Record<string, string> = {
  active: '在场',
  dead: '已身亡',
  missing: '失踪',
}
export const FACT_STATUS_LABEL: Record<string, string> = {
  active: '有效',
  invalidated: '已失效',
}
export const FORESHADOW_STATUS_LABEL: Record<string, string> = {
  hidden: '未埋',
  pending: '待收',
  paid: '已收',
  abandoned: '已废弃',
}

export function ledgerTitle(kind: LedgerKind, it: LedgerEntry): string {
  if (kind === 'characters') return it.name || '（未命名人物）'
  if (kind === 'facts') return `${it.subject || '？'} ${it.predicate || '？'} ${it.object || '？'}`
  if (kind === 'foreshadows') return it.name || '（未命名伏笔）'
  return `第 ${it.chapter ?? '?'} 章${it.title ? `《${it.title}》` : ''}`
}

/** 紧凑列表用的一句话说明（章节工作区右栏） */
export function ledgerSummaryLine(kind: LedgerKind, it: LedgerEntry): string {
  if (kind === 'characters') {
    const bits: string[] = []
    if (it.role) bits.push(it.role)
    if (it.current_state) bits.push(it.current_state)
    if (!bits.length && it.immutable_traits?.length) bits.push(it.immutable_traits.join('；'))
    return bits.join(' · ')
  }
  if (kind === 'facts') {
    const bits: string[] = []
    if (it.chapter) bits.push(`第 ${it.chapter} 章`)
    if (it.status === 'invalidated') bits.push('已失效')
    if (it.note) bits.push(it.note)
    return bits.join(' · ')
  }
  if (kind === 'foreshadows') {
    const bits: string[] = []
    if (it.planted_chapter) bits.push(`第 ${it.planted_chapter} 章埋下`)
    bits.push(FORESHADOW_STATUS_LABEL[it.status || 'pending'] ?? '待收')
    if (it.due_chapter) bits.push(`预计第 ${it.due_chapter} 章回收`)
    if (it.payoff_direction) bits.push(it.payoff_direction)
    return bits.join(' · ')
  }
  if (it.events?.length) return it.events.slice(0, 2).join('；')
  return it.mainline_progress || it.hook || ''
}

export function sourceLabel(it: LedgerEntry): string {
  const parts: string[] = []
  if (it.origin === 'manual') parts.push('手动添加')
  else if (it.source_chapter) parts.push(`第 ${it.source_chapter} 章归纳`)
  else parts.push('自动归纳')
  return parts.join(' · ')
}
