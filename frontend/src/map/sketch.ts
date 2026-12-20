// Local illustration only. No provider tiles, directions or place search data are requested.
import { geoMercator, geoPath } from 'd3-geo'
import { feature } from 'topojson-client'
import type { Topology, GeometryCollection } from 'topojson-specification'
import landData from 'world-atlas/land-50m.json'
import { viewport } from './viewport'
import { transformMap } from './gesture'
import {
  paint,
  pointLabel,
  pointColor,
  stationLabel,
  cameraPath,
  hitRoute,
  type Point,
  type Route,
} from './journey'
const world = landData as unknown as Topology<{ land: GeometryCollection }>
const land = feature(world, world.objects.land)
type Coord = [number, number]
type Located = Point & { x: number; y: number }
const toCoord = (p: Pick<Point, 'lng' | 'lat'>): Coord => [p.lng, Math.min(85, Math.max(-85, p.lat))]
const radians = Math.PI / 180

export function sketch(holder: HTMLElement, select: (id: string) => void, pick: (line?: Route) => void) {
  const canvas = document.createElement('canvas')
  const context = canvas.getContext('2d')
  if (!context) throw new Error('无可用画布')
  const c = context
  canvas.style.cssText = 'display:block;width:100%;height:100%;cursor:grab;touch-action:none'
  holder.appendChild(canvas)
  const projection = geoMercator().precision(2)
  const path = geoPath(projection, c)
  let lines: Route[] = []
  let points: Point[] = [],
    located: Located[] = [],
    active = ''
  let width = 0,
    height = 0,
    scale = 1,
    x = 0,
    y = 0,
    frame = 0
  const clamp = (v: number, max: number) => Math.max(0, Math.min(v, max))
  function layout() {
    if (!points.length || !width || !height) return
    // Rotate around the circular mean to keep trips crossing the date line together.
    const sum = (fn: (val: number) => number) => points.reduce((n, p) => n + fn(p.lng * radians), 0)
    const angle = Math.atan2(sum(Math.sin), sum(Math.cos)) / radians
    projection.rotate([-angle, 0]).scale(1).translate([0, 0])
    let left = Infinity,
      right = -Infinity,
      top = Infinity,
      bottom = -Infinity
    for (const point of cameraPath(points, lines)) {
      const [px, py] = projection(toCoord(point))!
      left = Math.min(left, px)
      right = Math.max(right, px)
      top = Math.min(top, py)
      bottom = Math.max(bottom, py)
    }
    const safe = viewport(holder)
    scale = Math.min(
      Math.max(100, safe.width - 136) / (right - left || 0.0001),
      Math.max(width <= 920 ? 26 : 100, height - (width <= 920 ? 122 : 255)) / (bottom - top || 0.0001),
      1500000,
    )
    x = safe.center - (scale * (left + right)) / 2
    y = height / 2 - (width <= 920 ? 0 : 32) - (scale * (top + bottom)) / 2
  }
  function render() {
    if (!width || !height || !points.length) return
    projection
      .scale(scale)
      .translate([x, y])
      .clipExtent([
        [0, 0],
        [width, height],
      ])
    const city = scale > 9000
    const wash = c.createLinearGradient(0, 0, width, height)
    wash.addColorStop(0, '#c8e5da')
    wash.addColorStop(0.46, '#ebf2e7')
    wash.addColorStop(1, '#b9dfe8')
    c.fillStyle = city ? wash : '#b8dadb'
    c.fillRect(0, 0, width, height)
    // At street scale the coast would be misleading. Draw a local grid instead.
    if (!city) {
      c.beginPath()
      path(land)
      c.fillStyle = '#e8efde'
      c.fill()
      c.strokeStyle = '#87b6ae'
      c.lineWidth = 1.4
      c.stroke()
    }
    c.beginPath()
    for (let i = x % 48; i <= width; i += 48) {
      c.moveTo(i, 0)
      c.lineTo(i, height)
    }
    for (let i = y % 48; i <= height; i += 48) {
      c.moveTo(0, i)
      c.lineTo(width, i)
    }
    c.lineWidth = 1
    c.strokeStyle = '#ffffff66'
    c.stroke()
    located = points.map((p) => {
      const [px, py] = projection(toCoord(p))!
      return { ...p, x: px, y: py }
    })
    for (const line of lines) {
      c.beginPath()
      line.path.forEach(([lat, lng], i) => {
        const [px, py] = projection([lng, lat])!
        if (i) c.lineTo(px, py)
        else c.moveTo(px, py)
      })
      const style = paint(line, active)
      if (line.id) {
        c.strokeStyle = '#ffffffc9'
        c.lineWidth = style.width + 4
        c.setLineDash([])
        c.stroke()
      }
      c.strokeStyle = style.color
      c.globalAlpha = style.opacity
      c.lineWidth = style.width
      c.setLineDash(style.dash || [])
      c.stroke()
      c.globalAlpha = 1
    }
    const safe = viewport(holder)
    c.setLineDash([])
    const order = (pt: Point) =>
      Number(pt.emphasis === 'focus') + Number(pt.id === active && pt.emphasis === 'focus')
    const sorted = [...located].sort((a, b) => order(a) - order(b))
    c.textAlign = 'center'
    c.textBaseline = 'middle'
    for (const pt of sorted) {
      const chosen = pt.emphasis === 'focus'
      if (pt.x < -16 || pt.y < -16 || pt.x > width + 16 || pt.y > height + 16) continue
      c.beginPath()
      c.arc(pt.x, pt.y, chosen ? 18 : 14, 0, Math.PI * 2)
      c.fillStyle = pointColor(pt, active)
      c.shadowColor = '#123b3030'
      c.shadowBlur = 6
      c.shadowOffsetY = 3
      c.fill()
      c.shadowColor = 'transparent'
      c.strokeStyle = '#fff'
      c.lineWidth = 2
      c.stroke()
      c.fillStyle = 'white'
      c.font = '600 13px system-ui,sans-serif'
      c.fillText(pointLabel(pt), pt.x, pt.y + 1)
    }
    const labels: { left: number; top: number; width: number }[] = []
    for (const pt of sorted.reverse()) {
      if (pt.x < 0 || pt.y < 0 || pt.x > width || pt.y > height) continue
      if (pt.emphasis === 'muted' || (width <= 920 && height < 270 && pt.emphasis !== 'focus')) continue
      c.font = '600 12px system-ui,sans-serif'
      const text = stationLabel({
        ...pt,
        title: pt.title.length > 12 ? pt.title.slice(0, 11) + '…' : pt.title,
      })
      const w = Math.ceil(c.measureText(text).width) + 18
      const margin = width <= 920 ? 4 : points.some((p) => p.role) ? 38 : 4
      const left =
        clamp(
          pt.x - w / 2 - safe.center + safe.width / 2 - margin,
          safe.width - w - margin - (width <= 920 ? 50 : margin),
        ) +
        margin +
        safe.center -
        safe.width / 2
      const top = [pt.y - 50, pt.y + 24].find((t) => {
        if (t < (width <= 920 ? 6 : 70) || t > height - (width <= 920 ? 62 : 85)) return false
        if (labels.some((r) => r.left < left + w && left < r.left + r.width && Math.abs(r.top - t) < 29))
          return false
        return !located.some(
          (p) => p.y > t - 15 && p.y < t + 41 && p.x > left - 15 && p.x < left + w + 15,
        )
      })
      if (top === undefined) continue
      labels.push({ left, top, width: w })
      c.beginPath()
      if (c.roundRect) c.roundRect(left, top, w, 26, 7)
      else c.rect(left, top, w, 26)
      c.fillStyle =
        width <= 920 && pt.id === active ? (pt.role ? pointColor(pt, active) : '#155844') : '#fffffff2'
      c.fill()
      c.fillStyle = width <= 920 && pt.id === active ? '#fff' : '#204335'
      c.fillText(text, left + w / 2, top + 13.5)
    }
  }
  function draw() {
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(render)
  }
  const resize = new ResizeObserver(() => {
    const ratio = Math.min(window.devicePixelRatio, 2)
    width = holder.clientWidth
    height = holder.clientHeight
    canvas.width = width * ratio
    canvas.height = height * ratio
    c.setTransform(ratio, 0, 0, ratio, 0, 0)
    layout()
    draw()
  })
  resize.observe(holder)
  const pointers = new Map<number, { x: number; y: number }>()
  let tap: { x: number; y: number } | undefined
  // Defer selection until the browser click. Moving the sheet on pointerup
  // would let the following touch-generated click hit a newly exposed button.
  let pendingSelection: (() => void) | undefined
  canvas.onclick = () => {
    const action = pendingSelection
    pendingSelection = undefined
    action?.()
  }
  const local = (e: PointerEvent) => {
    const box = canvas.getBoundingClientRect()
    return { x: e.clientX - box.left, y: e.clientY - box.top }
  }
  canvas.onpointerdown = (e) => {
    pendingSelection = undefined
    if (e.button !== 0 || pointers.size >= 2) return
    const pt = local(e)
    tap = pointers.size ? undefined : pt
    pointers.set(e.pointerId, pt)
    canvas.setPointerCapture(e.pointerId)
    canvas.style.cursor = 'grabbing'
  }
  canvas.onpointermove = (e) => {
    const prev = pointers.get(e.pointerId)
    if (!prev) return
    const next = local(e)
    if (tap && Math.hypot(next.x - tap.x, next.y - tap.y) > 6) tap = undefined
    const other = [...pointers.values()].find((p) => p !== prev)
    const camera = transformMap({ x, y, scale }, prev, next, other)
    x = camera.x
    y = camera.y
    scale = camera.scale
    pointers.set(e.pointerId, next)
    draw()
  }
  function release(e: PointerEvent) {
    if (!pointers.delete(e.pointerId)) return
    tap = undefined
    if (!pointers.size) canvas.style.cursor = 'grab'
  }
  canvas.onpointercancel = canvas.onlostpointercapture = release
  canvas.onpointerup = (e) => {
    if (!pointers.has(e.pointerId)) return
    const start = tap
    release(e)
    if (!start) return
    const end = local(e)
    if (Math.hypot(start.x - end.x, start.y - end.y) > 6) return
    const d = (pt: Located) => Math.hypot(pt.x - end.x, pt.y - end.y)
    const close = located.filter((p) => d(p) < 22).sort((a, b) => d(a) - d(b))
    if (close.length) {
      const id = close[0].id
      const target = id === active ? close.find((p) => p.id !== id)?.id || id : id
      pendingSelection = () => select(target)
    } else {
      const hit = hitRoute(lines, ([lat, lng]) => projection([lng, lat])!, end.x, end.y, 12)
      pendingSelection = () => pick(hit)
    }
  }
  return {
    update(next: Point[], id: string, fit: boolean, routes: Route[]) {
      lines = routes
      active = id
      points = next
      if (fit) layout()
      draw()
    },
    zoom(step: number) {
      if (!step) layout()
      else {
        const factor = Math.min(3e6, Math.max(35, scale * step)) / scale
        scale *= factor
        const { center } = viewport(holder)
        x = center + (x - center) * factor
        y = height / 2 + (y - height / 2) * factor
      }
      draw()
    },
    destroy() {
      resize.disconnect()
      cancelAnimationFrame(frame)
      canvas.remove()
    },
  }
}
