'use strict'
const el = id => document.getElementById(id)
const photos = []
const captionLimit = 200
const notes = { 1: '', 2: '' }
const ids = [1, 2]
const nameFor = id => id === 1 ? '第一组' : '第二组'
const countFor = id => photos.filter(photo => photo.group === id).length
const limitFor = id => connection.noteLimits?.[id] ?? connection.noteLimit ?? 0
const groups = document.querySelectorAll('input[name="group"]')
function selectGroup(group) {
  connection.group = group
  for (const radio of groups) radio.checked = Number(radio.value) === group
  el('heading').textContent = '拍摄产品图 · ' + nameFor(group)
  el('noteLabel').textContent = nameFor(group) + '备注（选填）'
  el('note').value = notes[group]
}
for (const radio of groups) radio.onchange = () => {
  notes[connection.group] = el('note').value
  selectGroup(Number(radio.value))
  display()
}
let connection
let busy = false
let challenge
let offerId
const expired = '接收已停止或超时。请在电脑打开「拍照上传」里的「拍摄产品图」，再重新连接。'
const offline = '暂时连不上电脑。请检查网络，并确认电脑的 QA 申请单显示「手机待连接」或「手机接收中」。若已停止，请在电脑上恢复手机接收。'
const needsPair = '这个浏览器还没有配对。请在电脑上点「手机待连接」→「连接详情」→「新手机配对」，再在手机上点「重新连接电脑」。'
const networkError = error => error.name === 'TypeError' || error.name === 'AbortError'
const occupied = '已有手机连接。请先在电脑上核对已收照片。需要更换手机或恢复一次性配对时，请在电脑上点「切换手机」，再重新连接。'
const prefix = 'rr-qa-phone:'
const credential = id => prefix + id
function savedPhoneIds() {
  try {
    return Object.keys(localStorage).filter(name => name.startsWith(prefix))
      .map(name => name.slice(prefix.length)).filter(id => /^[\da-f-]{36}$/.test(id))
  } catch { return [] }
}
const encode = bytes => btoa(String.fromCharCode(...bytes))
const decode = value => Uint8Array.from(atob(value), c => c.charCodeAt(0))
if (location.protocol === 'https:') el('help').textContent = '请使用公司指定的拍照网址，在电脑上核对照片并确认保存。'

async function post(path, data, ticket) {
  const headers = { 'Content-Type': 'application/json' }
  if (ticket) headers.Authorization = 'Bearer ' + ticket
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), path === '/send' ? 45000 : 6000)
  let response
  try {
    response = await fetch(path, {
      method: 'POST', headers, credentials: 'omit', redirect: 'error', body: JSON.stringify(data), signal: controller.signal,
    })
    if (response.ok) return await response.json()
  } finally {
    clearTimeout(timeout)
  }
  if (path === '/resume' && response.status === 403) return
  if (response.status === 423) throw Object.assign(new Error(occupied), { status: 423 })
  if (response.status === 428) throw Object.assign(new Error(needsPair), { status: 428 })
  if (response.status === 410) throw Object.assign(new Error(expired), { status: 410 })
  if (response.status === 409) throw new Error(connection?.documents ? '文档或剩余张数已变化，请重新连接核对文档。' : '照片已经提交，请回电脑查看。')
  if (response.status === 403) throw Object.assign(new Error(ticket ? expired : '配对码不正确，请核对后再输入。'), { status: 403 })
  throw new Error(path === '/send' ? '提交失败，请检查照片和备注后再试。' : offline)
}

const hasDraft = () => photos.length > 0 || ids.some(id => notes[id].trim())
const docSelect = el('document')
function chooseDocument(doc) {
  connection.documentId = doc.id
  connection.label = doc.label
  connection.limit = doc.limit
  connection.noteLimits = doc.noteLimits
  docSelect.value = doc.id
  el('capture').hidden = false
  el('error').textContent = ''
  display()
}
function showDocuments(preferred, previous) {
  const list = connection.documents
  el('destination').hidden = false
  el('refresh').disabled = false
  docSelect.textContent = ''
  docSelect.append(new Option('请选择要拍摄的文档', ''))
  docSelect.options[0].disabled = true
  for (const doc of list) {
    const option = new Option(doc.label + (doc.limit ? ' · 本批限选 ' + doc.limit + ' 张' : ' · 已满'), doc.id)
    option.disabled = !doc.limit
    docSelect.append(option)
  }
  const match = list.find(doc => doc.id === preferred && doc.limit)
  if (match) return chooseDocument(match)
  connection.documentId = ''
  el('capture').hidden = true
  docSelect.value = ''
  docSelect.disabled = !list.some(doc => doc.limit)
  el('report').textContent = docSelect.disabled ? '暂无可拍的文档，请在电脑核对后刷新。'
    : previous && hasDraft() ? '原文档已变更。请核对「' + previous + '」后重新选择，照片尚未发送。'
    : '选好文档后，就能分组拍照。'
}
docSelect.onchange = () => {
  const doc = connection.documents.find(item => item.id === docSelect.value && item.limit)
  if (!doc || busy) return
  if (hasDraft() && doc.id !== connection.documentId &&
      !window.confirm('将未发送的照片和备注改发到「' + doc.label + '」？请核对文档。')) {
    docSelect.value = connection.documentId
    return
  }
  if (!hasDraft()) el('notice').textContent = ''
  chooseDocument(doc)
}

function connected(session, notice, switchDocument = false) {
  const previous = connection
  const pendingGroup = photos.length && connection?.group
  connection = session
  el('notice').textContent = (session.phoneId ? '手机 ' + session.phoneId.slice(0, 8).toUpperCase() + ' · ' : '') + notice
  el('code').value = ''
  el('pair').hidden = true
  selectGroup(pendingGroup || session.group)
  if (hasDraft()) el('notice').textContent += '已保留未确认的照片和备注。请核对电脑上的文档和已收照片，再决定是否发送。'
  else if (switchDocument) el('notice').textContent = '请选择要拍摄的文档。'
  el('capture').hidden = false
  busy = false
  if (session.documents) {
    const preferred = previous?.documentId || (hasDraft() ? '' : session.initial)
    return showDocuments(switchDocument ? '' : preferred, previous?.label)
  }
  display()
}

async function connect(switchDocument = false) {
  if (busy) return
  busy = true
  el('pair').hidden = el('done').hidden = el('again').hidden = el('capture').hidden = true
  el('destination').hidden = el('other').hidden = true
  el('again').textContent = '重新连接电脑'
  el('again').className = ''
  el('error').textContent = ''
  el('notice').textContent = '正在连接电脑…'
  try {
    // Keep a one-time pairing usable for the same open report, including
    // browsers where there is no saved key. Never send photos on reconnect.
    if (connection?.ticket) {
      try {
        const capacity = await post('/challenge', { continue: true }, connection.ticket)
        return connected({ ...connection, ...capacity }, '已连接，可选择组别继续拍摄。', switchDocument)
      } catch (error) {
        if (error.status !== 403) throw error
        connection.ticket = ''
      }
    }
    const request = await post('/challenge', { phoneIds: savedPhoneIds() })
    challenge = request.challenge
    offerId = request.offerId
    let signature
    try {
      const key = request.phoneId && localStorage.getItem(credential(request.phoneId))
      if (key) signature = encode(nacl.sign.detached(new TextEncoder().encode(challenge), decode(key)))
    } catch { /* Browser storage disabled or cleared. Fall back to a code. */ }
    if (signature) {
      const next = await post('/resume', { phoneId: request.phoneId, signature })
      if (next) return connected(next, '已自动连接，无需输入配对码。', switchDocument)
    }
    el('notice').textContent = '每部手机首次配对一次，其他手机的配对记录会保留。'
    el('pair').hidden = false
  } catch (error) {
    el('notice').textContent = ''
    el('error').textContent = (error.status ? error.message : offline)
      + (photos.length ? '照片和备注已保留，请勿刷新页面。' : '')
    el('again').hidden = false
  } finally {
    busy = false
  }
}

el('again').onclick = () => connect()
el('other').onclick = () => connect(true)
el('refresh').onclick = () => connect(!connection?.documentId)
window.addEventListener('popstate', () => {
  if (!el('done').hidden && connection?.documents) void connect()
})
window.addEventListener('online', () => {
  if (!el('again').hidden && el('done').hidden) void connect()
})
window.addEventListener('pageshow', event => {
  if (event.persisted && !busy && !hasDraft()) void connect()
})
el('pair').onsubmit = async event => {
  event.preventDefault()
  if (busy) return
  const button = event.target.querySelector('button')
  el('error').textContent = ''
  button.disabled = busy = true
  let created
  try {
    const remember = el('remember').checked
    let keys
    if (remember && offerId) {
      // Do not replace a previously trusted phone if this browser blocks storage.
      try {
        const existing = localStorage.getItem(credential(offerId))
        if (existing) keys = nacl.sign.keyPair.fromSecretKey(decode(existing))
        else {
          const pair = nacl.sign.keyPair()
          created = encode(pair.secretKey)
          localStorage.setItem(credential(offerId), created)
          keys = pair
        }
      } catch { /* One-time code still works. */ }
    }
    const session = await post('/pair', { code: el('code').value, challenge, publicKey: keys && encode(keys.publicKey) })
    let notice = remember ? '浏览器无法记住手机，本次仍可传图。' : '仅本次连接。'
    if (keys && session.phoneId === offerId) notice = '请收藏此网址。电脑确认记住后，下次用同一浏览器打开即可。'
    connected(session, notice)
  } catch (error) {
    if (created && (error.status === 403 || error.status === 423)) {
      try {
        if (localStorage.getItem(credential(offerId)) === created) localStorage.removeItem(credential(offerId))
      } catch { /* No permission to change storage. */ }
    }
    el('error').textContent = networkError(error) ? offline : error.message
    el('again').hidden = error.status === 403
    if (!el('again').hidden) el('pair').hidden = true
  } finally {
    button.disabled = busy = false
  }
}

function showNoteHelp() {
  const current = connection.group
  notes[current] = el('note').value
  const remaining = id => limitFor(id) - notes[id].trim().length
  const tooLong = ids.find(id => remaining(id) < 0)
  const missing = ids.find(id => notes[id].trim() && !countFor(id))
  const mixed = !connection.noteLimits && countFor(1) && countFor(2)
  el('noteHelp').textContent = tooLong ? nameFor(tooLong) + '备注过长，请减少 ' + (-remaining(tooLong)) + ' 个字符。'
    : missing ? '请为' + nameFor(missing) + '添加照片或清空该组备注。'
    : mixed ? '电脑端版本较旧，请更新后再一起发送。'
    : !limitFor(current) ? '本组备注空间不足，仍可发送照片。'
    : remaining(current) < 100 ? '还可以填写 ' + remaining(current) + ' 个字符。'
    : '备注将放在' + nameFor(current) + '照片下方。'
  el('note').setAttribute('aria-invalid', String(remaining(current) < 0))
  el('send').disabled = busy || !photos.length || photos.length > connection.limit || !!tooLong || !!missing || !!mixed
}
el('note').oninput = showNoteHelp

function display(selection = '') {
  docSelect.disabled = busy
  el('refresh').disabled = busy
  el('selection').textContent = selection
  if (connection.documentId) {
    const picked = photos.length ? '已选 ' + photos.length + ' 张，' : ''
    el('report').textContent = connection.label + ' · ' + picked + '还可添加 ' + Math.max(0, connection.limit - photos.length) + ' 张'
  }
  const grid = el('photos')
  grid.textContent = ''
  for (const id of ids) el('count' + id).textContent = countFor(id) + ' 张'
  let position = 0
  photos.forEach((photo, index) => {
    const { src, group } = photo
    if (group !== connection.group) return
    const item = document.createElement('figure')
    const image = new Image()
    image.alt = nameFor(group) + '产品图 ' + (++position)
    image.src = src
    const remove = document.createElement('button')
    remove.textContent = '×'
    remove.setAttribute('aria-label', '移除' + image.alt)
    remove.disabled = busy
    remove.onclick = () => {
      photos.splice(index, 1)
      el('error').textContent = ''
      display()
    }
    const caption = document.createElement('textarea')
    caption.id = 'caption-' + index
    caption.rows = 2
    caption.maxLength = captionLimit
    caption.placeholder = '单张备注（选填）'
    caption.setAttribute('aria-label', image.alt + ' 备注')
    caption.value = photo.caption ?? ''
    caption.disabled = busy
    const label = document.createElement('label')
    label.htmlFor = caption.id
    label.textContent = '照片 ' + position + ' 备注'
    const counter = document.createElement('small')
    counter.textContent = caption.value.length + '/' + captionLimit
    label.append(counter)
    caption.oninput = () => {
      if (caption.value) photo.caption = caption.value
      else delete photo.caption
      counter.textContent = caption.value.length + '/' + captionLimit
    }
    item.append(image, remove, label, caption)
    grid.append(item)
  })
  el('shoot').disabled = el('choose').disabled = busy || photos.length >= connection.limit
  for (const radio of groups) radio.disabled = busy
  el('note').disabled = busy || (!limitFor(connection.group) && !el('note').value)
  showNoteHelp()
  if (photos.length > connection.limit) el('error').textContent = '请移除多出的 ' + (photos.length - connection.limit) + ' 张照片。'
  el('send').textContent = (countFor(1) && countFor(2) ? '两组一起发送到电脑' : '发送到电脑') + '（' + photos.length + ' / ' + connection.limit + '）'
}

// Canvas also removes location metadata and normalizes camera/album formats before transmission.
async function resize(file) {
  const src = URL.createObjectURL(file)
  try {
    const image = new Image()
    image.src = src
    await image.decode()
    const ratio = Math.min(1, 1280 / Math.max(image.naturalWidth, image.naturalHeight))
    const canvas = document.createElement('canvas')
    const width = canvas.width = Math.max(1, Math.round(image.naturalWidth * ratio))
    const height = canvas.height = Math.max(1, Math.round(image.naturalHeight * ratio))
    const ctx = canvas.getContext('2d')
    ctx.fillStyle = 'white'
    ctx.fillRect(0, 0, width, height)
    ctx.drawImage(image, 0, 0, width, height)
    for (const quality of [0.9, 0.78, 0.6, 0.45]) {
      const jpeg = canvas.toDataURL('image/jpeg', quality)
      if (jpeg.startsWith('data:image/jpeg;base64,') && jpeg.length <= 1024 * 1024) return { src: jpeg, width, height }
    }
    throw new Error()
  } finally {
    URL.revokeObjectURL(src)
  }
}

el('shoot').onclick = () => el('camera').click()
el('choose').onclick = () => el('album').click()
el('camera').onchange = el('album').onchange = async event => {
  const files = Array.from(event.target.files)
  event.target.value = ''
  if (!files.length || busy) return
  busy = true
  display()
  el('send').textContent = '正在处理照片…'
  el('error').textContent = ''
  const group = connection.group
  const before = photos.length
  let failed = 0
  for (const file of files) {
    // Only successfully decoded photos use a slot. Never replace earlier picks.
    if (photos.length >= connection.limit) break
    try { photos.push({ ...await resize(file), group }) }
    catch { failed++ }
  }
  const added = photos.length - before
  const excess = files.length - added - failed
  const feedback = []
  if (added && (excess || failed)) feedback.push('已加入' + nameFor(group) + ' ' + added + ' 张。')
  if (excess) feedback.push('超出 ' + excess + ' 张，未加入。')
  if (failed) feedback.push(failed + ' 张无法读取，请改用 JPG 或 PNG 图片。')
  busy = false
  display(feedback.join(''))
}

el('send').onclick = async () => {
  if (busy || el('send').disabled) return
  busy = true
  el('again').hidden = true
  display()
  el('send').textContent = '正在发送，等待电脑接收…'
  el('error').textContent = ''
  try {
    notes[connection.group] = el('note').value
    const group = photos[0].group
    const data = connection.noteLimits
      ? { notes: { 1: notes[1].trim(), 2: notes[2].trim() } }
      : { group, note: notes[group].trim() }
    const next = await post('/send', { photos, ...data, continuous: true, documentId: connection.documentId }, connection.ticket)
    el('message').textContent = ids.filter(countFor).map(id =>
      nameFor(id) + '已发送 ' + countFor(id) + ' 张产品图'
        + (notes[id].trim() || photos.some(p => p.group === id && p.caption?.trim()) ? '和备注' : '')
    ).join('，') + '。请回电脑核对并保存。'
    notes[1] = notes[2] = ''
    el('note').value = ''
    photos.length = 0
    el('photos').textContent = ''
    el('capture').hidden = true
    el('destination').hidden = true
    el('done').hidden = false
    el('notice').textContent = ''
    el('again').hidden = next.limit === 0
    el('again').textContent = next.ticket ? '继续拍照' : '重新连接电脑'
    if (next.limit === 0) el('message').textContent += '本单照片已满。'
    else if (next.ticket) el('message').textContent += '还可发送 ' + next.limit + ' 张。'
    if (connection.documents && next.ticket) {
      el('message').textContent = connection.label + '。' + el('message').textContent
      el('again').textContent = '原文档继续拍照'
      el('again').className = 'primary'
      el('other').hidden = false
      // On Android/HarmonyOS the system Back key should return to capture.
      if (!history.state?.sent) {
        try { history.pushState({ sent: true }, '') } catch { /* buttons still work */ }
      }
    }
    busy = false
    connection = next.ticket ? { ...connection, ...next } : undefined
  } catch (error) {
    el('error').textContent = (networkError(error) ? '未收到电脑确认，请先在电脑查看是否收到照片。' : error.message)
      + '照片和备注已保留，请勿刷新页面。'
    el('again').textContent = '重新连接电脑'
    el('again').className = ''
    el('again').hidden = false
    busy = false
    display()
  }
}

void connect()
