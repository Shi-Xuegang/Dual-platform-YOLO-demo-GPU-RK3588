import JSZip from 'jszip'
import { saveAs } from 'file-saver'

/** 批量下载图片并打包为 ZIP */
export async function downloadImagesAsZip(
  images: { url: string; name: string }[],
  zipName: string = 'error_samples.zip'
) {
  const zip = new JSZip()
  const folder = zip.folder('error_samples')

  for (const img of images) {
    try {
      const response = await fetch(img.url)
      const blob = await response.blob()
      folder?.file(img.name, blob)
    } catch (e) {
      console.error(`下载失败: ${img.name}`, e)
    }
  }

  const content = await zip.generateAsync({ type: 'blob' })
  saveAs(content, zipName)
}

/** 下载单个文件 */
export function downloadFile(url: string, filename: string) {
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
}
