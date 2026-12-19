// Only imported when the web atlas opens. All geometry stays on this device.
import { geoOrthographic, geoGraticule, geoPath, geoDistance } from 'd3-geo'
import { feature } from 'topojson-client'
import type { Topology, GeometryCollection } from 'topojson-specification'
import data from 'world-atlas/land-110m.json'
type Coord = [number, number]
export interface Pin {
  id: string
  point: Coord
}
const topology = data as unknown as Topology<{ land: GeometryCollection }>
const land = feature(topology, topology.objects.land)
const grid = geoGraticule().step([20, 20])()
const sphere = { type: 'Sphere' } as const
const clamp = (x: number) => Math.max(-90, Math.min(90, x))

export function mountGlobe(holder: HTMLElement, pins: Pin[], onSelect: (id: string) => void) {
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('当前浏览器不支持画布')
  canvas.style.cssText = 'width:100%;height:100%;touch-action:none;cursor:grab;display:block'
  holder.appendChild(canvas)
  const projection = geoOrthographic().precision(0.6).clipAngle(90)
  const path = geoPath(projection, ctx)
  let width = 0,
    height = 0,
    frame = 0,
    selected = '',
    center: Coord = [78, 35]
  let dots: { x: number; y: number; id: string }[] = []
  function circle(
    x: number,
    y: number,
    r: number,
    fill: string | CanvasGradient,
    stroke = '',
    lineWidth = 1,
  ) {
    ctx!.beginPath()
    ctx!.arc(x, y, r, 0, 2 * Math.PI)
    ctx!.fillStyle = fill
    ctx!.fill()
    if (stroke) {
      ctx!.strokeStyle = stroke
      ctx!.lineWidth = lineWidth
      ctx!.stroke()
    }
  }
  function draw() {
    const a = width / 2,
      b = height / 2,
      r = Math.min(a, b) * 0.89
    if (!r) return
    const c = ctx!
    c.clearRect(0, 0, width, height)
    projection.translate([a, b]).scale(r).rotate([-center[0], -center[1]])
    const halo = c.createRadialGradient(a, b, r * 0.8, a, b, r * 1.11)
    halo.addColorStop(0, '#adedd800')
    halo.addColorStop(0.63, '#62f5e04b')
    halo.addColorStop(1, '#62f5e000')
    circle(a, b, r * 1.11, halo)
    const water = c.createLinearGradient(a - r, b - r, a + r, b + r)
    water.addColorStop(0, '#369287')
    water.addColorStop(1, '#0d343d')
    circle(a, b, r, water)
    c.beginPath()
    path(land)
    c.fillStyle = '#9fccac'
    c.fill()
    c.strokeStyle = '#c5edcc'
    c.lineWidth = 0.5
    c.stroke()
    c.beginPath()
    path(grid)
    c.strokeStyle = '#ceffeb45'
    c.lineWidth = 0.6
    c.stroke()
    const lighting = c.createRadialGradient(
      a - 0.36 * r,
      b - 0.42 * r,
      0,
      a - 0.22 * r,
      b - 0.24 * r,
      1.3 * r,
    )
    lighting.addColorStop(0, '#fff6c43b')
    lighting.addColorStop(0.4, '#254c3800')
    lighting.addColorStop(0.7, '#062b3759')
    lighting.addColorStop(0.93, '#00232ef0')
    lighting.addColorStop(1, '#0f5568')
    circle(a, b, r, lighting)
    c.beginPath()
    path(sphere)
    c.strokeStyle = '#9feddf82'
    c.lineWidth = 1.3
    c.stroke()
    dots = []
    for (const p of pins) {
      if (geoDistance(center, p.point) >= Math.PI / 2) continue
      const [x, y] = projection(p.point)!
      dots.push({ x, y, id: p.id })
      if (p.id !== selected) circle(x, y, 4.5, 'white', '#185852', 1.6)
    }
    const pin = dots.find((p) => p.id === selected)
    if (pin) {
      const { x, y } = pin
      circle(x, y, 18, '#fff1bf33', '#ffe8a5bb')
      circle(x, y, 9, '#183e39', '#fff', 2)
      circle(x, y, 5, '#ffcd75')
    }
  }
  function resize() {
    const scale = Math.min(window.devicePixelRatio || 1, 2)
    width = holder.clientWidth
    height = holder.clientHeight
    canvas.width = width * scale
    canvas.height = height * scale
    ctx!.setTransform(scale, 0, 0, scale, 0, 0)
    draw()
  }
  const observer = new ResizeObserver(resize)
  observer.observe(holder)
  function focus(id: string, animate = true) {
    selected = id
    cancelAnimationFrame(frame)
    const point = pins.find((p) => p.id === id)?.point
    if (!point) {
      draw()
      return
    }
    const start = performance.now(),
      [lng, lat] = center
    const dx = ((((point[0] - lng) % 360) + 540) % 360) - 180
    const duration = animate && !matchMedia('(prefers-reduced-motion: reduce)').matches ? 760 : 0
    function step(now: number) {
      const p = duration ? Math.min(1, (now - start) / duration) : 1
      const t = p * p * (3 - 2 * p)
      center = [lng + dx * t, lat + (point![1] - lat) * t]
      draw()
      if (p < 1) frame = requestAnimationFrame(step)
    }
    step(start)
  }
  let drag: { id: number; x: number; y: number; start: Coord } | null = null
  canvas.onpointerdown = (e) => {
    if (drag || e.button !== 0) return
    cancelAnimationFrame(frame)
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY, start: center }
    canvas.setPointerCapture(e.pointerId)
    canvas.style.cursor = 'grabbing'
  }
  canvas.onpointermove = (e) => {
    if (!drag || e.pointerId !== drag.id) return
    const scale = 140 / Math.min(width, height)
    center = [
      drag.start[0] - (e.clientX - drag.x) * scale,
      clamp(drag.start[1] + (e.clientY - drag.y) * scale),
    ]
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(draw)
  }
  canvas.onpointerup = (e) => {
    if (!drag || e.pointerId !== drag.id) return
    if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) {
      const d = (p: (typeof dots)[number]) => Math.hypot(e.offsetX - p.x, e.offsetY - p.y)
      const hit = dots.filter((p) => d(p) < 17).sort((a, b) => d(a) - d(b))[0]
      if (hit) onSelect(hit.id)
    }
    drag = null
    canvas.style.cursor = 'grab'
  }
  canvas.onlostpointercapture = () => {
    drag = null
    canvas.style.cursor = 'grab'
  }
  resize()
  return {
    focus,
    destroy: () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
      canvas.remove()
    },
  }
}
