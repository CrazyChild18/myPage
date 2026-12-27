<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useFileUpload, viewFile } from '@/utils/files'
import type { Attachment } from '@/api/trips'
import { type DetailProps, useWriter } from '@/stores/trip'
import { mediaUrl } from '@/utils/media'
import { toast, confirm } from '@/utils/ui'
import Modal from './Modal.vue'
import VoyageIcon from './VoyageIcon.vue'
const write = useWriter()
const props = defineProps<DetailProps & { initialOwner?: string }>()
const emit = defineEmits(['refresh', 'freeze'])
const owner = ref(props.initialOwner || ''),
  preview = ref<Attachment>()
const options = computed(() => [
  { id: '', title: '所有附件', type: 'trip' },
  { id: props.trip.id, title: '行程资料', type: 'trip' },
  ...props.trip.itinerary_items.map((i) => ({
    id: i.id,
    type: 'itinerary_item',
    title: i.date.slice(5) + ' · ' + i.title,
  })),
  ...props.trip.expenses.expenses.map((e) => ({
    id: e.id!,
    type: 'expense',
    title: '收据 · ' + e.title,
  })),
])
const target = computed(() => options.value.find((o) => o.id === owner.value) || options.value[0])
const files = computed(() =>
  props.trip.attachments.filter(
    (f) => f.purpose === 'attachment' && (!owner.value || f.owner_id === owner.value),
  ),
)
const itemIds = computed(() => new Set(props.trip.itinerary_items.map((i) => i.id)))
const label = (f: Attachment) => options.value.find((o) => o.id === f.owner_id)?.title || '行程资料'
const { selectFile, uploading } = useFileUpload(() => emit('refresh'))
watch([preview, uploading], () => emit('freeze', !!preview.value || uploading.value))
function previewFile(file: Attachment) {
  viewFile(file, false, (pdf) => (preview.value = pdf))
}
async function remove(file: Attachment) {
  if (await confirm('删除附件？', file.original_name, '删除'))
    await write('/attachments/' + file.id, 'DELETE')
}
function actions(file: Attachment) {
  if (!props.canEdit || props.busy || uploading.value) return
  const options: [string, () => void][] = []
  const move = async (purpose: 'photo' | 'reference') => {
    if (await write('/attachments/' + file.id, 'PUT', { purpose }))
      toast(purpose === 'photo' ? '已移至安排详情' : '已移至「更多」中的参考图片')
  }
  if (file.kind === 'image' && !file.is_receipt) {
    if (file.owner_type === 'itinerary_item' && itemIds.value.has(file.owner_id))
      options.push(['移至安排展示图', () => move('photo')])
    if (file.owner_type === 'trip' || file.owner_type === 'itinerary_item')
      options.push(['移至参考图片', () => move('reference')])
  }
  options.push(['删除附件', () => remove(file)])
  uni.showActionSheet({
    itemList: options.map(([name]) => name),
    success: ({ tapIndex }) => options[tapIndex][1](),
  })
}
function size(bytes: number) {
  if (!bytes) return ''
  if (bytes < 1024 * 1024) return Math.ceil(bytes / 1024) + ' KB'
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
}
</script>
<template>
  <view class="block flex-col documents">
    <view class="spread">
      <view class="subhead">旅行附件 · {{ files.length }} 份</view>
      <button
        v-if="canEdit"
        class="primary"
        :disabled="busy || uploading"
        @tap="selectFile(trip, target)"
      >
        <VoyageIcon name="upload" />
        {{ uploading ? '上传中…' : '上传附件' }}
      </button>
    </view>
    <picker :range="options" range-key="title" @change="owner = options[+$event.detail.value].id">
      <view class="field spread">
        <text class="truncate">{{ target.title }}</text>
        <VoyageIcon name="chevron-down" />
      </view>
    </picker>
    <view class="small">
      订单、确认单和票据可在这里查看或下载。
      <text v-if="canEdit">支持图片和 PDF，每份不超过 20 MB。</text>
    </view>
    <view v-if="!files.length" class="empty">
      <VoyageIcon name="folder-open" :size="30" />
      {{ owner ? '这里还没有附件' : '还没有旅行附件' }}
    </view>
    <view v-else class="file-list">
      <view v-for="file in files" :key="file.id" class="document">
        <button
          class="preview"
          role="button"
          tabindex="0"
          :aria-label="'查看' + file.original_name"
          @tap="previewFile(file)"
          @keydown.enter.space.prevent="previewFile(file)"
        >
          <view class="file-icon" :class="{ pdf: file.kind === 'pdf' }">
            <VoyageIcon :name="file.kind === 'image' ? 'image' : 'file-text'" :size="22" />
          </view>
          <view class="grow">
            <view class="file-title bold">{{ file.original_name || '未命名文件' }}</view>
            <view class="small metadata">
              {{ label(file) }}
              <text v-if="file.page_count">· {{ file.page_count }} 页</text>
              <text v-if="file.size_bytes">· {{ size(file.size_bytes) }}</text>
            </view>
          </view>
        </button>
        <view class="actions">
          <button
            class="tinted download"
            role="button"
            tabindex="0"
            :aria-label="'下载' + file.original_name"
            @tap="viewFile(file, true)"
            @keydown.enter.space.prevent="viewFile(file, true)"
          >
            <VoyageIcon name="download" :size="17" />
            下载
          </button>
          <button
            v-if="canEdit"
            class="icon-btn"
            role="button"
            tabindex="0"
            :aria-label="file.original_name + '的更多操作'"
            :disabled="busy || uploading"
            @tap="actions(file)"
            @keydown.enter.space.prevent="actions(file)"
          >
            <VoyageIcon name="ellipsis" />
          </button>
        </view>
      </view>
    </view>
    <!-- #ifdef H5 -->
    <Modal v-if="preview" :title="preview.original_name" @close="preview = undefined">
      <iframe
        v-if="preview.kind === 'pdf' && preview.page_count && preview.url.startsWith('/uploads/')"
        :src="mediaUrl(preview.url)"
        title="PDF 预览"
        style="width: 100%; height: 56vh; border: 0"
      />
      <view v-else class="note">此文件暂不支持预览，请下载后查看。</view>
      <button class="primary" @tap="viewFile(preview, true)">下载文件</button>
    </Modal>
    <!-- #endif -->
  </view>
</template>
<style scoped>
.documents {
  max-width: 920px;
  margin: 0 auto;
}
.file-list {
  border-top: 1px solid var(--line);
}
.document,
.actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.document {
  padding: 12px 0;
}
.document + .document {
  border-top: 1px solid var(--line);
}
.preview {
  flex: 1;
  min-width: 0;
  justify-content: flex-start;
  gap: 13px;
  padding: 4px;
  text-align: left;
  white-space: normal;
  height: auto;
  line-height: 1.5;
}
.file-title {
  font-size: 15px;
  overflow-wrap: anywhere;
}
.metadata {
  margin-top: 3px;
  font-weight: 400;
  overflow-wrap: anywhere;
}
.file-icon {
  flex: none;
  width: 44px;
  height: 48px;
  border-radius: 12px;
  color: var(--teal);
  background: #eef5f0;
  display: flex;
  align-items: center;
  justify-content: center;
}
.pdf {
  color: #a34625;
  background: #fff0e9;
}
.download {
  gap: 6px;
  padding: 0 14px;
}
@media (hover: hover) {
  .preview:hover {
    background: #f5f8f6;
  }
}
@media (max-width: 600px) {
  .preview {
    padding: 0;
    gap: 8px;
  }
  .file-icon {
    width: 34px;
    height: 40px;
    border-radius: 9px;
  }
  .actions {
    gap: 0;
  }
  .download {
    gap: 4px;
    padding: 0 9px;
    font-size: 13px;
  }
  .metadata {
    font-size: 12px;
  }
}
</style>
