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
  props.trip.attachments.filter((f) => !owner.value || f.owner_id === owner.value),
)
const itemIds = computed(() => new Set(props.trip.itinerary_items.map((i) => i.id)))
const label = (f: Attachment) => options.value.find((o) => o.id === f.owner_id)?.title || '行程资料'
const { selectFile, uploading } = useFileUpload(() => emit('refresh'))
watch([preview, uploading], () => emit('freeze', !!preview.value || uploading.value))
async function showOnItem(file: Attachment) {
  if (await write('/attachments/' + file.id, 'PUT', { purpose: 'photo' })) toast('已移至安排详情')
}
function previewFile(file: Attachment) {
  viewFile(file, false, (pdf) => (preview.value = pdf))
}
async function remove(file: Attachment) {
  if (await confirm('删除附件？', file.original_name, '删除'))
    await write('/attachments/' + file.id, 'DELETE')
}
async function makeCover(file: Attachment) {
  if (await write('', 'PUT', { cover_attachment_id: file.id })) toast('封面已更新')
}
</script>
<template>
  <view class="block flex-col">
    <view class="spread">
      <view class="subhead">旅行附件 · {{ files.length }}</view>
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
    <view v-if="canEdit" class="small">
      图片或 PDF，单个文件不超过 20 MB。{{
        target.type === 'itinerary_item'
          ? '此处存放票据等资料。安排展示图可在「安排详情」中添加。'
          : owner
            ? '将上传到当前所选项目。'
            : '默认保存到行程资料，也可先选择具体安排或费用。'
      }}
    </view>
    <view v-if="!files.length" class="empty">
      <VoyageIcon name="folder-open" :size="30" />
      还没有附件
    </view>
    <view class="file-grid">
      <view v-for="file in files" :key="file.id" class="file">
        <view class="click" @tap="previewFile(file)">
          <!-- #ifdef H5 -->
          <image
            v-if="file.kind === 'image'"
            class="thumb"
            lazy-load
            mode="aspectFill"
            :src="mediaUrl(file.url)"
          />
          <view v-else class="thumb center">
            <VoyageIcon name="file-text" :size="34" />
            {{ file.page_count ? file.page_count + ' 页' : file.kind }}
          </view>
          <!-- #endif -->
          <!-- #ifndef H5 -->
          <view class="thumb center">
            <VoyageIcon :name="file.kind === 'image' ? 'image' : 'file-text'" :size="34" />
          </view>
          <!-- #endif -->
          <view class="file-title bold truncate">{{ file.original_name }}</view>
          <view class="small truncate">{{ label(file) }}</view>
        </view>
        <view class="row wrap">
          <button
            v-if="
              canEdit &&
              file.owner_type === 'itinerary_item' &&
              file.kind === 'image' &&
              !file.is_receipt &&
              itemIds.has(file.owner_id)
            "
            class="mini flat"
            :disabled="busy || uploading"
            @tap="showOnItem(file)"
          >
            移至展示图
          </button>
          <button
            v-if="trip.role === 'owner' && file.kind === 'image'"
            class="mini flat"
            @tap="makeCover(file)"
          >
            {{ trip.cover_attachment_id === file.id ? '当前封面' : '设为封面' }}
          </button>
          <view class="grow" />
          <button class="icon-btn" aria-label="下载附件" @tap="viewFile(file, true)">
            <VoyageIcon name="download" :size="17" />
          </button>
          <button
            class="icon-btn danger"
            v-if="canEdit"
            aria-label="删除附件"
            :disabled="busy"
            @tap="remove(file)"
          >
            <VoyageIcon name="trash-2" :size="17" />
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
.file-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 18px;
}
.file {
  border: 1px solid var(--line);
  border-radius: 14px;
  overflow: hidden;
  padding: 10px;
  min-width: 0;
}
.thumb {
  width: 100%;
  height: 158px;
  display: flex;
  background: #edf3ee;
  color: var(--teal);
  border-radius: 10px;
  margin-bottom: 10px;
}
.file-title {
  font-size: 14px;
}

/* #ifdef H5 */
@media (min-width: 921px) {
  .file {
    padding: 9px;
    border-radius: 19px;
    border-color: var(--hairline);
    transition: background-color 0.16s ease-out;
  }
  .file:hover {
    background: #f4f8f6;
  }
  .thumb {
    border-radius: 13px;
    background: #eef4f1;
  }
  .file-title {
    font-size: 15px;
  }
}
/* #endif */
</style>
