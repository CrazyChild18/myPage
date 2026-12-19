import { request } from '@/api/request'

export type TripStatus = 'planning' | 'upcoming' | 'ongoing' | 'completed' | 'archived'
export type TripVisibility = 'private' | 'members' | 'link' | 'public'

export interface TripSummary {
  id: string
  slug: string
  owner_id: string
  title: string
  subtitle: string
  summary: string
  origin: string
  car: string
  travelers: number
  start_date: string
  end_date: string
  timezone: string
  trip_region: 'domestic' | 'overseas'
  map_provider: string
  coord_system: string
  status: TripStatus
  visibility: TripVisibility
  cover_image_url?: string
  car_image_url?: string
  node_count: number
  day_count: number
  center_lat: number
  center_lng: number
  cities: string[]
}

export interface TripDetail extends TripSummary {
  nodes: Array<Record<string, unknown>>
  edges: Array<Record<string, unknown>>
  stays: Array<Record<string, unknown>>
  lodgings: Array<Record<string, unknown>>
  routeSegments: Array<Record<string, unknown>>
}

export interface CreateTripInput {
  title: string
  start_date: string
  end_date: string
  travelers: number
  trip_region: 'domestic' | 'overseas'
  subtitle?: string
  summary?: string
  origin?: string
  car?: string
}

export const tripsApi = {
  list() {
    return request<TripSummary[]>({ url: '/api/trips' })
  },
  detail(slug: string) {
    return request<TripDetail>({ url: `/api/trips/${encodeURIComponent(slug)}` })
  },
  create(input: CreateTripInput) {
    return request<TripDetail>({ url: '/api/trips', method: 'POST', data: input })
  },
}
