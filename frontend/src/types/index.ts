// 过程步骤（嵌入在assistant消息内）
export interface ProcessStep {
  content: string
}

// 聊天消息类型
export interface ChatMessage {
  role: 'user' | 'assistant' | 'system' | 'tool'
  content: string
  toolCalls?: ToolCall[]
  steps?: ProcessStep[]        // 过程步骤（工具调用、系统消息等），嵌入在当前消息内
  isProcessStep?: boolean      // 兼容旧数据，新逻辑不再使用
}

export interface ToolCall {
  name: string
  arguments: string
}

// 任务设置
export interface TaskSettings {
  numPages: string
  convertType: string
  template: string
}

// Token统计
export interface AgentTokenStats {
  agent_name: string
  model: string
  prompt: number
  completion: number
  total: number
}

export interface TokenStats {
  agents: AgentTokenStats[]
  total_prompt: number
  total_completion: number
  total_all: number
}

// WebSocket消息类型
export interface WSMessage {
  type: 'message' | 'log' | 'preview' | 'completed' | 'error' | 'status' | 'queue_update' | 'queue_started'
  role?: string
  content?: string
  tool_calls?: ToolCall[]
  file?: string
  message?: string
  // 预览相关
  pages?: Array<{ page: number; filename: string }>
  // 排队相关
  position?: number
  queue_status?: {
    active_count: number
    max_concurrent: number
    queue_length: number
    available_slots: number
  }
}

// 幻灯片预览数据
export interface SlidePreview {
  number: number
  content: string
  type: 'html' | 'image' | 'svg'
  mode?: string
}

// API响应类型
export interface GenerateResponse {
  task_id: string
  status: string
  message: string
  queue_position?: number
  node_id?: string  // 创建该任务的节点ID，用于WS亲和性路由
}

export interface TaskStatusResponse {
  task_id: string
  status: string
  page_count?: number
  pptx_path?: string | null
  error?: string | null
  node_id?: string  // 节点ID，用于WS亲和性路由
  file_url?: string | null
  svg_urls?: Array<{page: number; filename: string; url: string}> | null
  queue_position?: number
}

export interface TemplateInfo {
  key: string
  name: string
  public?: boolean
}

export interface TemplateListResponse {
  templates: TemplateInfo[]
}

export interface UserHistoryItem {
  task_id: string
  prompt: string
  status: string
  created_at: number
  completed_at?: number
  page_count: number
  model: string
  file_url?: string | null
  svg_urls?: Array<{page: number; filename: string; url: string}> | null
  error?: string | null
  queue_position?: number
}

export interface UserHistoryResponse {
  login_name: string
  total: number
  limit: number
  offset: number
  tasks: UserHistoryItem[]
}

// ─── 预约相关类型 ────────────────────────────────────────

export interface ReservationResponse {
  id: number
  task_id: string
  slot_date: string
  status: string
  queue_position: number
  message: string
  created_at: number
  login_name?: string
  user_name?: string
  prompt?: string
  model?: string
}

export interface SlotInfoResponse {
  used: number
  available: number
  max: number
  message?: string
}
