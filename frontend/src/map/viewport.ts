// The map occupies the whole canvas. Fit stops to the unobscured area between the panels.
export function viewport(holder: HTMLElement) {
  const slot = holder.parentElement?.querySelector<HTMLElement>('.map-safe')
  const width = slot?.offsetWidth || holder.clientWidth
  const toolbar = holder.parentElement?.querySelector<HTMLElement>('.journey')
  const topInset = toolbar?.offsetHeight ? toolbar.offsetTop + toolbar.offsetHeight : 0
  return { width, center: (slot?.offsetLeft || 0) + width / 2, topInset }
}

const rad = Math.PI / 180
const wrap = (lng: number) => ((((lng + 540) % 360) + 360) % 360) - 180
export function camera(
  points: { lat: number; lng: number }[],
  width: number,
  height: number,
  safe: { width: number; center: number; topInset?: number },
  level?: number,
  fractional = false,
) {
  const origin = points[0].lng
  const xs = points.map((pt) => wrap(pt.lng - origin) / 360)
  const ys = points.map(
    (pt) => Math.asinh(Math.tan(Math.max(-85, Math.min(85, pt.lat)) * rad)) / (2 * Math.PI),
  )
  const west = Math.min(...xs),
    east = Math.max(...xs),
    north = Math.max(...ys),
    south = Math.min(...ys)
  const mobile = width <= 920
  const span = Math.min(
    Math.max(80, safe.width - 132) / (east - west),
    mobile
      ? Math.max(26, height - (safe.topInset ? 244 : 176)) / (north - south)
      : Math.max(80, height - 256) / (north - south),
  )
  const fit = Math.log2(span / 256)
  const zoom =
    level ??
    (points.length === 1
      ? 13
      : Math.max(1, Math.min(15, fractional ? Math.floor(fit * 10) / 10 : Math.floor(fit))))
  const world = 256 * 2 ** zoom
  const lng = wrap(origin + 360 * ((west + east) / 2 + (width / 2 - safe.center) / world))
  const lat = Math.atan(Math.sinh(2 * Math.PI * ((north + south) / 2 - (mobile ? 0 : 30) / world))) / rad
  return { lat, lng, zoom }
}
