import { request, type RequestMethod } from '@/api/request'
export type Role = 'owner' | 'editor' | 'viewer'
export type Provider = 'amap' | 'google' | 'tencent'
export type TripStatus = 'planning' | 'upcoming' | 'ongoing' | 'completed' | 'archived'
export interface Member {
  id: string
  name: string
  avatar_color: string
  role: Role
  user_id: string
  state: string
}
export interface Stop {
  name: string
  address: string
  city?: string
  lat?: number | null
  lng?: number | null
  provider?: string
  provider_place_id?: string
  role?: string
  terminal?: string
  platform?: string
  code?: string
}
export interface Expense {
  id?: string
  title: string
  amount: string
  currency: string
  exchange_rate?: string
  spent_date: string
  category_id?: string
  category?: string
  notes?: string
  item_id?: string
  item_label?: string
  base_amount?: string
}
export type TravelMode = 'walk' | 'car' | 'transit'
export interface Item {
  parent_item_id?: string | null
  onward_mode?: TravelMode
  overlaps_with?: string
  elapsed_minutes?: number
  photos?: Attachment[]
  id: string
  title: string
  description: string
  type: 'activity' | 'transport' | 'lodging'
  date: string
  time: string
  end_date: string
  end_time: string
  timezone: string
  end_timezone: string
  status: string
  sort_order?: number
  stops: Stop[]
  details: {
    mode?: string
    carrier?: string
    activity_subtype?: string
    room_type?: string
    booking_no?: string
    guests?: number
    service_number?: string
    carriage?: string
    travel_class?: string
    baggage?: string
    check_in_gate?: string
    seat?: string
    booking_site?: string
  }
  expense?: Expense
  routes: {
    from_stop: number
    to_stop: number
    provider: string
    geometry: [number, number][]
    distance_m: number
    duration_s?: number
    approximate: boolean
  }[]
}
export interface TripSummary {
  id: string
  slug: string
  title: string
  subtitle: string
  summary: string
  start_date: string
  end_date: string
  origin: string
  car: string
  travelers: number
  trip_region: 'domestic' | 'overseas'
  timezone: string
  map_provider: Provider
  status: TripStatus
  role: Role
  members: Member[]
  node_count: number
  day_count: number
  cities: string[]
  days_left: number | null
  total: string
  revision: number
  anchor?: [number, number] | null
  cover_image_url?: string
  cover_attachment_id?: string
}
export interface ChecklistItem {
  id: string
  title: string
  category: string
  notes: string
  due_date: string
  members: { member_id: string; confirmed_at: string | null }[]
}
export interface Attachment {
  id: string
  purpose: 'photo' | 'attachment' | 'reference'
  is_receipt: boolean
  kind: string
  owner_type: string
  owner_id: string
  url: string
  original_name: string
  size_bytes: number
  page_count?: number
  caption?: string
}
export interface Category {
  id: string
  key?: string
  name: string
}
export interface Bucket {
  name: string
  count: number
  total: string
  category_id: string
}
export interface TripDetail extends TripSummary {
  itinerary_items: Item[]
  attachments: Attachment[]
  reference_images?: Attachment[]
  checklist: { items: ChecklistItem[] }
  expenses: {
    expenses: Expense[]
    categories: Category[]
    summary: {
      total: string
      item_total: string
      other_total: string
      by_category: Bucket[]
      unclassified: Bucket
    }
  }
}
export interface MapsConfig {
  providers: { id: Provider; label: string; can_search: boolean }[]
  defaults: { domestic: Provider; overseas: Provider }
  public_keys: Record<string, string>
}

export function api<T = any>(
  url: string,
  method: RequestMethod = 'GET',
  data?: unknown,
  timeout?: number,
) {
  return request<T>({ url: '/api' + url, method, data, timeout })
}
export const path = (slug: string) => '/trips/' + encodeURIComponent(slug)
export const tripsApi = {
  list: () => api<TripSummary[]>('/trips'),
  detail: (slug: string, since?: number) =>
    api<TripDetail & { notModified?: boolean }>(
      path(slug) + '/bundle' + (since ? '?since=' + since : ''),
    ),
  create: (data: Partial<TripSummary>, from?: string) =>
    api<TripSummary>(from ? path(from) + '/copy' : '/trips', 'POST', data),
  maps: () => api<MapsConfig>('/map-providers'),
  write: (t: TripSummary, url: string, method: RequestMethod, data: Record<string, unknown> = {}) =>
    api(path(t.slug) + url, method, { ...data, expected_revision: t.revision }, 120000),
}
