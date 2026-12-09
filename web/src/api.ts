export interface IndexItem {
  code: string
  name: string
  category: string | null
  market: string | null
  has_pe: boolean
  has_pb: boolean
  has_constituents: boolean
  first_date: string | null
  last_date: string | null
  last_close: number | null
  last_pe: number | null
}

export interface Catalog {
  variables: Record<string, string>
  functions: Record<string, string>
  builtin_indicators: IndicatorDef[]
  builtin_indices: { code: string; name: string; category: string }[]
  window_units: Record<string, number>
}

export interface IndicatorDef {
  id: string
  name: string
  expression: string
  description?: string
  is_builtin?: boolean
}

export interface SeriesMeta {
  code: string
  name: string
  name_all?: string | null
  category: string | null
  market: string | null
  first_date: string
  last_date: string
  rows: number
  pe_source: string
  pb_source: string
  ps_source?: string
  has_pe: boolean
  has_pb: boolean
  has_ps?: boolean
  has_dividend_yield: boolean
  has_dividend_yield_est?: boolean
  has_roe: boolean
  bond_yield_from: string | null
  dividend_yield_points?: number
  /** 估值锚点的最后一天：之后的部分是按价格外推的，不是观测值 */
  valuation_last_date?: string | null
  valuation_stale_days?: number | null
  coverage?: Record<string, number>
}

export type VerdictLevel = 'cheap' | 'fair' | 'rich' | 'unknown'

export interface Verdict {
  kind: 'valuation' | 'volume' | 'roe'
  level: VerdictLevel
  label: string
  detail: string
  /** 口径说明：结论必须和它的算法一起显示，否则会被读成投资建议 */
  caliber: string
}

export interface PercentileBlock {
  ok: boolean
  window: string
  percentile?: number
  value?: number
  date?: string
  window_start?: string
  window_days?: number
  error?: string | null
}

export interface Overview {
  ok: boolean
  code: string
  metric: MetricKey
  label: string
  expression?: string
  window?: string
  range?: string
  step?: number
  value?: number
  last_date?: string
  stale_days?: number | null
  valuation_last_date?: string | null
  percentiles?: { window: PercentileBlock; all: PercentileBlock }
  zones?: Record<string, (number | null)[]>
  dates?: string[]
  values?: (number | null)[]
  price?: { close: (number | null)[]; volume: (number | null)[] }
  verdicts?: Record<string, Verdict>
  meta?: SeriesMeta
  error?: string
}

export type MetricKey = 'pe' | 'pb' | 'ps' | 'dividend'

export interface IndicatorSeries {
  expression: string
  values: (number | null)[]
  p20?: (number | null)[]
  p30?: (number | null)[]
  p40?: (number | null)[]
  p50?: (number | null)[]
  p60?: (number | null)[]
  p70?: (number | null)[]
  p80?: (number | null)[]
  last_value?: number
  last_date?: string
  error?: string
}

export interface SeriesPayload {
  meta: SeriesMeta
  window: string
  step: number
  dates: string[]
  price: {
    close: (number | null)[]
    open: (number | null)[]
    high: (number | null)[]
    low: (number | null)[]
    volume: (number | null)[]
  }
  indicators: IndicatorSeries[]
}

export interface SnapshotItem {
  expression: string
  ok?: boolean
  date?: string
  cursor?: string
  value?: number
  percentile?: number
  window_start?: string
  window_days?: number
  min?: number
  max?: number
  median?: number
  error?: string
}

export interface SnapshotPayload {
  code: string
  as_of: string
  window: string
  meta: SeriesMeta
  indicators: SnapshotItem[]
}

export interface ConstituentPayload {
  code: string
  as_of: string | null
  count: number
  items: {
    stock_code: string
    stock_name: string
    exchange: string
    weight: number
  }[]
}

export interface SyncRun {
  id: string
  kind: string
  target: string
  started_at: string
  finished_at: string
  rows: number
  status: string
  message: string
}

const BASE = ''

async function request<T>(path: string, init?: RequestInit & { params?: Record<string, unknown> }): Promise<T> {
  let url = BASE + path
  if (init?.params) {
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(init.params)) {
      if (v === undefined || v === null || v === '') continue
      qs.set(k, String(v))
    }
    const s = qs.toString()
    if (s) url += (url.includes('?') ? '&' : '?') + s
  }
  const res = await fetch(url, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
  })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      detail = body.detail || body.message || JSON.stringify(body)
    } catch {
      /* keep status text */
    }
    throw new Error(String(detail))
  }
  return (await res.json()) as T
}

export const api = {
  health: () => request<{ ok: boolean; daily_rows: number; db: string; static: string | null }>('/api/health'),
  catalog: () => request<Catalog>('/api/catalog'),
  indices: (q?: string) => request<{ items: IndexItem[] }>('/api/indices', { params: { q } }),
  addIndex: (code: string) =>
    request<{ code: string; status: string; rows: number; messages: string[] }>('/api/indices', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),
  series: (code: string, params: { expressions: string; window: string; start?: string; end?: string; bands?: number | boolean }) =>
    request<SeriesPayload>(`/api/indices/${encodeURIComponent(code)}/series`, { params }),
  overview: (code: string, params: { metric: MetricKey; window?: string; range?: string }) =>
    request<Overview>(`/api/indices/${encodeURIComponent(code)}/overview`, { params }),
  snapshot: (code: string, params: { expressions: string; as_of?: string; window: string }) =>
    request<SnapshotPayload>(`/api/indices/${encodeURIComponent(code)}/snapshot`, { params }),
  constituents: (code: string, limit?: number) =>
    request<ConstituentPayload>(`/api/indices/${encodeURIComponent(code)}/constituents`, {
      params: { limit },
    }),
  indicators: () => request<{ builtin: IndicatorDef[]; custom: IndicatorDef[] }>('/api/indicators'),
  saveIndicator: (payload: { name: string; expression: string; description?: string }) =>
    request<{ id: string; saved: boolean }>('/api/indicators', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteIndicator: (id: string) =>
    request<{ deleted: string }>(`/api/indicators/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  syncIndex: (code: string) =>
    request<{ code: string; status: string; rows: number; messages: string[] }>(
      `/api/sync/index/${encodeURIComponent(code)}?weights=true&valuation=true`,
      { method: 'POST' },
    ),
  syncAll: (codes?: string) =>
    request<{ job_id: string; status: string }>('/api/sync/all', {
      method: 'POST',
      params: { codes },
    }),
  syncJob: (jobId: string) =>
    request<{ status: string; error?: string; result?: unknown }>(`/api/sync/jobs/${encodeURIComponent(jobId)}`),
  runs: (limit = 30) => request<{ items: SyncRun[] }>('/api/sync/runs', { params: { limit } }),
  syncMacro: (months = 13) => request<{ status: string; rows: number; message: string }>('/api/sync/macro', { method: 'POST', params: { months } }),
}

export function fmt(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  const abs = Math.abs(value)
  if (abs >= 1000) return value.toLocaleString('zh-CN', { maximumFractionDigits: 0 })
  if (abs >= 10) return value.toFixed(Math.min(digits, 2))
  if (abs >= 1) return value.toFixed(Math.min(digits + 1, 4))
  if (abs === 0) return '0'
  if (abs < 0.001) return value.toExponential(1)
  return value.toFixed(4)
}
