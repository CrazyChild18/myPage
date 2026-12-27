<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Attachment } from '@/api/trips'
import { useWriter } from '@/stores/trip'
import { viewFile } from '@/utils/files'
import { usePhotoSources } from '@/utils/media'
import { confirm, toast } from '@/utils/ui'
import VoyageIcon from './VoyageIcon.vue'

const props = defineProps<{
  photos: Attachment[]
  title: string
  canEdit: boolean
  isOwner: boolean
  busy: boolean
}>()
const emit = defineEmits(['add'])
const write = useWriter()
const index = ref(0)
const current = computed(() => props.photos[index.value])
const reference = computed(() => current.value?.purpose === 'reference')
const { failed, source, load } = usePhotoSources(() => props.photos)

function showPhoto(id: string) {
  index.value = Math.max(
    0,
    props.photos.findIndex((p) => p.id === id),
  )
}
defineExpose({ showPhoto })
watch(
  () => props.photos,
  (_, previous) => {
    showPhoto(previous[index.value]?.id)
  },
)

function preview(file: Attachment) {
  const urls = props.photos
    .filter((p) => !failed.value[p.id])
    .map(source)
    .filter(Boolean)
  if (source(file)) uni.previewImage({ current: source(file), urls })
}
function step(delta: number) {
  index.value = (index.value + delta + props.photos.length) % props.photos.length
}
function actions() {
  const file = current.value
  const path = '/attachments/' + file.id
  const options: [string, () => void][] = []
  if (props.canEdit && !reference.value) options.push(['添加展示图', () => emit('add')])
  options.push(['下载图片', () => viewFile(file, true)])
  if (props.isOwner)
    options.push([
      '设为行程封面',
      async () => {
        if (await write('', 'PUT', { cover_attachment_id: file.id })) toast('行程封面已更新')
      },
    ])
  if (props.canEdit) {
    if (!reference.value)
      options.push([
        '移至参考图片',
        async () => {
          if (await write(path, 'PUT', { purpose: 'reference' })) toast('已移至「更多」中的参考图片')
        },
      ])
    options.push([
      '改为票据附件',
      async () => {
        if (await confirm('移入旅行附件？', '仅用于订单、确认单等需要在旅途中出示的文件。', '移入附件'))
          if (await write(path, 'PUT', { purpose: 'attachment' })) toast('已移入旅行附件')
      },
    ])
    options.push([
      reference.value ? '删除参考图片' : '删除展示图',
      async () => {
        if (await confirm('删除这张图片？', '将从「' + props.title + '」中删除图片及原件。', '删除'))
          await write(path, 'DELETE')
      },
    ])
  }
  uni.showActionSheet({
    itemList: options.map(([label]) => label),
    success: ({ tapIndex }) => options[tapIndex][1](),
  })
}
</script>
<template>
  <view v-if="current" class="gallery" :class="{ reference }">
    <swiper
      class="album"
      :current="index"
      :circular="photos.length > 1"
      :duration="220"
      @change="index = $event.detail.current"
    >
      <swiper-item v-for="(file, i) in photos" :key="file.id">
        <button v-if="failed[file.id]" class="frame retry" @tap="load(file)">
          <VoyageIcon name="refresh-cw" :size="16" />
          图片未加载，点击重试
        </button>
        <button
          v-else
          class="frame"
          :aria-label="'放大查看' + title + '第' + (i + 1) + '张图片'"
          @tap="preview(file)"
        >
          <image
            v-if="source(file)"
            class="photo"
            :mode="reference ? 'aspectFit' : 'aspectFill'"
            :src="source(file)"
            @error="failed[file.id] = true"
          />
          <text v-else class="small">加载中…</text>
        </button>
      </swiper-item>
    </swiper>
    <view v-if="photos.length > 1" class="counter">{{ index + 1 }} / {{ photos.length }}</view>
    <button class="glass menu" aria-label="图片操作" :disabled="busy" @tap="actions">
      <VoyageIcon name="ellipsis" :size="20" />
    </button>
    <template v-if="photos.length > 1">
      <button class="glass prev" aria-label="上一张图片" @tap="step(-1)">
        <VoyageIcon name="chevron-left" />
      </button>
      <button class="glass next" aria-label="下一张图片" @tap="step(1)">
        <VoyageIcon name="chevron-right" />
      </button>
    </template>
    <button
      v-if="!failed[current.id] && source(current)"
      class="glass zoom"
      aria-label="查看大图"
      @tap="preview(current)"
    >
      <VoyageIcon name="expand" :size="16" />
    </button>
  </view>
  <view v-if="current && (current.caption || reference)" class="caption small">
    {{ current.caption || current.original_name }}
  </view>
</template>
<style scoped>
.gallery {
  position: relative;
  border-radius: 14px;
  overflow: hidden;
  background: #edf3ee;
}
.album {
  height: clamp(154px, 12.5vw, 228px);
}
.reference .album {
  height: min(52vh, 460px);
}
.gallery .frame,
.photo {
  width: 100%;
  height: 100%;
  padding: 0;
  border: 0;
  border-radius: 0;
}
.gallery .frame:active {
  transform: none;
}
.retry {
  color: var(--teal);
  font-size: 13px;
}
.glass,
.counter {
  position: absolute;
  background: rgba(12, 32, 27, 0.58);
  color: #fff;
  border-radius: 18px;
  font-size: 12px;
  font-weight: 550;
}
.glass {
  width: 32px;
  height: 32px;
  right: 9px;
  padding: 0;
}
.gallery .glass:hover:not([disabled]) {
  background: rgba(12, 32, 27, 0.82);
}
.counter {
  left: 10px;
  bottom: 10px;
  padding: 3px 10px;
  font-variant-numeric: tabular-nums;
  pointer-events: none;
}
.menu {
  top: 9px;
}
.prev,
.next {
  top: calc(50% - 16px);
}
.prev {
  left: 9px;
  right: auto;
}
.zoom {
  bottom: 9px;
}
.caption {
  margin-top: -6px;
}
@media (max-width: 920px) {
  .album {
    height: clamp(158px, 47vw, 320px);
  }
  .glass {
    width: 36px;
    height: 36px;
  }
  .prev,
  .next {
    top: calc(50% - 18px);
  }
}
</style>
