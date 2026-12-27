import { computed, onUnmounted, ref, watch, type Ref } from 'vue'
import { api, path, type Item, type TripDetail } from '@/api/trips'
import { dayLegs, describeLeg, coord, type LegResult } from './calendar'

export function useLegs(trip: Ref<TripDetail | undefined>, items: Ref<Item[]>, date: Ref<string>) {
  const refresh = ref(0)
  const saved = computed(() => new Map(trip.value?.itinerary_items.map((i) => [i.id, i])))
  function plan(list: Item[], day: string) {
    const t = trip.value
    if (!t) return []
    return dayLegs(list, day).map((leg) => {
      const a = saved.value.get(leg.from)?.stops || [],
        b = saved.value.get(leg.to)?.stops || []
      const same = JSON.stringify(leg.coords) === JSON.stringify([coord(a[a.length - 1]), coord(b[0])])
      const key = JSON.stringify([t.map_provider, leg.from, leg.to, leg.mode, leg.coords, refresh.value])
      return { leg, key, canFetch: same && leg.guess !== null && leg.guess > 0 }
    })
  }
  const planned = computed(() => plan(items.value, date.value))
  const results = ref<Record<string, LegResult>>({})
  let epoch = 0
  watch(
    () => JSON.stringify(planned.value.map((x) => [x.key, x.canFetch])),
    (_, __, cleanup) => {
      const run = ++epoch
      const timer = setTimeout(async () => {
        const t = trip.value
        if (!t) return
        // One request at a time. Never send unsaved coordinates to a provider.
        for (const { leg, key, canFetch } of planned.value) {
          if (run !== epoch) return
          if (!canFetch || results.value[key]) continue
          const query =
            '?from=' +
            encodeURIComponent(leg.from) +
            '&to=' +
            encodeURIComponent(leg.to) +
            '&mode=' +
            leg.mode
          try {
            const data = await api<LegResult>(path(t.slug) + '/leg' + query)
            if (run === epoch) results.value[key] = data
          } catch {
            /* the local estimate remains visibly marked */
          }
        }
      }, 350)
      cleanup(() => clearTimeout(timer))
    },
    { immediate: true },
  )
  onUnmounted(() => epoch++)
  // Only the planning tab drives the request queue. The reader reuses available results.
  function describe(plans: ReturnType<typeof plan>) {
    return plans.map(({ leg, key, canFetch }) =>
      describeLeg(leg, canFetch ? results.value[key] : undefined),
    )
  }
  const legs = computed(() => describe(planned.value))
  const lines = computed(() =>
    legs.value
      .filter((l) => l.path.length > 1 && l.duration !== 0)
      .map((l) => ({ from: l.from, to: l.to, anchors: l.coords, path: l.path, approx: !l.real })),
  )
  return {
    legs,
    lines,
    readLegs: (list: Item[], day: string) => describe(plan(list, day)),
    refreshLegs() {
      results.value = {}
      refresh.value++
    },
  }
}
