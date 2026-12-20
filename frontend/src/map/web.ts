import { camera, viewport } from './viewport'
import { loadGoogleMaps, loadAmap, loadTencent } from './scriptLoaders'
import { toProviderPoint } from './coordinates'
import type { Provider } from '@/api/trips'

import { paint, pointColor, pointLabel, stationLabel, fitPath, type Point, type Route } from './journey'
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
      viewMode: '2D',
    })
  } catch (e) {
    div.remove()
    throw e
  }
  let objects: any[] = []
  function clear() {
    for (const obj of objects) {
      obj.setMap?.(null)
      obj.destroy?.()
    }
    objects = []
  }
  function draw(points: Point[], lines: Route[], active: string, fit: boolean) {
    clear()
    if (!points.length) return
    const positions = points.map((pt) => pos(pt.lat, pt.lng))
    if (p === 'tencent') {
      const markers = new lib.MultiMarker({
        map,
        geometries: points.map((pt, i) => ({ id: String(i), position: positions[i] })),
      })
      markers.on('click', (e: any) => select(points[+e.geometry.id].id))
      objects.push(markers)
    } else {
      points.forEach((pt, i) => {
        const selected = pt.id === active
        const position = positions[i],
          color = pointColor(pt, active),
          label = pointLabel(pt)
        const marker =
          p === 'google'
            ? new lib.Marker({
                map,
                position,
                title: stationLabel(pt),
                zIndex: selected ? 99 : i,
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
                zIndex: selected ? 199 : 100 + i,
                offset: new lib.Pixel(-16, -16),
                content: markerBody(pt, selected, color, points),
              })
        if (p === 'google') marker.addListener('click', () => select(pt.id))
        else marker.on('click', () => select(pt.id))
        objects.push(marker)
      })
    }
    for (const line of lines) {
      const path = line.path.map(([a, b]) => pos(a, b))
      if (path.length < 2) continue
      const { color, width, opacity, dash } = paint(line, active)
      if (p === 'tencent') {
        objects.push(
          new lib.MultiPolyline({
            map,
            styles: {
              route: new lib.PolylineStyle({
                color,
                width,
                dashArray: dash,
              }),
            },
            geometries: [{ id: 'route', styleId: 'route', paths: path }],
          }),
        )
      } else
        objects.push(
          new lib.Polyline({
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
            zIndex: line.id === active ? 90 : line.id ? 60 : 40,
            strokeStyle: line.approx ? 'dashed' : 'solid',
          }),
        )
    }
    if (!fit) return
    const view = camera(
      fitPath(points, lines),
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
    pixel(lat: number, lng: number) {
      if (p === 'amap') return map.lngLatToContainer(pos(lat, lng))
      if (p === 'tencent') return map.projectToContainer?.(pos(lat, lng))
      const projection = map.getProjection()
      if (!projection) return
      const at = projection.fromLatLngToPoint(new lib.LatLng(lat, lng))
      const center = projection.fromLatLngToPoint(map.getCenter())
      const factor = 2 ** map.getZoom()
      return {
        x: div.clientWidth / 2 + (((at.x - center.x + 384) % 256) - 128) * factor,
        y: div.clientHeight / 2 + (at.y - center.y) * factor,
      }
    },
    zoom(step: number) {
      map.setZoom(map.getZoom() + (step > 1 ? 1 : -1))
    },
    focus(pt: Point) {
      // Preserve the overview while the selected marker is visible.
      if (p === 'amap') {
        const px = map.lngLatToContainer(pos(pt.lat, pt.lng))
        const safe = viewport(element)
        if (
          px &&
          Math.abs(px.x - safe.center) < safe.width / 2 - 40 &&
          px.y > 75 &&
          px.y < div.clientHeight - 130
        )
          return
      }
      const view = camera([pt], div.clientWidth, div.clientHeight, viewport(element), map.getZoom())
      map.setCenter(pos(view.lat, view.lng))
    },
    destroy() {
      clear()
      map.destroy?.()
      div.remove()
    },
  }
}
