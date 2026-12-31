/** 把 Markdown 正文压成适合朗读的纯文本，并按段落 / 句子切成适合语音合成的短块（TTS 用）。 */

export function markdownToPlain(md: string): string {
  let s = (md || '').replace(/\r\n/g, '\n')
  s = s.replace(/^```.*$/gm, '')
  s = s.replace(/^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$/gm, '')
  s = s.replace(/^\s*(?:[-*_]\s*){3,}$/gm, '')
  s = s.replace(/!\[[^\]]*\]\([^)]*\)/g, '')
  s = s.replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
  s = s.replace(/^\s{0,3}(?:#{1,6}\s+|>\s?|[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)/gm, '')
  s = s.replace(/^\s*\|/gm, '').replace(/\|\s*$/gm, '').replace(/\|/g, '，')
  s = s.replace(/\*\*([^*]+)\*\*/g, '$1')
  s = s.replace(/__([^_]+)__/g, '$1')
  s = s.replace(/~~([^~]+)~~/g, '$1')
  s = s.replace(/`([^`]+)`/g, '$1')
  s = s.replace(/\*([^*\n]+)\*/g, '$1')
  s = s.replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n')
  return s.trim()
}

/** 按段落 → 句子 → 逗号逐级切块，每块不超过 maxLen 字，避免浏览器长句朗读被截断。 */
export function splitForSpeech(text: string, maxLen = 110): string[] {
  const out: string[] = []
  const push = (s: string) => {
    const t = s.trim()
    if (t) out.push(t)
  }
  for (const para of (text || '').split(/\n+/)) {
    const p = para.trim()
    if (!p) continue
    const sentences = p.match(/[^。！？!?…；;：:]+[。！？!?…；;：:]*[”’」』"']*/g) ?? [p]
    let buf = ''
    for (const raw of sentences) {
      const s = raw.trim()
      if (!s) continue
      if (s.length > maxLen) {
        push(buf)
        buf = ''
        const parts = s.match(/[^，,、]+[，,、]*/g) ?? [s]
        let cur = ''
        for (const part of parts) {
          if (cur && (cur + part).length > maxLen) {
            push(cur)
            cur = ''
          }
          cur += part
          while (cur.length > maxLen) {
            push(cur.slice(0, maxLen))
            cur = cur.slice(maxLen)
          }
        }
        push(cur)
        continue
      }
      if (buf && (buf + s).length > maxLen) {
        push(buf)
        buf = ''
      }
      buf += s
    }
    push(buf)
  }
  return out
}

/**
 * 用新文本替换 Markdown 源文的整行区间（0-based，含首尾）。
 * 供「直接改」原位编辑使用：只改命中块的原始行，其余字节保持不变。
 */
export function spliceMarkdownBlock(content: string, startLine: number, endLine: number, text: string): string {
  const lines = (content || '').split('\n')
  return [...lines.slice(0, startLine), ...text.split('\n'), ...lines.slice(endLine + 1)].join('\n')
}
