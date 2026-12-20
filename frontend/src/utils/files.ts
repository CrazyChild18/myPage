import { ref } from 'vue'
import { API_BASE, headers } from '@/api/request'
import { path, type Attachment, type TripDetail } from '@/api/trips'
import { mediaUrl } from './media'
import { toast } from './ui'

export function useFileUpload(onUploaded: (file: Attachment) => void) {
  const uploading = ref(false)
  function selectFile(
    trip: TripDetail,
    owner: { id: string; type: string },
    purpose: 'photo' | 'attachment' = 'attachment',
  ) {
    if (uploading.value) return
    const url = API_BASE + '/api' + path(trip.slug) + '/attachments'
    // Capture the owner and version before the picker opens, even if the trip refreshes.
    const metadata = {
      owner_id: owner.id || trip.id,
      owner_type: owner.type,
      expected_revision: String(trip.revision),
      purpose,
    }
    const photo = purpose === 'photo'
    // #ifdef H5
    const input = document.createElement('input')
    input.type = 'file'
    input.accept = 'image/jpeg,image/png,image/webp,image/gif' + (photo ? '' : ',application/pdf')
    input.onchange = async () => {
      const file = input.files?.[0]
      if (!file) return
      if (file.size > 20 * 1024 * 1024) return toast('请选择 20 MB 以内的文件')
      const data = new FormData()
      data.append('file', file)
      Object.entries(metadata).forEach(([k, v]) => data.append(k, v))
      uploading.value = true
      try {
        const res = await fetch(url, {
          method: 'POST',
          body: data,
          headers: headers(),
          credentials: 'include',
        })
        if (!res.ok) throw new Error((await res.json()).error)
        done(await res.json())
      } catch (e) {
        toast(e)
      } finally {
        uploading.value = false
      }
    }
    input.click()
    // #endif
    // #ifdef MP-WEIXIN
    if (photo) return chooseImage()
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
    function done(file: Attachment) {
      onUploaded(file)
      toast(photo ? '已添加展示图' : '已上传')
    }
    function chooseImage() {
      uni.chooseImage({ count: 1, success: (r) => upload(r.tempFilePaths[0]) })
    }
    function upload(filePath: string) {
      uploading.value = true
      uni.uploadFile({
        url,
        header: headers(),
        filePath,
        name: 'file',
        formData: metadata,
        success: (r) => {
          if (r.statusCode === 201) done(JSON.parse(r.data))
          else toast('上传失败，请检查文件并刷新重试')
        },
        fail: () => toast('网络异常'),
        complete: () => {
          uploading.value = false
        },
      })
    }
  }
  return { selectFile, uploading }
}

export function viewFile(file: Attachment, download = false, previewPdf?: (file: Attachment) => void) {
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
  previewPdf?.(file)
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
