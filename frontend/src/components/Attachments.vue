<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { API_BASE, headers } from '@/api/request'
import { path, type Attachment } from '@/api/trips'
import { type DetailProps, useWriter } from '@/stores/trip'
import { mediaUrl } from '@/utils/media'
import { toast, confirm } from '@/utils/ui'
import Modal from './Modal.vue'
import VoyageIcon from './VoyageIcon.vue'
const write = useWriter()
const props = defineProps<DetailProps & { initialOwner?: string }>()
const emit = defineEmits(['refresh', 'freeze'])
const owner = ref(props.initialOwner || ''),
  preview = ref<Attachment>(),
  uploading = ref(false)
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
const label = (f: Attachment) => options.value.find((o) => o.id === f.owner_id)?.title || '行程资料'
watch([preview, uploading], () => emit('freeze', !!preview.value || uploading.value))
function selectFile() {
  // #ifdef H5
  const input = document.createElement('input')
  input.type = 'file'
  input.accept = 'image/jpeg,image/png,image/webp,image/gif,application/pdf'
  input.onchange = async () => {
    const file = input.files?.[0]
    if (!file) return
    if (file.size > 20 * 1024 * 1024) return toast('请选择 20 MB 以内的文件')
    const data = new FormData()
    data.append('file', file)
    Object.entries(metadata()).forEach(([k, v]) => data.append(k, v))
    uploading.value = true
    try {
      const res = await fetch(url(), {
        method: 'POST',
        body: data,
        headers: headers(),
        credentials: 'include',
      })
      if (!res.ok) throw new Error((await res.json()).error)
      done()
    } catch (e) {
      toast(e)
    } finally {
      uploading.value = false
    }
  }
  input.click()
  // #endif
  // #ifdef MP-WEIXIN
  uni.showActionSheet({
    itemList: ['从相册或相机选择', '从聊天选择文件'],
    success: ({ tapIndex }) => {
      if (!tapIndex) chooseImage()
      else
        uni.chooseMessageFile({
          count: 1,
          type: 'file',
          extension: ['pdf'],
          success: (r) => upload(r.tempFiles[0].path),
        })
    },
  })
  // #endif
  // #ifdef APP-PLUS
  chooseImage()
  // #endif
}
function url() {
  return API_BASE + '/api' + path(props.trip.slug) + '/attachments'
}
function metadata() {
  return {
    owner_id: target.value.id || props.trip.id,
    owner_type: target.value.type,
    expected_revision: String(props.trip.revision),
  }
}
function done() {
  emit('refresh')
  toast('已上传')
}
function chooseImage() {
  uni.chooseImage({ count: 1, success: (r) => upload(r.tempFilePaths[0]) })
}
function upload(filePath: string) {
  uploading.value = true
  uni.uploadFile({
    url: url(),
    header: headers(),
    filePath,
    name: 'file',
    formData: metadata(),
    success: (r) => {
      if (r.statusCode === 201) done()
      else toast('上传失败，请检查文件并刷新重试')
    },
    fail: () => toast('网络异常'),
    complete: () => {
      uploading.value = false
    },
  })
}
function viewFile(file: Attachment, download = false) {
  const local = file.url.startsWith('/uploads/')
  const link = mediaUrl(file.url) + (local && download ? '?download=1' : '')
  if (!/^https?:\/\//.test(link) && !link.startsWith('/uploads/')) return toast('文件地址不可用')
  // #ifdef H5
  if (download) {
    const a = document.createElement('a')
    a.href = link
    a.target = '_blank'
    a.rel = 'noopener noreferrer'
    a.download = file.original_name
    a.click()
    return
  }
  if (file.kind === 'image') {
    uni.previewImage({ urls: [link] })
    return
  }
  preview.value = file
  // #endif
  // #ifndef H5
  if (!local) {
    if (file.kind === 'image') uni.previewImage({ urls: [link] })
    return
  }
  uni.downloadFile({
    url: link,
    header: headers(),
    success: (r) => {
      if (r.statusCode !== 200) return toast('附件不可用')
      if (file.kind === 'image' && download)
        uni.saveImageToPhotosAlbum({
          filePath: r.tempFilePath,
          success: () => toast('已保存到相册'),
          fail: () => toast('请允许保存到相册'),
        })
      else if (file.kind === 'image') uni.previewImage({ urls: [r.tempFilePath] })
      else
        uni.openDocument({
          filePath: r.tempFilePath,
          fileType: 'pdf',
          showMenu: true,
          fail: () => toast('请在网页端下载原文件'),
        })
    },
    fail: () => toast('附件下载失败'),
  })
  // #endif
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
      <button v-if="canEdit" class="primary" :disabled="busy || uploading" @tap="selectFile">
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
        owner ? '将上传到当前所选项目。' : '默认保存到行程资料，也可先选择具体安排或费用。'
      }}
    </view>
    <view v-if="!files.length" class="empty">
      <VoyageIcon name="folder-open" :size="30" />
      还没有附件
    </view>
    <view class="file-grid">
      <view v-for="file in files" :key="file.id" class="file">
        <view class="click" @tap="viewFile(file)">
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
        <view class="row">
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
</style>
