/** 下载辅助：带登录 cookie 取文件（fetch），按 Content-Disposition 的 filename* 存盘；失败抛后端 detail。 */
export async function downloadFrom(url: string, fallbackName: string): Promise<string> {
  const res = await fetch(url, { credentials: 'same-origin' })
  if (!res.ok) {
    let msg = `导出失败（${res.status}）`
    try {
      const data = await res.json()
      if (data && typeof data.detail === 'string') msg = data.detail
    } catch {
      /* 非 JSON 响应保留默认文案 */
    }
    throw new Error(msg)
  }
  const blob = await res.blob()
  const cd = res.headers.get('Content-Disposition') || ''
  const m = /filename\*=UTF-8''([^;]+)/i.exec(cd)
  let name = fallbackName
  if (m) {
    try {
      name = decodeURIComponent(m[1].trim())
    } catch {
      /* 保留 fallback */
    }
  }
  const href = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = href
  a.download = name
  a.style.display = 'none'
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(href), 4000)
  return name
}
