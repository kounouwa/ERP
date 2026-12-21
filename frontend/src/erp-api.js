export async function api(path, data) {
  const options = { credentials: 'same-origin' }
  if (data !== undefined) {
    const csrf = await fetch('/api/csrf/', options)
    if (!csrf.ok) throw new Error('无法获取安全令牌，请重试。')
    const { csrfToken } = await csrf.json()
    Object.assign(options, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
      body: JSON.stringify(data),
    })
  }
  const response = await fetch('/api/erp/' + path, options)
  const json = await response.json().catch(() => ({}))
  if (!response.ok) {
    const fields = Object.values(json.fields || {}).flat().join(' ')
    throw apiFailure(response, path, [json.error || '服务暂时不可用，请稍后重试。', fields].filter(Boolean).join(' '))
  }
  return json
}

export async function downloadApi(path, filename) {
  const response = await fetch('/api/erp/' + path, { credentials: 'same-origin' })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw apiFailure(response, path, body.error || '导出失败，请稍后重试。')
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function apiFailure(response, path, message) {
  if (path !== 'session/' && path !== 'logout/' && [401, 403].includes(response.status)) {
    window.dispatchEvent(new Event('erp-access-changed'))
  }
  return Object.assign(new Error(message), { status: response.status })
}
