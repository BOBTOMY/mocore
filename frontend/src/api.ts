export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export interface User {
  id: number
  username: string
  role: string
}

export interface SetupStatus {
  initialized: boolean
  app: string
  version: string
  data_dir: string
  books_dir: string
  default_books_dir: string
}

export interface GenreLine {
  id: string
  name: string
  desc: string
}

export interface Meta {
  app: { name: string; version: string }
  genre_lines: GenreLine[]
  stages: string[]
  statuses: string[]
}

export interface Project {
  id: string
  name: string
  idea: string
  genre_line: string
  status: string
  current_stage: string
  stage_index: number
  word_count: number
  chapter_count: number
  created_at: string
  updated_at: string
}

export interface StorageInfo {
  data_dir: string
  books_dir: string
  default_books_dir: string
  writable: boolean
  error: string | null
  disk: { total: number; used: number; free: number }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(`/api${path}`, {
    credentials: 'same-origin',
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
  })
  if (res.status === 204) return undefined as T
  const text = await res.text()
  let data: any = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = null
    }
  }
  if (!res.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `请求失败（${res.status}）`
    throw new ApiError(res.status, detail)
  }
  return data as T
}
