import axios from 'axios'

// 开发环境走 Vite /api 代理（5173 -> 8000）；生产环境由 8000 自身托管，同源
const baseURL = import.meta.env.VITE_API_BASE_URL || '/api/v1'

const http = axios.create({
  baseURL,
  timeout: 10000,
  headers: { 'Content-Type': 'application/json' },
})

http.interceptors.response.use(
  (response) => response.data,
  (error) => Promise.reject(error),
)

/** GET /api/v1/status —— M0 冒烟基准接口 */
export function fetchStatus() {
  return http.get('/status')
}

export default http
