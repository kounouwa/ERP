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
    if (response.status === 401) window.dispatchEvent(new Event('erp-session-expired'))
    throw new Error([json.error || '服务暂时不可用，请稍后重试。', fields].filter(Boolean).join(' '))
  }
  return json
}
