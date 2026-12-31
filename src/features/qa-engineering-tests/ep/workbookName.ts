export function epWorkbookName(input = '') {
  return input.trim().replace(/(?:\.xlsx)+$/i, '').trim()
}

export function epWorkbookNameError(input = '') {
  if (!input.trim()) return ''
  const name = epWorkbookName(input)
  if (!name || name.endsWith('.') || /[\\/:*?"<>|]/.test(name)
    || Array.from(name).some(char => char.charCodeAt(0) < 32)) {
    return '请输入有效的文件名，避开斜杠、冒号等符号和末尾的句点。'
  }
  if (/^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]) *(?:\.|$)/i.test(name) || name.startsWith('~$')) {
    return '这个名称由系统保留，请换一个文档名称。'
  }
  if (name.length > 150) return '文档名称最多可填 150 个字符。'
  return ''
}
