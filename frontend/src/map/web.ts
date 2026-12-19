import { loadGoogleMaps, loadAmap, loadTencent } from './scriptLoaders'
import { toProviderPoint } from './coordinates'
import type { Provider } from '@/api/trips'

export interface Point {
  id: string
  title: string
  lat: number
  lng: number
  number: number
}
export interface Route {
  path: [number, number][]
  approx: boolean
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
          color = selected ? '#c55c33' : '#166450',
          label = String(pt.number)
        const marker =
          p === 'google'
            ? new lib.Marker({
                map,
                position,
                title: pt.title,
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
                title: pt.title,
                zIndex: selected ? 199 : 100 + i,
                offset: new lib.Pixel(-16, -16),
                content:
                  '<div style="background:' +
                  color +
                  ';width:31px;height:31px;color:white;text-align:center;line-height:28px;border:2px solid white;border-radius:50%;box-shadow:0 2px 8px #163a2666;font-size:14px;font-weight:bold">' +
                  label +
                  '</div>',
              })
        if (p === 'google') marker.addListener('click', () => select(pt.id))
        else marker.on('click', () => select(pt.id))
        objects.push(marker)
      })
    }
    for (const line of lines) {
      const path = line.path.map(([a, b]) => pos(a, b))
      const color = line.approx ? '#938973' : '#167660'
      if (p === 'tencent') {
        objects.push(
          new lib.MultiPolyline({
            map,
            styles: {
              route: new lib.PolylineStyle({
                color,
                width: 5,
                dashArray: line.approx ? [6, 5] : undefined,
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
            strokeWeight: 4,
            strokeColor: color,
            strokeOpacity: line.approx ? 0.6 : 0.9,
            strokeStyle: line.approx ? 'dashed' : 'solid',
          }),
        )
    }
    if (!fit) return
    if (positions.length === 1) {
      map.setCenter(positions[0])
      map.setZoom(13)
    } else if (p === 'amap') map.setFitView(objects, false, [70, 55, 165, 55], 15)
    else {
      const bounds = new lib.LatLngBounds()
      for (const point of positions) bounds.extend(point)
      map.fitBounds(bounds, p === 'google' ? 65 : { padding: 65 })
    }
  }
  return {
    draw,
    focus(pt: Point) {
      map.setCenter(pos(pt.lat, pt.lng))
    },
    destroy() {
      clear()
      map.destroy?.()
      div.remove()
    },
  }
}
