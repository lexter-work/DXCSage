import { toast } from './toast'

function copyFromTextArea(text: string) {
  // Clipboard API access is unavailable on plain HTTP outside localhost.
  const focused = document.activeElement
  const field = document.createElement('textarea')
  field.value = text
  field.readOnly = true
  field.style.position = 'fixed'
  field.style.opacity = '0'
  document.body.append(field)
  try {
    field.select()
    return document.execCommand('copy')
  } finally {
    field.remove()
    if (focused instanceof HTMLElement) focused.focus({ preventScroll: true })
  }
}

export async function copyText(text: string, what: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
    } else if (!copyFromTextArea(text)) {
      throw new Error('Clipboard unavailable')
    }
    toast(`${what} copied`)
  } catch {
    toast(`Could not copy ${what}. Select the text to copy it manually.`)
  }
}
