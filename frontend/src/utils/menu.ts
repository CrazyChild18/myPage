export function menuPosition(
  anchor: { left: number; top: number; bottom: number },
  viewport: {
    windowWidth: number
    windowHeight: number
    statusBarHeight?: number
    safeAreaInsets?: { bottom: number }
  },
  count: number,
) {
  const width = Math.min(236, viewport.windowWidth - 24)
  const left = Math.max(12, Math.min(anchor.left - 6, viewport.windowWidth - width - 12))
  const gap = 5,
    frame = 12
  const mobile = viewport.windowWidth <= 920
  const header = mobile ? 60 : 0
  const up = anchor.top - (viewport.statusBarHeight || 0) - header - 12 - gap - frame
  const navigation = mobile ? 62 : 0
  const down =
    viewport.windowHeight -
    navigation -
    (viewport.safeAreaInsets?.bottom || 0) -
    12 -
    anchor.bottom -
    gap -
    frame
  const desired = Math.min(count, 6) * 44
  const above = down < desired && up > down
  const height = Math.max(44, Math.min(desired, above ? up : down))
  const top = above ? anchor.top - height - frame - gap : anchor.bottom + gap
  return { width, height, left, top, above }
}
