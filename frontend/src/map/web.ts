import { camera, viewport } from './viewport'
import { loadGoogleMaps, loadAmap, loadTencent } from './scriptLoaders'
import { toProviderPoint } from './coordinates'
import type { Provider } from '@/api/trips'

import {
  paint,
  pointColor,
  pointLabel,
  stationLabel,
  cameraPath,
  hitRoute,
  type Point,
  type Route,
} from './journey'
function markerBody(pt: Point, selected: boolean, color: string, points: Point[]) {
  const pin = document.createElement('div')
  pin.textContent = pointLabel(pt)
  pin.style.cssText =
    'position:relative;background:' +
    color +
    ';width:31px;height:31px;color:white;text-align:center;line-height:28px;border:2px solid white;border-radius:50%;box-shadow:0 2px 8px #163a2666;font-size:14px;font-weight:bold'
  if (selected) {
    const tag = document.createElement('span')
    tag.textContent = stationLabel(pt)
    tag.style.cssText =
      'position:absolute;left:50%;transform:translateX(-50%);padding:0 9px;max-width:134px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:26px;font-size:12px;background:#175848f5;box-shadow:0 2px 8px #14372f25;border-radius:9px;pointer-events:none'
    if (pt.role) tag.style.backgroundColor = color
    const below =
      pt.role === '到' ||
      points.some(
        (other) =>
          other.lat > pt.lat && other.lat - pt.lat < 0.01 && Math.abs(other.lng - pt.lng) < 0.01,
      )
    if (points.length > 1) {
      if (points.every((other) => other.lng >= pt.lng)) tag.style.transform = 'translateX(-15%)'
      else if (points.every((other) => other.lng <= pt.lng)) tag.style.transform = 'translateX(-85%)'
    }
    tag.style.top = below ? '36px' : '-35px'
    pin.appendChild(tag)
  }
  return pin
}
export async function mountMap(
  element: HTMLElement,
  p: Provider,
  keys: Record<string, string>,
  initial: Point,
  select: (id: string) => void,
  pick: (line?: Route) => void,
) {
  if (!keys[p]) throw new Error('no map')
  const lib = await (p === 'google'
    ? loadGoogleMaps(keys[p])
    : p === 'amap'
      ? loadAmap(keys[p], keys.amap_security)
      : loadTencent(keys[p]))
  const pos = (lat: number, lng: number) => {
    const [a, b] = toProviderPoint(lat, lng, p)
    return p === 'google' ? { lat: a, lng: b } : p === 'amap' ? [b, a] : new lib.LatLng(a, b)
  }
  // AMap requires an HTMLDivElement. uni-app's <view> renders as <uni-view> on H5.
  const div = document.createElement('div')
  div.style.cssText = 'width:100%;height:100%;position:relative'
  element.appendChild(div)
  let map: any
  try {
    map = new lib.Map(div, {
      center: pos(initial.lat, initial.lng),
      zoom: 11,
      mapTypeControl: false,
      streetViewControl: false,
      fullscreenControl: false,
      gestureHandling: 'greedy',
      zoomControl: false,
      cameraControl: false,
      showControl: false,
      viewMode: '2D',
    })
  } catch (e) {
    div.remove()
    throw e
  }
  let objects: any[] = []
  let rendered: Route[] = []
  // Tencent can send the base map event and the overlay event for one tap.
  let blank: ReturnType<typeof setTimeout> | undefined
  function overlay(action: () => void) {
    clearTimeout(blank)
    action()
  }
  function background(event: any) {
    if (p === 'amap' && event.pixel) {
      const { x, y } = event.pixel
      const hit = hitRoute(
        rendered,
        ([lat, lng]) => {
          const px = map.lngLatToContainer(pos(lat, lng))
          return [px.x, px.y]
        },
        x,
        y,
        12,
      )
      if (hit) return pick(hit)
    }
    clearTimeout(blank)
    blank = setTimeout(() => pick(), 0)
  }
  const backgroundListener =
    p === 'google' ? map.addListener('click', background) : map.on('click', background)
  function clear() {
    for (const obj of objects) {
      obj.setMap?.(null)
      obj.destroy?.()
    }
    objects = []
  }
  function draw(points: Point[], lines: Route[], active: string, fit: boolean) {
    clear()
    rendered = lines
    if (!points.length) return
    const positions = points.map((pt) => pos(pt.lat, pt.lng))
    if (p === 'tencent') {
      const styles: Record<string, any> = {}
      const markers = new lib.MultiMarker({
        map,
        geometries: points
          .map((pt, i) => {
            const key = String(i)
            const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="36" height="36"><circle cx="18" cy="18" r="16" fill="${pointColor(pt, active)}" stroke="white" stroke-width="2"/><text x="18" y="23" text-anchor="middle" font-size="14" fill="white">${pointLabel(pt)}</text></svg>`
            styles[key] = new lib.MarkerStyle({
              width: 36,
              height: 36,
              anchor: { x: 18, y: 18 },
              src: 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg),
            })
            return { id: key, styleId: key, position: positions[i] }
          })
          .sort(
            (a, b) =>
              Number(points[+a.id].emphasis === 'focus') - Number(points[+b.id].emphasis === 'focus'),
          ),
        styles,
      })
      markers.on('click', (e: any) => overlay(() => select(points[+e.geometry.id].id)))
      objects.push(markers)
    } else {
      points.forEach((pt, i) => {
        const selected = pt.emphasis === 'focus'
        const order = (selected ? 2000 : 100) + (pt.id === active ? 1000 : 0) + i
        const position = positions[i],
          color = pointColor(pt, active),
          label = pointLabel(pt)
        const marker =
          p === 'google'
            ? new lib.Marker({
                map,
                position,
                title: stationLabel(pt),
                zIndex: order,
                label: { text: label, color: '#fff', fontWeight: '700' },
                icon: {
                  path: lib.SymbolPath.CIRCLE,
                  scale: selected ? 17 : 14,
                  fillColor: color,
                  fillOpacity: 1,
                  strokeColor: 'white',
                  strokeWeight: 2,
                },
              })
            : new lib.Marker({
                map,
                position,
                title: stationLabel(pt),
                zIndex: order,
                bubble: false,
                offset: new lib.Pixel(-16, -16),
                content: markerBody(pt, selected, color, points),
              })
        const onMarker = () => overlay(() => select(pt.id))
        if (p === 'google') marker.addListener('click', onMarker)
        else marker.on('click', onMarker)
        objects.push(marker)
      })
    }
    for (const line of lines) {
      const path = line.path.map(([a, b]) => pos(a, b))
      if (path.length < 2) continue
      const { color, width, opacity, dash } = paint(line, active)
      const layer =
        p === 'tencent'
          ? new lib.MultiPolyline({
              map,
              styles: {
                route: new lib.PolylineStyle({
                  color,
                  width,
                  dashArray: dash,
                }),
              },
              geometries: [{ id: 'route', styleId: 'route', paths: path }],
            })
          : new lib.Polyline({
              map,
              path,
              strokeWeight: width,
              strokeColor: color,
              strokeOpacity: p === 'google' && dash ? 0 : opacity,
              ...(p === 'google' && dash
                ? {
                    icons: [
                      {
                        icon: {
                          path: 'M 0,-1 0,1',
                          strokeOpacity: opacity,
                          strokeWeight: width,
                          strokeColor: color,
                          scale: dash[0] / 2,
                        },
                        offset: '0',
                        repeat: dash[0] + dash[1] + 'px',
                      },
                    ],
                  }
                : {}),
              zIndex: line.emphasis === 'focus' ? 90 : line.id ? 60 : 40,
              bubble: false,
              clickable: true,
              strokeStyle: line.approx ? 'dashed' : 'solid',
            })
      const onLine = () => overlay(() => pick(line))
      if (p === 'google') layer.addListener('click', onLine)
      else layer.on('click', onLine)
      objects.push(layer)
    }
    if (!fit) return
    const view = camera(
      cameraPath(points, lines),
      div.clientWidth,
      div.clientHeight,
      viewport(element),
      undefined,
      p === 'amap',
    )
    const center = pos(view.lat, view.lng)
    if (p === 'amap') map.setZoomAndCenter(view.zoom, center, false, 380)
    else {
      map.setZoom(view.zoom)
      map.setCenter(center)
    }
  }
  return {
    draw,
    zoom(step: number) {
      map.setZoom(map.getZoom() + (step > 1 ? 1 : -1))
    },
    destroy() {
      clearTimeout(blank)
      if (p === 'google') backgroundListener.remove()
      else map.off('click', background)
      clear()
      map.destroy?.()
      div.remove()
    },
  }
}
