import axios from 'axios'
import type { GenerateResponse, TaskStatusResponse, TemplateListResponse, UserHistoryResponse, ReservationResponse, SlotInfoResponse } from '@/types'

const api = axios.create({
  baseURL: '/ppt_agent/api',
  timeout: 30000,
})

// 请求拦截器
api.interceptors.request.use(
  (config) => {
    return config
  },
  (error) => {
    return Promise.reject(error)
  }
)

// 响应拦截器
api.interceptors.response.use(
  (response) => {
    return response.data
  },
  (error) => {
    console.error('API Error:', error)
    return Promise.reject(error)
  }
)

/**
 * 构建带模型参数的查询字符串
 */
function buildModelQuery(model: string = 'GLM-5.1'): string {
  return `?model=${encodeURIComponent(model)}`
}

/**
 * 获取模板列表，根据用户登录名返回有权限的模板
 */
export async function getTemplates(loginName?: string): Promise<TemplateListResponse> {
  const params = loginName ? `?login_name=${encodeURIComponent(loginName)}` : ''
  return api.get(`/templates${params}`)
}

/**
 * 启动PPT生成任务
 */
export async function startGeneration(data: FormData, _loginName?: string, model?: string): Promise<GenerateResponse> {
  const backendFormData = new FormData()
  
  const instruction = data.get('instruction') as string
  const numPages = data.get('num_pages') as string
  const template = data.get('template') as string
  const files = data.getAll('files') as File[]
  const userName = data.get('userName') as string
  const loginName = data.get('loginName') as string
  const linkedOrgName = data.get('linkedOrgName') as string
   
  backendFormData.append('prompt', instruction || '请根据上传的附件制作PPT')
  backendFormData.append('page_count', numPages || 'auto')
  backendFormData.append('template', template || 'ai')
  backendFormData.append('user_name', userName || 'shanghai')
  backendFormData.append('login_name', loginName || 'shanghai')
  backendFormData.append('linked_org_name', linkedOrgName || 'shanghai')
  
  files.forEach((file) => {
    backendFormData.append('files', file)
  })
  
  const modelParam = model ? buildModelQuery(model) : ''
  
  const response: any = await api.post(`/tasks${modelParam}`, backendFormData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
    timeout: 600000,
  })
  
  return {
    task_id: response.task_id,
    status: response.status,
    message: response.message || 'Task created successfully',
    queue_position: response.queue_position
  }
}

/**
 * 查询任务状态
 */
export async function getTaskStatus(taskId: string): Promise<TaskStatusResponse> {
  const response: any = await api.get(`/tasks/${taskId}`)
  
  return {
    task_id: response.task_id,
    status: response.status,
    page_count: response.page_count || 0,
    pptx_path: response.pptx_path,
    error: response.error,
    file_url: response.file_url || null,
    svg_urls: response.svg_urls || null,
    queue_position: response.queue_position,
  }
}

/**
 * 获取下载URL
 */
export function getDownloadUrl(taskId: string, model: string = 'GLM-5.1'): string {
  return `/ppt_agent/api/tasks/${taskId}/download${buildModelQuery(model)}`
}

/**
 * 执行下载（URL应已包含模型后缀）
 */
export async function downloadFile(url: string): Promise<Response> {
  console.log(`Downloading from: ${url}`)
  return fetch(url)
}

/**
 * 加密文件
 */
export async function encryptFile(file: Blob, filename: string, guwpToken: string): Promise<Response> {
  const formData = new FormData()
  formData.append('file', file, filename)
  formData.append('guwp_token', guwpToken)
  return fetch('/ppt_agent/api/encryption/encrypt', {
    method: 'POST',
    body: formData,
  })
}

/**
 * 创建WebSocket连接
 */
export function createWebSocket(taskId: string, model: string = 'GLM-5.1'): WebSocket {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const wsUrl = `${protocol}//${window.location.host}/ppt_agent/api/ws/${taskId}${buildModelQuery(model)}`
  return new WebSocket(wsUrl)
}

/**
 * 创建队列WebSocket连接
 */
export function createQueueWebSocket(taskId: string, model: string = 'GLM-5.1'): WebSocket {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const wsUrl = `${protocol}//${window.location.host}/ppt_agent/api/ws/queue/${taskId}${buildModelQuery(model)}`
  return new WebSocket(wsUrl)
}

/**
 * 取消排队
 */
export async function cancelQueue(taskId: string, model: string = 'GLM-5.1'): Promise<{ success: boolean; message: string }> {
  return api.post(`/tasks/queue/cancel/${taskId}${buildModelQuery(model)}`)
}

/**
 * 取消/删除任务
 * action=cancel（默认）: 仅取消生成，标记为 cancelled，保留数据
 * action=delete: 从数据库 + MinIO 彻底清理
 */
export async function cancelTask(taskId: string, model: string = 'GLM-5.1'): Promise<{ detail: string }> {
  return api.delete(`/tasks/${taskId}${buildModelQuery(model)}&action=cancel`)
}

/**
 * 从个人空间彻底删除任务（硬删除：清理 DB + MinIO + 本地文件）
 */
export async function hardDeleteTask(taskId: string, model: string = 'GLM-5.1'): Promise<{ detail: string }> {
  return api.delete(`/tasks/${taskId}${buildModelQuery(model)}&action=delete`)
}

/**
 * 获取用户历史作品
 */
export async function getUserHistory(loginName: string, limit: number = 50, offset: number = 0): Promise<UserHistoryResponse> {
  return api.get(`/tasks/user/${loginName}?limit=${limit}&offset=${offset}`)
}

/**
 * 获取用户当前运行中的任务数
 */
export async function getRunningCount(loginName: string): Promise<{ count: number }> {
  return api.get(`/tasks/user/${loginName}/running-count`)
}


/**
 * 获取用户当月 completed 任务数
 */
export async function getMonthlyCompletedCount(loginName: string): Promise<{ used: number; remaining: number; limit: number; login_name: string; user_name: string;linked_org_name: string }> {
  return api.get(`/tasks/user/${loginName}/monthly-completed`)
}

// ─── 预约相关 API ──────────────────────────────────────

/**
 * 创建预约
 */
export async function createReservation(data: FormData): Promise<ReservationResponse> {
  return api.post('/reservations', data, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 60000,
  })
}

/**
 * 查询用户的预约列表
 */
export async function getUserReservations(
  loginName: string,
  limit: number = 50,
  offset: number = 0
): Promise<ReservationResponse[]> {
  const params = `?login_name=${encodeURIComponent(loginName)}&limit=${limit}&offset=${offset}`
  return api.get(`/reservations${params}`)
}

/**
 * 查询某天预约名额信息
 */
export async function getSlotInfo(slotDate: string): Promise<SlotInfoResponse> {
  return api.get(`/reservations/slot-info?slot_date=${encodeURIComponent(slotDate)}`)
}

/**
 * 取消预约
 */
export async function cancelReservation(
  taskId: string,
  loginName?: string
): Promise<{ success: boolean; message: string }> {
  const params = loginName ? `?login_name=${encodeURIComponent(loginName)}` : ''
  return api.delete(`/reservations/${taskId}${params}`)
}

export default api