/**
 * 前端共享常量与小工具（V1.2 抽出，供 ProfileDetail / SettingsPanel 复用）。
 */

/** 可选 emoji 头像（伴侣与用户共用一套，零外链）。 */
export const AVATARS = [
  '🙂', '🌿', '🌸', '🌙', '🍃', '✨', '🍊', '☕',
  '🧸', '🌊', '📖', '🎧', '🕊️', '🥂', '🐻', '🍡',
]

/** 性别单选枚举（与后端 GENDER_OPTIONS 一致）。 */
export const GENDERS = ['女', '男', '保密']

/** 关系标签（可多选，与后端 RELATION_OPTIONS 一致）。 */
export const RELATIONS = ['情侣', '朋友', '同学', '同事', '邻居', '其他']

/**
 * 由生日（YYYY-MM-DD）推导周岁；空 / 非法 / 未来日期返回 null。
 * 仅用于表单的即时展示，保存后以服务端返回的 age 为准。
 */
export function calcAge(birthday, today = new Date()) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec((birthday || '').trim())
  if (!match) return null
  const [, y, m, d] = match.map(Number)
  const born = new Date(y, m - 1, d)
  if (born.getFullYear() !== y || born.getMonth() !== m - 1 || born.getDate() !== d) return null
  let age = today.getFullYear() - y
  if (today.getMonth() + 1 < m || (today.getMonth() + 1 === m && today.getDate() < d)) age -= 1
  return age >= 0 ? age : null
}

/** 今天（本机）的 YYYY-MM-DD，用作生日选择器的 max。 */
export function todayStr() {
  const now = new Date()
  const mm = String(now.getMonth() + 1).padStart(2, '0')
  const dd = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${mm}-${dd}`
}
