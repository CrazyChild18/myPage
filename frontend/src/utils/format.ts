import dayjs from 'dayjs'

export function formatDateRange(start?: string | null, end?: string | null): string {
  if (!start && !end) return '日期待定'
  const s = start ? dayjs(start) : null
  const e = end ? dayjs(end) : null
  if (s && e) {
    if (s.year() === e.year()) {
      return `${s.format('YYYY.MM.DD')} — ${e.format('MM.DD')}`
    }
    return `${s.format('YYYY.MM.DD')} — ${e.format('YYYY.MM.DD')}`
  }
  return (s || e)!.format('YYYY.MM.DD')
}

export function tripDays(start?: string | null, end?: string | null): number {
  if (!start || !end) return 0
  return Math.max(1, dayjs(end).diff(dayjs(start), 'day') + 1)
}

export function daysUntil(start?: string | null): number | null {
  if (!start) return null
  return dayjs(start).startOf('day').diff(dayjs().startOf('day'), 'day')
}

export function statusLabel(status?: string): string {
  switch (status) {
    case 'upcoming':
      return '即将出发'
    case 'ongoing':
      return '旅行中'
    case 'completed':
      return '已完成'
    case 'archived':
      return '已归档'
    default:
      return '计划中'
  }
}

export function statusTone(status?: string): string {
  switch (status) {
    case 'upcoming':
      return 'sun'
    case 'ongoing':
      return 'terracotta'
    case 'completed':
      return 'moss'
    case 'archived':
      return 'muted'
    default:
      return 'paper'
  }
}

export function greeting(date = new Date()): string {
  const hour = date.getHours()
  if (hour < 6) return '夜深了'
  if (hour < 11) return '早上好'
  if (hour < 14) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
}
