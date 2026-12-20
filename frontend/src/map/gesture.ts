type Finger = { x: number; y: number }
type Camera = Finger & { scale: number }

// Screen coordinates are local to the map. Keep the same geographic point
// under the midpoint as the fingers spread, pinch or move together.
export function transformMap(camera: Camera, before: Finger, after: Finger, other?: Finger) {
  if (!other) return { ...camera, x: camera.x + after.x - before.x, y: camera.y + after.y - before.y }
  const distance = (p: Finger) => Math.max(1, Math.hypot(p.x - other.x, p.y - other.y))
  const scale = Math.min(3e6, Math.max(35, (camera.scale * distance(after)) / distance(before)))
  const factor = scale / camera.scale
  const axis = (key: 'x' | 'y') =>
    (after[key] + other[key]) / 2 + (camera[key] - (before[key] + other[key]) / 2) * factor
  return { x: axis('x'), y: axis('y'), scale }
}
