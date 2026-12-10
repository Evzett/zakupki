// Демо-выгрузка ЕИС для экрана «Аналитика ЕИС» (npm run dev:mock): 120 выдуманных закупок, цифры статистики
// считаются из них же, как в reviser/eis/stats.py — поэтому «35 закупок» на полоске = 35 строк в списке.
// Первые закупки — пакеты из демо-списка (тот же номер), они открываются на экране пакета.
import type { EisNotice, EisNoticesList, EisNoticesQuery, EisQuery, EisStats, PackageItem } from './types'

/** закупок на странице списка «Аналитика ЕИС → закупки» (настоящий API отдаёт до 200) */
export const EIS_PER_PAGE = 50

const TYPES: [string, string][] = [
  ['arithmetic', 'не сходится арифметика'],
  ['norm_status', 'НПА отменён или заменён'],
  ['broken_xref', 'ссылка на несуществующее приложение или пункт'],
  ['unit_mismatch', 'разные единицы / виды дней'],
  ['vague_requirement', 'неизмеримая формулировка'],
  ['value_mismatch', 'разные значения в файлах'],
]
const TYPE_RU = Object.fromEntries(TYPES)
const CUSTOMERS = ['КГКУ «УКС»', 'МКУ «Служба заказчика»', 'Администрация пос. Диксон', 'Администрация Таймырского района']
const OBJECTS = ['Котельная', 'Школа', 'Детский сад', 'Очистные сооружения', 'Водоснабжение']
const METHODS = ['Электронный аукцион', 'Открытый конкурс в электронной форме']
const OLD_NORMS: [string, string | null][] = [
  ['СНиП 23-01-99', 'СП 131.13330.2020'],
  ['СНиП 41-01-2003', 'СП 60.13330.2020'],
  ['СП 53-101-98', null],
  ['СНиП 2.04.01-85', 'СП 30.13330.2020'],
]

interface Row extends Omit<EisNotice, 'package_id'> {
  package_id: string | null
  files: number
  scans: number
  cost: number
  norm: [string, string | null] | null
}

/** Детерминированный генератор: демо-цифры не меняются от запуска к запуску */
function rng(seed: number) {
  let a = seed
  return () => {
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const pct = (a: number, b: number) => (b ? Math.round((1000 * a) / b) / 10 : 0)

export function makeEis(packages: PackageItem[]) {
  const r = rng(98)
  const pick = <T,>(xs: T[]) => xs[Math.floor(r() * xs.length)]
  const rows: Row[] = Array.from({ length: 120 }, (_, i) => {
    const p = packages[i]
    const n = p ? p.counts.errors + p.counts.review : pick([0, 0, 1, 2, 3, 5])
    const counts = new Map<string, number>()
    for (let k = 0; k < n; k++) {
      const t = pick(TYPES)[0]
      counts.set(t, (counts.get(t) ?? 0) + 1)
    }
    const types = [...counts].map(([type, count]) => ({ type, name: TYPE_RU[type], count })).sort((a, b) => b.count - a.count)
    const reg = p?.purchase_number ?? `03193000001260${String(i).padStart(5, '0')}`
    return {
      reg_number: reg,
      url: `https://zakupki.gov.ru/epz/order/extendedsearch/results.html?searchString=${reg}`,
      object: p ? p.title : pick(OBJECTS),
      customer: p?.customer ?? pick(CUSTOMERS),
      method: pick(METHODS),
      price: Math.round(r() * 90 + 5) * 100_000,
      published: `${String(1 + Math.floor(r() * 28)).padStart(2, '0')}.${String(1 + Math.floor(r() * 11)).padStart(2, '0')}.2026`,
      findings: n,
      errors: n - (counts.get('vague_requirement') ?? 0),
      types,
      package_id: p?.id ?? null,
      files: p?.files_count ?? 2 + Math.floor(r() * 5),
      scans: Math.floor(r() * 3),
      cost: Math.round((0.5 + r() * 2.5) * 100) / 100,
      norm: r() < 0.3 ? pick(OLD_NORMS) : null,
    }
  })

  const slice = (q: EisQuery) =>
    rows.filter((n) => (!q.year || n.published?.endsWith(`.${q.year}`)) && (!q.method || n.method === q.method))

  function stats(q: EisQuery): EisStats {
    const rs = slice(q)
    const checked = rs.length
    const withErr = rs.filter((n) => n.errors > 0).length
    const withAny = rs.filter((n) => n.findings > 0).length
    const total = rs.reduce((s, n) => s + n.findings, 0)
    const types = TYPES.map(([type, name]) => {
      const hit = rs.filter((n) => n.types.some((t) => t.type === type))
      const findings = hit.reduce((s, n) => s + (n.types.find((t) => t.type === type)?.count ?? 0), 0)
      return { type, name, findings, packages: hit.length, share_pct: pct(hit.length, checked) }
    })
      .filter((t) => t.packages)
      .sort((a, b) => b.packages - a.packages)
    const customers = CUSTOMERS.concat(packages.map((p) => p.customer ?? ''))
      .filter((c, i, xs) => c && xs.indexOf(c) === i)
      .map((customer) => {
        const cs = rs.filter((n) => n.customer === customer)
        const w = cs.filter((n) => n.findings > 0).length
        return { customer, checked: cs.length, with_findings: w, share_pct: pct(w, cs.length), findings: cs.reduce((s, n) => s + n.findings, 0) }
      })
      .filter((c) => c.checked >= 3)
      .sort((a, b) => b.findings / b.checked - a.findings / a.checked)
    const months = new Map<string, { checked: number; err: number }>()
    for (const n of rs) {
      const [, m, y] = (n.published ?? '').split('.')
      const k = `${y}-${m}`
      const v = months.get(k) ?? { checked: 0, err: 0 }
      v.checked += 1
      v.err += n.errors > 0 ? 1 : 0
      months.set(k, v)
    }
    const old = new Map<string, { code: string; status: 'cancelled' | 'replaced'; replaced_by: string | null; packages: number }>()
    for (const n of rs) {
      if (!n.norm) continue
      const [code, rb] = n.norm
      const v = old.get(code) ?? { code, status: rb ? 'replaced' : 'cancelled', replaced_by: rb, packages: 0 }
      v.packages += 1
      old.set(code, v)
    }
    const oldPk = rs.filter((n) => n.norm).length
    const cost = Math.round(rs.reduce((s, n) => s + n.cost, 0) * 100) / 100
    return {
      generated_at: '2026-12-09T10:00:00',
      notices: { total: checked, imported: checked },
      checked,
      with_findings: withAny,
      with_findings_pct: pct(withAny, checked),
      with_errors: withErr,
      with_errors_pct: pct(withErr, checked),
      findings_total: total,
      findings_per_package: checked ? Math.round((100 * total) / checked) / 100 : 0,
      types,
      customers,
      old_norms: { packages: oldPk, share_pct: pct(oldPk, checked), top: [...old.values()].sort((a, b) => b.packages - a.packages) },
      methods: METHODS.map((method) => {
        const ms = rs.filter((n) => n.method === method)
        return { method, checked: ms.length, share_pct: pct(ms.filter((n) => n.findings > 0).length, ms.length) }
      }),
      files: {
        total: rs.reduce((s, n) => s + n.files, 0),
        to_check: rs.reduce((s, n) => s + n.files, 0),
        scans: rs.reduce((s, n) => s + n.scans, 0),
        size_mb: 703.8,
      },
      kpi: {
        checked,
        downloaded: checked,
        share_errors: checked ? Math.round((1000 * withErr) / checked) / 1000 : 0,
        share_old_norms: checked ? Math.round((1000 * oldPk) / checked) / 1000 : 0,
        cost_rub: cost,
        cost_per_package_rub: checked ? Math.round((100 * cost) / checked) / 100 : 0,
      },
      by_month: [...months]
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([month, v]) => ({ month, checked: v.checked, share_errors: Math.round((1000 * v.err) / v.checked) / 1000 })),
    }
  }

  function notices(q: EisNoticesQuery, perPage: number): EisNoticesList {
    const page = q.page ?? 1
    const items = slice(q)
      .filter((n) => (!q.type || n.types.some((t) => t.type === q.type)) && (!q.customer || n.customer === q.customer))
      .sort((a, b) => b.findings - a.findings || b.errors - a.errors || a.reg_number.localeCompare(b.reg_number))
    return {
      items: items.slice((page - 1) * perPage, page * perPage).map(({ files: _f, scans: _s, cost: _c, norm: _n, ...n }) => n),
      total: items.length,
      page,
      per_page: perPage,
      type: q.type ?? null,
      type_name: q.type ? (TYPE_RU[q.type] ?? q.type) : null,
      customer: q.customer ?? null,
    }
  }

  return { stats, notices }
}
