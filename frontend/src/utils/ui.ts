import type { Item, TripSummary } from '@/api/trips'
import { mediaUrl } from './media'
export const home = () => uni.reLaunch({ url: '/pages/home/index' })
export const login = () => uni.reLaunch({ url: '/pages/login/index' })
export const open = (page: string, slug = '', extra = '', replace = false) => {
  const url = '/pages-trip/' + page + '?slug=' + encodeURIComponent(slug) + extra
  if (replace) uni.redirectTo({ url })
  else uni.navigateTo({ url })
}
export function back() {
  if (getCurrentPages().length > 1) uni.navigateBack()
  else home()
}
export const message = (e: unknown) => (e instanceof Error ? e.message : String(e || '请稍后重试'))
export const toast = (e: unknown) => uni.showToast({ title: message(e), icon: 'none', duration: 2400 })
export const confirm = (title: string, content: string, confirmText = '确认') =>
  new Promise<boolean>((resolve) =>
    uni.showModal({
      title,
      content,
      confirmText,
      confirmColor: '#226152',
      success: (r) => resolve(!!r.confirm),
      fail: () => resolve(false),
    }),
  )
export const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x))
export const money = (v?: string | number) =>
  '¥' +
  Number(v || 0)
    .toFixed(2)
    .replace(/\B(?=(\d{3})+(?!\d))/g, ',')
export const labels: Record<string, string> = {
  lodging: '住宿',
  activity: '活动',
  meal: '餐饮',
  transport: '交通',
  owner: '所有者',
  editor: '可编辑',
  viewer: '只读',
  amap: '高德地图',
  tencent: '腾讯地图',
  google: 'Google Maps',
  flight: '飞机',
  car: '驾车',
  walk: '步行',
  train: '火车',
  high_speed_rail: '高铁',
  subway: '地铁',
  bus: '巴士',
  ferry: '渡轮',
  other: '其他',
}
export const itemType = (i: Item) =>
  i.type === 'activity' && i.details.activity_subtype === 'meal' ? 'meal' : i.type
export const typeIcon: Record<string, string> = {
  lodging: 'bed-double',
  meal: 'utensils',
  activity: 'camera',
  transport: 'car',
}
export const itemIcon = (i: Item) =>
  (
    ({
      flight: 'plane',
      train: 'train-front',
      high_speed_rail: 'train-front',
      subway: 'train-front',
      ferry: 'ship',
      walk: 'footprints',
      bus: 'bus',
    }) as Record<string, string>
  )[i.details.mode || ''] || typeIcon[itemType(i)]
export function cover(t: TripSummary) {
  if (t.cover_image_url?.startsWith('/uploads/')) return mediaUrl(t.cover_image_url)
  if (/冰岛|Iceland/i.test(t.title)) return '/static/iceland.jpg'
  if (/京都|日本|kyoto/i.test(t.title)) return '/static/kyoto.jpg'
  if (/大连|海边|海岸|沙滩/.test(t.title)) return '/static/sea.jpg'
  if (/湖|山|瑞士|阿尔卑斯/.test(t.title)) return '/static/alps.jpg'
  if (t.cover_image_url?.startsWith('https://')) return t.cover_image_url
  return '/static/forest.jpg'
}
