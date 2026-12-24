<script setup>
import PageHelp from '../PageHelp.vue'
import { newSubmissionId } from '../submission'
import { Mail, Send } from '@lucide/vue'
import { reactive, ref } from 'vue'

defineProps({ active: { type: Boolean, default: true } })

const fields = [
  ['name', '联系人', 'text', 80, true], ['email', '电子邮箱', 'email', 254, true],
  ['phone', '联系电话', 'tel', 32, false], ['organization', '单位或部门', 'text', 120, false],
  ['subject', '主题', 'text', 120, true],
]
const initial = Object.fromEntries([...fields.map(([key]) => [key, '']), ['message', '']])
const form = reactive({ ...initial })
const errors = ref({})
const pending = ref(false)
const receipt = ref(null)
const problem = ref('')
let attempt = null
defineExpose({ hasUnsavedChanges: () => Object.values(form).some(Boolean) })

async function submit() {
  if (pending.value) return
  pending.value = true
  errors.value = {}
  problem.value = ''
  receipt.value = null
  try {
    const token = await fetch('/api/csrf/', { cache: 'no-store' })
    if (!token.ok) throw new Error()
    const body = JSON.stringify(form)
    if (attempt?.body !== body) attempt = { body, key: newSubmissionId() }
    const response = await fetch('/api/contact-submissions/', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json', 'X-CSRFToken': (await token.json()).csrfToken,
        'Idempotency-Key': attempt.key,
      },
      body,
    })
    if (response.status === 422) {
      errors.value = (await response.json()).errors
      return
    }
    if (response.status === 429) {
      problem.value = '提交过于频繁，请稍后重试。'
      return
    }
    if (!response.ok) throw new Error()
    receipt.value = (await response.json()).id
    attempt = null
    Object.assign(form, initial)
  } catch {
    problem.value = '提交失败，请稍后重试。'
  } finally {
    pending.value = false
  }
}
</script>

<template>
  <section class="surface contact">
    <div class="section-heading"><h1><Mail :size="19" />联系财务支持</h1></div>
    <PageHelp :active="active" title="联系财务支持" :steps="['填写联系人、邮箱、主题及详细说明。可补充联系电话和单位或部门。','核对内容后提交，系统自动生成记录编号。看到编号即表示已收到。']" :anchors="['#email', '#message']" />
    <form class="contact-form" @submit.prevent="submit">
      <div v-for="[key, label, type, max, required] in fields" :key="key" :class="{ wide: key === 'subject' }">
        <label :for="key">{{ label }} <small v-if="!required">选填</small></label>
        <input :id="key" v-model="form[key]" :type="type" :maxlength="max" :required="required"
               :disabled="pending"
               :aria-invalid="Boolean(errors[key])" :aria-describedby="errors[key] ? key + '-error' : undefined">
        <span v-if="errors[key]" :id="key + '-error'" class="field-error">{{ errors[key].join(' ') }}</span>
      </div>
      <div class="wide">
        <label for="message">详细说明</label>
        <textarea id="message" v-model="form.message" rows="6" maxlength="3000" required
                  :disabled="pending"
                  :aria-invalid="Boolean(errors.message)" :aria-describedby="errors.message ? 'message-error' : undefined"></textarea>
        <span v-if="errors.message" id="message-error" class="field-error">{{ errors.message.join(' ') }}</span>
      </div>
      <div class="wide form-actions">
        <button class="button primary" :disabled="pending"><Send :size="16" />{{ pending ? '提交中…' : '提交表单' }}</button>
        <p v-if="receipt" role="status">已提交，记录编号 #{{ receipt }}。</p>
        <p v-if="problem" class="field-error" role="alert">{{ problem }}</p>
      </div>
    </form>
  </section>
</template>
