import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { ChatMessage, TaskSettings, SlidePreview } from '@/types'
import { startGeneration, createWebSocket, createQueueWebSocket, getTemplates, cancelQueue as cancelQueueApi, cancelTask as cancelTaskApi, getDownloadUrl } from '@/api/presentation'
import { ElMessage } from 'element-plus'
import queueIcon from '@/assets/queue.png'
import cancelIcon from '@/assets/cancel.png'
import { da } from 'element-plus/es/locale/index.mjs'

const RUNNING_TASK_KEY = 'pptagent_running_task'
const QUEUE_TASK_KEY = 'pptagent_queue_task'

// 判断是否正在生成中（包括页面刷新后尚未恢复的任务）
const PENDING_RESUME_KEY = 'pptagent_pending_resume'

export const useChatStore = defineStore('chat', () => {


  const userName = ref<string>('') 
  const loginName = ref<string>('') 
  const linkedOrgName = ref<string>('') 

  // State
  const messages = ref<ChatMessage[]>([])
  const isGenerating = ref(false)
  const runningTaskIds = ref<string[]>([])
  // 每个任务对应的模型（taskId → model）
  const runningTaskModels = ref<Record<string, string>>({})
  const pendingResume = ref(false)
  const pendingTaskCount = ref(0)
  const taskId = ref<string | null>(null)
  const downloadUrl = ref<string | null>(null)
  // 模板列表（服务端已按用户权限过滤）
  const templates = ref<any[]>([])
  const ws = ref<WebSocket | null>(null)
  const slidePreviews = ref<SlidePreview[]>([])
  // 用于传递 isGenerating 状态给组件
  const isGeneratingRef = isGenerating
  // 当前选中的模型（使用变量存储，每个窗口独立）
  const currentModel = ref<string>('')

  const numPages = ref<string>('')
  
  // SVG 生成状态
  const svgStatus = ref<{
    status: string
    estimated_time: string | null
    timestamp: string
  } | null>(null)

    // 任务完成去重标记，防止后端发送completed/task_ended/status多条消息时重复弹窗和追加内容
  const hasCompleted = ref(false)


  // 排队相关状态
  const userId = ref<string | null>(null)
  const isInQueue = ref(false)
  const queuePosition = ref<number | null>(null)
  const queueWs = ref<WebSocket | null>(null)
  
  
  // 获取用户标识（使用 loginName）
  function getUserId(): string {
    return loginName.value || 'shanghai'
  }

  // 初始化用户标识
  function initUserId() {
    userId.value = getUserId()
  }

  // Actions
  async function loadTemplates() {
    try {
      const response = await getTemplates(loginName.value || '')
      templates.value = response.templates
    } catch (error) {
      console.error('Failed to load templates:', error)
      templates.value = []
    }
  }

  async function sendMessage(
    instruction: string,
    files: File[],
    settings: TaskSettings,
    useTemplate: boolean,
    model: string = 'GLM-5.1'
  ) {
    if (!instruction.trim() && files.length === 0 && !useTemplate) {
      ElMessage.warning('请输入指令或上传文件')
      return
    }

    // 确保用户ID已初始化
    if (!userId.value) {
      initUserId()
    }

    isGenerating.value = true
    downloadUrl.value = null
    // 新任务开始，重置完成去重标记
    hasCompleted.value = false
    queuePosition.value = null
    slidePreviews.value = []
    // 清理持久化的运行中任务标记
    clearRunningTask()

    // 添加用户消息
    const userContent = instruction || '请根据上传的附件制作PPT'
    messages.value.push({
      role: 'user',
      content: userContent,
    })

    // 添加助手占位消息（所有assistant内容合并到此消息中）
    messages.value.push({
      role: 'assistant',
      content: '',
      steps: [],
    })

    // 限制消息缓存最多50条，防止内存溢出
    if (messages.value.length > 50) {
      messages.value = messages.value.slice(-50)
    }

    // 【重要】在开始新任务前,先清理所有旧状态
    if (ws.value) {
      ws.value.close()
      ws.value = null
    }
    if (queueWs.value) {
      queueWs.value.close()
      queueWs.value = null
    }
    taskId.value = null
    // 注意:这里不要重置isGenerating,因为它已经在第84行设置为true
    // isGenerating.value = false  // 删除这行,否则取消按钮不会显示
    isInQueue.value = false
    queuePosition.value = null

    try {
      // 准备FormData
      const formData = new FormData()
      formData.append('instruction', instruction || '请根据上传的附件制作PPT')
      formData.append('num_pages', settings.numPages)
      formData.append('convert_type', settings.convertType)
      formData.append('template', settings.template)
      formData.append('userName',userName.value || 'shanghai')
      formData.append('loginName',loginName.value || 'shanghai')
      formData.append('linkedOrgName',linkedOrgName.value || 'shanghai')

      files.forEach((file) => {
        formData.append('files', file)
      })
      // 启动生成任务，传递userId和model
      const response = await startGeneration(formData, userId.value || undefined, model)

      // 检查是否是友好提示（task_id为空但有message）
      if (!response.task_id && response.message) {
        // 这不是真正的任务，只是友好提示
        isGenerating.value = false
        isInQueue.value = false
        
        // 显示友好提示
        ElMessage.info(response.message)
        
        // 更新最后一条消息
        const lastMessage = messages.value[messages.value.length - 1]
        if (lastMessage && lastMessage.content === '') {
          lastMessage.content = response.message
        }
        return
      }

      // 后端返回的状态：pending（排队）, running（执行中）, completed（完成）, failed（失败）
      // queue_position > 0 表示在排队
      if (response.status === 'pending' || (response.queue_position && response.queue_position > 0)) {
        // 进入排队状态
        isInQueue.value = true
        queuePosition.value = response.queue_position ?? null
        taskId.value = response.task_id

        // 持久化排队状态（支持断线恢复）
        saveQueueTask(response.task_id, model)

        // 更新占位消息
        const lastMessage = messages.value[messages.value.length - 1]
        if (lastMessage && lastMessage.content === '') {
          lastMessage.content = `<img src="${queueIcon}" style="width:18px;height:18px;vertical-align:middle;margin-right:4px;"> 正在排队等待，当前位置：第${response.queue_position}位`
        }

        // 建立队列WebSocket连接
        connectQueueWebSocket(response.task_id)
      } else if (response.status === 'running') {
        // 直接开始执行
        isInQueue.value = false
        queuePosition.value = null
        taskId.value = response.task_id
        saveRunningTask(response.task_id, model)

        // 建立WebSocket连接
        connectWebSocket(response.task_id)
      } else if (response.status === 'failed') {
        // 后端返回失败（配置未加载、文件格式不支持等）
        isGenerating.value = false
        isInQueue.value = false
        ElMessage.error(response.message || '任务启动失败')

        // 更新最后一条消息
        const lastMessage = messages.value[messages.value.length - 1]
        if (lastMessage && lastMessage.content === '') {
          lastMessage.content = `<img src="${cancelIcon}" style="width:18px;height:18px;vertical-align:middle;margin-right:4px;"> ${response.message || '任务启动失败'}`
        }
      }
    } catch (error: any) {
      console.error('Failed to start generation:', error)
      const errorMsg = error.response?.data?.detail || error.response?.data?.message || error.message || '启动生成任务失败'
      
      // 【重要】清理状态：关闭旧的WebSocket连接
      const oldWs = ws.value as WebSocket | null
      if (oldWs) {
        oldWs.close()
      }
      ws.value = null
      
      const oldQueueWs = queueWs.value as WebSocket | null
      if (oldQueueWs) {
        oldQueueWs.close()
      }
      queueWs.value = null
      
      taskId.value = null
      
      // 更新最后一条消息
      if (messages.value.length > 0) {
        const lastMessage = messages.value[messages.value.length - 1]
        if (lastMessage && lastMessage.content === '') {
          lastMessage.content = `❌ ${errorMsg}`
        }
      }
      
      ElMessage.error(errorMsg)
      
      isGenerating.value = false
      isInQueue.value = false
    }
  }

  function connectQueueWebSocket(uid: string, isResume = false) {
    // 关闭旧连接
    if (queueWs.value) {
      queueWs.value.close()
    }

    const websocket = createQueueWebSocket(uid, currentModel.value)
    queueWs.value = websocket

    let queuePingInterval: ReturnType<typeof setInterval> | null = null

    websocket.onopen = () => {
      console.log('Queue WebSocket connected')
      // 重置重连计数
      resetQueueReconnect()
      // 启动客户端心跳：每 20s 发一次 ping
      queuePingInterval = setInterval(() => {
        if (websocket.readyState === WebSocket.OPEN) {
          websocket.send(JSON.stringify({ type: 'ping' }))
        }
      }, 20000)
      
      if (isResume) {
        // 重连 -> 请求恢复排队状态
        websocket.send(JSON.stringify({ action: 'resume' }))
      }
    }

    websocket.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        handleQueueWebSocketMessage(data)
      } catch (error) {
        console.error('Failed to parse queue WebSocket message:', error)
      }
    }

    websocket.onerror = (error) => {
      console.error('Queue WebSocket error:', error)
    }

    websocket.onclose = (event) => {
      console.log('Queue WebSocket closed:', event.code, event.reason)
      // 清除心跳
      if (queuePingInterval) {
        clearInterval(queuePingInterval)
        queuePingInterval = null
      }
      // 排队中且非正常关闭 -> 自动重连
      if (isInQueue.value && uid) {
        console.log('Queue WebSocket disconnected, starting auto-reconnect...')
        scheduleQueueReconnect(uid)
      }
    }
  }

  function handleQueueWebSocketMessage(data: any) {
    console.log('📨 Queue WebSocket message received:', data)

    // 处理后端的心跳 ping，回复 pong
    if (data.type === 'ping') {
      console.log('💓 Queue heartbeat ping received, sending pong')
      if (queueWs.value && queueWs.value.readyState === WebSocket.OPEN) {
        queueWs.value.send(JSON.stringify({ type: 'pong' }))
      }
      return
    }

    switch (data.type) {
      case 'queue_update':
        // 更新排队位置
        queuePosition.value = data.position
        // 更新消息内容
        const lastMessage = messages.value[messages.value.length - 1]
        if (lastMessage && lastMessage.content.includes('正在排队等待')) {
          lastMessage.content = `<img src="${queueIcon}" style="width:18px;height:18px;vertical-align:middle;margin-right:4px;"> 正在排队等待，当前位置：第${data.position}位`
        }
        break

      case 'queue_started':
        // 轮到用户，开始执行
        isInQueue.value = false
        queuePosition.value = null
        taskId.value = data.task_id

        // 清理排队持久化状态
        clearQueueTask()

        // 关闭队列WebSocket
        if (queueWs.value) {
          queueWs.value.close()
          queueWs.value = null
        }

        // 更新消息
        const msg = messages.value[messages.value.length - 1]
        if (msg && msg.content.includes('正在排队等待')) {
          // msg.content = '🎉 轮到您了，正在启动生成任务...'
          msg.content = ''
          ElMessage.info('🎉 轮到您了，正在启动生成任务...')
        }

        // 建立任务WebSocket连接
        connectWebSocket(data.task_id)
        break

      case 'queue_cancelled':
        // 排队被取消
        isInQueue.value = false
        queuePosition.value = null
        isGenerating.value = false

        // 清理排队持久化状态
        clearQueueTask()

        // 关闭队列WebSocket
        if (queueWs.value) {
          queueWs.value.close()
          queueWs.value = null
        }

        ElMessage.info(data.reason || '排队已取消')

        // 更新消息
        const lastMsg = messages.value[messages.value.length - 1]
        if (lastMsg && lastMsg.content.includes('正在排队等待')) {
          lastMsg.content = `<img src="${cancelIcon}" style="width:18px;height:18px;vertical-align:middle;margin-right:4px;"> 排队已取消`
        }
        break
    }
  }

    function connectWebSocket(newTaskId: string, isResume = false) {
    // 关闭旧连接
    if (ws.value) {
      ws.value.close()
    }

    const websocket = createWebSocket(newTaskId, currentModel.value)
    ws.value = websocket

    let pingInterval: ReturnType<typeof setInterval> | null = null

    websocket.onopen = () => {
      console.log('WebSocket connected')
      // 连接成功后重置重连计数
      resetReconnect()
      
      // 启动客户端心跳：每 20s 发一次 ping
      pingInterval = setInterval(() => {
        if (websocket.readyState === WebSocket.OPEN) {
          websocket.send(JSON.stringify({ type: 'ping' }))
        }
      }, 20000)
      
      if (isResume) {
        // 重连 -> 请求恢复历史消息
        websocket.send(JSON.stringify({ action: 'resume' }))
      } else {
        // 首次连接 -> 请求历史日志
        websocket.send(JSON.stringify({ action: 'get_log' }))
        websocket.send(JSON.stringify({ action: 'get_status' }))
      }
    }

    websocket.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        handleWebSocketMessage(data)
      } catch (error) {
        console.error('Failed to parse WebSocket message:', error)
      }
    }

    websocket.onerror = (error) => {
      console.error('WebSocket error:', error)
      ElMessage.error('WebSocket连接错误')
    }

    websocket.onclose = (event) => {
      console.log('WebSocket closed:', event.code, event.reason)
      // 清除心跳
      if (pingInterval) {
        clearInterval(pingInterval)
        pingInterval = null
      }
      // 断开不取消任务，保留 isGenerating 状态，启动自动重连
      if (isGenerating.value && taskId.value) {
        console.log('WebSocket disconnected, will retry in 3s...')
        scheduleReconnect(taskId.value)
      }
    }
  }

  // ========== 断点续连辅助函数 ==========

  // 持久化运行中任务到 localStorage（跨标签页关闭）
  function saveRunningTask(tid: string, model: string) {
    // 同时保存到内存数组和 localStorage
    if (!runningTaskIds.value.includes(tid)) {
      runningTaskIds.value.push(tid)
    }
    runningTaskModels.value[tid] = model
    pendingTaskCount.value = runningTaskIds.value.length
    pendingResume.value = runningTaskIds.value.length > 0
    localStorage.setItem(RUNNING_TASK_KEY, JSON.stringify({
      tasks: runningTaskIds.value.map(id => ({
        taskId: id,
        model: runningTaskModels.value[id] || currentModel.value,
        timestamp: Date.now()
      }))
    }))
  }

  // 清理持久化的运行中任务（可指定清理某个任务，留空则清空所有）
  function clearRunningTask(tid?: string) {
    if (tid) {
      delete runningTaskModels.value[tid]
      runningTaskIds.value = runningTaskIds.value.filter(id => id !== tid)
      pendingTaskCount.value = runningTaskIds.value.length
      pendingResume.value = runningTaskIds.value.length > 0
      if (runningTaskIds.value.length > 0) {
        // 还有其它运行任务，更新 localStorage
        const allTasks = runningTaskIds.value.map(id => ({
          taskId: id,
          model: runningTaskModels.value[id] || currentModel.value,
          timestamp: Date.now()
        }))
        localStorage.setItem(RUNNING_TASK_KEY, JSON.stringify({ tasks: allTasks }))
      } else {
        localStorage.removeItem(RUNNING_TASK_KEY)
      }
    } else {
      runningTaskIds.value = []
      runningTaskModels.value = {}
      pendingTaskCount.value = 0
      pendingResume.value = false
      localStorage.removeItem(RUNNING_TASK_KEY)
    }
  }

  // 设置当前查看的任务（从多任务列表中选中一个）
  function setCurrentTask(tid: string, model: string) {
    taskId.value = tid
    currentModel.value = model
    isGenerating.value = true
    isInQueue.value = false
    queuePosition.value = null
    pendingResume.value = false
    runningTaskModels.value[tid] = model
    if (!runningTaskIds.value.includes(tid)) {
      runningTaskIds.value.push(tid)
    }
    saveRunningTask(tid, model)
    // 连接 WS 恢复任务
    connectWebSocket(tid, true)
  }

  // 检查是否有运行中的任务需要恢复
  async function tryResumeTask(): Promise<boolean> {
    const raw = localStorage.getItem(RUNNING_TASK_KEY)
    if (!raw) return false

    let saved: { tasks: Array<{ taskId: string; model: string; timestamp: number }> }
    try {
      saved = JSON.parse(raw)
    } catch {
      localStorage.removeItem(RUNNING_TASK_KEY)
      return false
    }

    if (!saved.tasks || saved.tasks.length === 0) {
      localStorage.removeItem(RUNNING_TASK_KEY)
      return false
    }

    // 恢复所有有效任务（不再根据时间戳过滤，syncRunningTasks 会同步后端状态）
    runningTaskIds.value = saved.tasks.map(t => t.taskId)
    // 恢复模型映射
    runningTaskModels.value = {}
    for (const t of saved.tasks) {
      runningTaskModels.value[t.taskId] = t.model
    }
    pendingTaskCount.value = saved.tasks.length
    pendingResume.value = true

    // 以第一个任务作为当前任务
    taskId.value = saved.tasks[0].taskId
    currentModel.value = saved.tasks[0].model
    isGenerating.value = true

    console.log(`Found ${saved.tasks.length} running task(s), pending resume:`, saved.tasks[0].taskId)

    return true
  }

  // 用户确认恢复：连接 WS 并发送 resume
  async function confirmResume() {
    if (!taskId.value) {
      ElMessage.warning('没有可恢复的任务')
      return
    }
    console.log('Confirm resume task:', taskId.value)
    pendingResume.value = false
    connectWebSocket(taskId.value, true)
  }

  // 用户取消恢复：取消任务 + 清理状态
  async function cancelResumeTask() {
    if (!taskId.value) {
      clearRunningTask()
      isGenerating.value = false
      return
    }
    console.log('Cancel resume task:', taskId.value)
    try {
      await cancelTaskApi(taskId.value, currentModel.value)
    } catch (e) {
      console.error('Failed to cancel task:', e)
    }
    // 关闭 WS
    if (ws.value) {
      ws.value.close()
      ws.value = null
    }
    if (queueWs.value) {
      queueWs.value.close()
      queueWs.value = null
    }
    // 清理排队持久化状态
    clearQueueTask()
    isGenerating.value = false
    clearRunningTask(taskId.value)
    taskId.value = null
    if (runningTaskIds.value.length > 0) {
      ElMessage.info(`还有 ${runningTaskIds.value.length} 个任务在后台处理`)
    } else {
      ElMessage.success('任务已取消')
    }
  }

  // WebSocket 自动重连
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null
  let reconnectAttempts = 0
  const MAX_RECONNECT_ATTEMPTS = 10

  function scheduleReconnect(tid: string) {
    if (reconnectAttempts >= MAX_RECONNECT_ATTEMPTS) {
      console.log('Max reconnect attempts reached, giving up')
      return
    }
    const delay = Math.min(3000 * Math.pow(1.5, reconnectAttempts), 30000)
    console.log(`Reconnect attempt ${reconnectAttempts + 1}/${MAX_RECONNECT_ATTEMPTS} in ${delay}ms`)
    reconnectTimer = setTimeout(() => {
      reconnectAttempts++
      connectWebSocket(tid, true)
    }, delay)
  }

  // 重连成功后重置计数
  function resetReconnect() {
    reconnectAttempts = 0
    if (reconnectTimer) {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
  }

  // ========== 排队 WS 持久化与自动重连 ==========

  // 持久化排队任务到 localStorage
  function saveQueueTask(tid: string, model: string) {
    localStorage.setItem(QUEUE_TASK_KEY, JSON.stringify({
      taskId: tid,
      model: model,
      timestamp: Date.now()
    }))
  }

  // 清理持久化的排队任务
  function clearQueueTask() {
    localStorage.removeItem(QUEUE_TASK_KEY)
  }

  // 排队 WS 自动重连
  let queueReconnectTimer: ReturnType<typeof setTimeout> | null = null
  let queueReconnectAttempts = 0
  const MAX_QUEUE_RECONNECT_ATTEMPTS = 10

  function scheduleQueueReconnect(tid: string) {
    if (queueReconnectAttempts >= MAX_QUEUE_RECONNECT_ATTEMPTS) {
      console.log('Max queue reconnect attempts reached, giving up')
      clearQueueTask()
      return
    }
    const delay = Math.min(3000 * Math.pow(1.5, queueReconnectAttempts), 30000)
    console.log(`Queue reconnect attempt ${queueReconnectAttempts + 1}/${MAX_QUEUE_RECONNECT_ATTEMPTS} in ${delay}ms`)
    queueReconnectTimer = setTimeout(() => {
      queueReconnectAttempts++
      const stored = localStorage.getItem(QUEUE_TASK_KEY)
      if (!stored) {
        console.log('Queue task removed from storage, stopping reconnect')
        return
      }
      connectQueueWebSocket(tid, true)
    }, delay)
  }

  function resetQueueReconnect() {
    queueReconnectAttempts = 0
    if (queueReconnectTimer) {
      clearTimeout(queueReconnectTimer)
      queueReconnectTimer = null
    }
  }

  // 尝试恢复排队任务（页面刷新后调用）
  function tryResumeQueue(): boolean {
    const raw = localStorage.getItem(QUEUE_TASK_KEY)
    if (!raw) return false

    let saved: { taskId: string; model: string; timestamp: number }
    try {
      saved = JSON.parse(raw)
    } catch {
      clearQueueTask()
      return false
    }

    // 超过 2 小时不再恢复
    if (Date.now() - saved.timestamp > 2 * 60 * 60 * 1000) {
      clearQueueTask()
      return false
    }

    console.log('Found queued task, resuming:', saved.taskId)
    isInQueue.value = true
    taskId.value = saved.taskId
    currentModel.value = saved.model
    isGenerating.value = true
    queuePosition.value = 0

    // 连接排队 WS 并请求恢复状态
    connectQueueWebSocket(saved.taskId, true)
    return true
  }

  // ========== 以上为断点续连辅助函数 ==========

  // 需要过滤的内部工具名（模型推理等，不是真实工具）
  const INTERNAL_TOOLS = new Set(['think', 'thinking', 'thought', 'reflection'])

  // 判断是否为过程型消息（系统消息/含tool_calls的assistant消息/含thinking的content）
  function isProcessMessage(data: any): boolean {
    const role = data.role || ''
    // 系统消息是过程步骤
    if (role === 'system' || role === 'System') {
      return true
    }
    // assistant消息如果有tool_calls（包括thinking等内部工具），是过程步骤
    if (data.tool_calls && data.tool_calls.length > 0) {
      return true
    }
    // 兼容旧后端：content是thinking工具调用序列化的JSON，也算过程步骤
    if ((role === 'assistant' || role === 'Assistant')) {
      const content = (data.content || '').trim()
      if (content && isThinkingJsonContent(content)) {
        return true
      }
    }
    return false
  }

  // 检测content是否为thinking工具调用序列化的JSON
  function isThinkingJsonContent(content: string): boolean {
    if (!content.startsWith('{') && !content.startsWith('[')) return false
    try {
      const parsed = JSON.parse(content)
      // 单个thinking工具调用
      if (parsed.name && INTERNAL_TOOLS.has(parsed.name)) return true
      // 多个工具调用的数组
      if (Array.isArray(parsed) && parsed.some((item: any) => item.name && INTERNAL_TOOLS.has(item.name))) return true
    } catch {
      // 不是JSON，当做普通文本
    }
    return false
  }

  // 过滤掉内部工具调用（think/thinking等）
  function filterRealToolCalls(toolCalls: any[]): any[] {
    if (!toolCalls) return []
    return toolCalls.filter((tc: any) => !INTERNAL_TOOLS.has(tc.name || ''))
  }

  // 检查消息是否应该完全跳过
  function shouldSkipMessage(data: any): boolean {
    const role = data.role || ''
    // 所有tool消息都跳过（工具调用摘要已在assistant消息中显示）
    if (role === 'tool' || role === 'Tool') {
      return true
    }
    // assistant消息：检查是否有任何有效内容
    if ((role === 'assistant' || role === 'Assistant')) {
      const content = (data.content || '').trim()
      // 有tool_calls的情况
      if (data.tool_calls) {
        const realToolCalls = filterRealToolCalls(data.tool_calls)
        const hasThinkingInToolCalls = extractThinkingContent(data.tool_calls).trim().length > 0
        // 没有真实工具、没有文本、也没有thinking内容 → 跳过
        if (realToolCalls.length === 0 && !content && !hasThinkingInToolCalls) {
          return true
        }
      }
      // 没有tool_calls但有content的情况
      // 兼容旧后端：content可能是thinking序列化JSON
      if (!data.tool_calls && content) {
        // content是thinking JSON → 不跳过
        if (isThinkingJsonContent(content)) return false
        // content是普通文本 → 不跳过
        return false
      }
      // 没有tool_calls且没有content → 跳过
      if (!data.tool_calls && !content) {
        return true
      }
    }
    return false
  }

  // 从tool_calls中提取thinking/thought等内部工具的思考内容
  function extractThinkingContent(toolCalls: any[]): string {
    if (!toolCalls) return ''
    const parts: string[] = []
    toolCalls.forEach((tc: any) => {
      if (INTERNAL_TOOLS.has(tc.name || '')) {
        try {
          const args = typeof tc.arguments === 'string' ? JSON.parse(tc.arguments) : tc.arguments
          const thought = args?.thought || args?.thinking || args?.content || ''
          if (thought && thought.trim()) {
            parts.push(thought.trim())
          }
        } catch {
          // JSON解析失败，忽略
        }
      }
    })
    return parts.join('\n')
  }

  // 获取最后一条assistant消息（用于向其追加步骤/内容）
  function getLastAssistantMessage(): ChatMessage | null {
    for (let i = messages.value.length - 1; i >= 0; i--) {
      if (messages.value[i].role === 'assistant') return messages.value[i]
    }
    return null
  }

  function handleWebSocketMessage(data: any) {
    console.log('📨 WebSocket message received:', data)
    console.log('📦 Current messages count:', messages.value.length)

    // 处理后端的心跳 ping，回复 pong
    if (data.type === 'ping') {
      console.log('💓 Heartbeat ping received, sending pong')
      if (ws.value && ws.value.readyState === WebSocket.OPEN) {
        ws.value.send(JSON.stringify({ type: 'pong' }))
      }
      return
    }

    switch (data.type) {
      case 'message': {
        // 跳过纯内部工具消息（think/thinking等）
        if (shouldSkipMessage(data)) {
          break
        }

        const formattedContent = formatMessageContent(data)
        const isProcess = isProcessMessage(data)
        const lastAssistant = getLastAssistantMessage()

        if (isProcess) {
          // 过程型消息：追加到最后一条assistant消息的steps中
          if (lastAssistant) {
            if (!lastAssistant.steps) lastAssistant.steps = []
            lastAssistant.steps.push({ content: formattedContent })
          }
        } else {
          // 非过程型消息（普通assistant回复）
          if (lastAssistant && lastAssistant.content === '') {
            // 更新占位消息的主体内容
            lastAssistant.content = formattedContent
          } else if (lastAssistant) {
            // 已有内容，追加到现有assistant消息
            lastAssistant.content = lastAssistant.content
              ? lastAssistant.content + '\n\n' + formattedContent
              : formattedContent
          } else {
            // 兜底：没有assistant消息时才新增
            messages.value.push({
              role: data.role || 'assistant',
              content: formattedContent,
              toolCalls: data.tool_calls,
              steps: [],
            })
          }
        }
        break
      }

      case 'log': {
        // 处理 Agent 日志 - 作为思考过程显示
        const logContent = data.content || ''
        const isHistory = data.is_history || false
        
        if (logContent) {
          const lastAssistant = getLastAssistantMessage()
          if (lastAssistant) {
            // 追加到 steps 中作为思考过程
            if (!lastAssistant.steps) lastAssistant.steps = []
            lastAssistant.steps.push({ content: logContent })
          } else {
            // 如果没有 assistant 消息，创建一个
            // 但对于历史日志，只在没有消息时才创建
            if (!isHistory || messages.value.length <= 1) {
              messages.value.push({
                role: 'assistant',
                content: '',
                steps: [{ content: logContent }],
              })
            }
          }
        }
        break
      }

      // case 'preview': {
      //   // 处理后端发送的预览数据（PNG 页面列表）
      //   if (data.pages && Array.isArray(data.pages)) {
      //     console.log(' Received preview pages:', data.pages.length,data.pages)
      //     // 后端返回的是PNG Base64数据，需要添加data URI前缀
      //     slidePreviews.value = data.pages.map((page: any) => ({
      //       number: page.page,
      //       content: page.content ? `data:image/png;base64,${page.content}` : '',  // PNG Base64数据
      //       type: 'image',  // 匹配 SlidePreview.vue 的 type === 'image' 判断
      //       mode: 'image',
      //     }))

      case 'preview': {
        // 处理后端发送的预览数据（SVG 页面列表）
        if (data.pages && Array.isArray(data.pages)) {
          console.log('📦 Received preview pages:', data.pages.length)
          // 直接使用后端返回的 pages 数据，content 字段已经是 SVG 内容
          // const newPreview = data.pages.map((page: any) => ({
          //   number: page.page,
          //   content: page.content || '',  // SVG 文件内容
          //   type: 'svg',
          //   mode: 'svg',
          // }))
          // slidePreviews.value.push(...newPreview);
                
          // // 按页码排序
          // slidePreviews.value.sort((a, b) => a.number - b.number)
          // console.log('✅ Slide previews updated:', slidePreviews.value.length,slidePreviews.value)
           // 1. 转换数据并指定类型
          const newPreviews: SlidePreview[] = data.pages .map((page:any) => ({
            number: page.page,
            content: page.content || '', // SVG 文件内容
            type: 'svg',
            mode: 'svg',
          }))

          // 2. 获取当前已有的所有页码，方便后续对比
          const existingNumbers = new Set<number>(
            slidePreviews.value.map((item: SlidePreview) => item.number)
          )

          // 3. 过滤掉已有相同 number 的数据，只保留新的
          const uniqueNewPreviews: SlidePreview[] = newPreviews.filter(
            (item: SlidePreview) => !existingNumbers.has(item.number)
          )

          if (uniqueNewPreviews.length > 0) {
            // 4. 把过滤后的新数据 push 进原数组
            slidePreviews.value.push(...uniqueNewPreviews)

            // 5. 按页码排序（指定排序参数类型）
            slidePreviews.value.sort((a: SlidePreview, b: SlidePreview) => a.number - b.number)

            console.log(
              ' Slide previews updated, new items added:',
              uniqueNewPreviews.length,
              'total:',
              slidePreviews.value.length
            )
          } else {
            console.log(' No new unique previews to add.')
          }
        }
        break
      }

      case 'svg_status': {
        // 处理 SVG 生成状态更新，直接显示给用户
        const status = data.status || ''
        const estimatedTime = data.estimated_time || ''
        
        // 拼接 status 和 estimated_time 显示
        const statusMessage = estimatedTime
          ? `${status} \n\n ${estimatedTime}`
          : status
        
        // 将状态消息添加到聊天中（替换模式）
        const lastAssistant = getLastAssistantMessage()
        if (lastAssistant) {
          lastAssistant.content = statusMessage
        }
        
        console.log('📊 SVG Status update:', statusMessage)
        break
      }

      case 'completed': {
        // 防止与task_ended/status的completed重复处理
        // if (hasCompleted.value) break
        // hasCompleted.value = true
        // 处理完成状态（替换模式，不累加）
        if (data.file) {
          // 优先使用 MinIO 预签名 URL，其次使用后端下载接口
          downloadUrl.value = data.file_url || getDownloadUrl(taskId.value!, currentModel.value)
          const lastAssistant = getLastAssistantMessage()
          // 直接替换为完成消息，不累加
          const messageContent = data.message || '幻灯片生成完成，点击右侧按钮下载文件'
            
          // if (lastAssistant) {
          //   lastAssistant.content = messageContent
          // }
        }
        isGenerating.value = false
        clearRunningTask(taskId.value ?? undefined)
        break
      }

      case 'error': {
        // 处理错误
        ElMessage.error(data.message || '生成过程中发生错误')
        const lastAssistant = getLastAssistantMessage()
        if (lastAssistant && !lastAssistant.content) {
          lastAssistant.content = `${data.message}`
        } else if (lastAssistant) {
          lastAssistant.content = lastAssistant.content
            ? lastAssistant.content + `\n\n${data.message}`
            : `${data.message}`
        }
        isGenerating.value = false
        clearRunningTask(taskId.value ?? undefined)
        break
      }

      case 'status': {
        // 处理任务状态更新
        console.log('📊 Task status update:', data.status)
        
        if (data.status === 'running') {
          // 任务正在运行中
          isInQueue.value = false
          queuePosition.value = null
        } else if (data.status === 'failed') {
          // 任务失败
          ElMessage.error(data.message || '任务执行失败')
          
          const lastAssistant = getLastAssistantMessage()
          if (lastAssistant && !lastAssistant.content) {
            lastAssistant.content = `任务失败: ${data.message || '未知原因'}`
          } else if (lastAssistant) {
            lastAssistant.content = lastAssistant.content
              ? lastAssistant.content + `\n\n任务失败: ${data.message || '未知原因'}`
              : `任务失败: ${data.message || '未知原因'}`
          }
          
          // 关闭WebSocket连接
          if (ws.value) {
            ws.value.close()
            ws.value = null
          }
          if (queueWs.value) {
            queueWs.value.close()
            queueWs.value = null
          }
          
          const endedTaskId = taskId.value
          isGenerating.value = false
          isInQueue.value = false
          taskId.value = null
          clearRunningTask(endedTaskId ?? undefined)
        } else if (data.status === 'completed') {
          // 标记已完成，防止其他case重复弹窗
          if (!hasCompleted.value) {
            hasCompleted.value = true
          }
          // 任务完成（通过status消息）
          isGenerating.value = false
          clearRunningTask(taskId.value ?? undefined)
        }
        break
      }

      case 'task_ended': {
        // 处理任务结束
        isGenerating.value = false
        isInQueue.value = false
        clearRunningTask(taskId.value ?? undefined)
        
        // 关闭WebSocket连接
        if (ws.value) {
          ws.value.close()
          ws.value = null
        }
        if (queueWs.value) {
          queueWs.value.close()
          queueWs.value = null
        }
        
        // 根据不同的结束原因处理
        if (data.reason === 'no_content') {
          taskId.value = null
          ElMessage.error(data.message || '任务执行成功但未生成PPT内容，请重试')
          const lastAssistant = getLastAssistantMessage()
          const msg = data.message || '任务执行成功但未生成PPT内容，请重试'
          if (lastAssistant && !lastAssistant.content) {
            lastAssistant.content = `${data.message || '任务执行成功但未生成PPT内容，请重试'}`
          } else if (lastAssistant) {
            if (!lastAssistant.content.endsWith(msg)){
              lastAssistant.content = lastAssistant.content
              ? lastAssistant.content + `\n\n${data.message || '任务执行成功但未生成PPT内容，请重试'}`
              : `${data.message || '任务执行成功但未生成PPT内容，请重试'}`
            }
          }
        } else if (data.reason === 'conversion_failed') {
          taskId.value = null
          ElMessage.error(data.message || 'PPT转换失败')
          const lastAssistant = getLastAssistantMessage()
          const msg = data.message || 'PPT转换失败'
          if (lastAssistant && !lastAssistant.content) {
            lastAssistant.content = `${data.message || 'PPT转换失败'}`
          } else if (lastAssistant) {
            if (!lastAssistant.content.endsWith(msg)){
              lastAssistant.content = lastAssistant.content
              ? lastAssistant.content + `\n\n${data.message || 'PPT转换失败'}`
              : `${data.message || 'PPT转换失败'}`
            }
          }
        } else if (data.reason === 'completed') {
          // 防止与completed/status的completed重复弹窗和追加内容
          // if (hasCompleted.value) break
          // hasCompleted.value = true
          // completed 情况或其他情况
          ElMessage.success(data.message || '任务完成')
          const lastAssistant = getLastAssistantMessage()
          if (lastAssistant) {
            lastAssistant.content = data.message || '任务完成'
          }

        } else if (data.reason === 'cancelled'){
          cancelTask()
          const lastAssistant = getLastAssistantMessage()
          if (lastAssistant) {
            lastAssistant.content = lastAssistant.content
                ? lastAssistant.content + `\n\n${data.message || '任务已取消'}`
                : `${data.message || '任务已取消'}`
          }
        }
        break
      }
    }
  }

  // 工具调用凝练描述映射
  const TOOL_SUMMARIES: Record<string, string> = {
    web_search: '搜索资料',
    search: '搜索资料',
    read_file: '读取文件',
    read: '读取文件',
    write_file: '写入文件',
    write: '写入文件',
    execute_command: '执行命令',
    finalize: '完成任务',
    create_slide: '生成幻灯片',
    edit_slide: '编辑幻灯片',
    generate_slide: '生成幻灯片',
  }

  function summarizeToolCall(name: string, argsStr?: string): string {
    const base = TOOL_SUMMARIES[name] || `调用 ${name}`
    if (!argsStr) return base

    
    try {
      const args = typeof argsStr === 'string' ? JSON.parse(argsStr) : argsStr
      // 为常见工具提取关键参数做简要描述
      if (name === 'web_search' || name === 'search') {
        const query = args.query || args.keywords || args.q || ''
        return query ? `搜索: ${truncate(query, 30)}` : base
      }
      if (name === 'read_file' || name === 'read') {
        const path = args.path || args.file_path || args.filename || ''
        return path ? `读取: ${truncate(path.split('/').pop() || path, 30)}` : base
      }
      if (name === 'write_file' || name === 'write') {
        const path = args.path || args.file_path || args.filename || ''
        return path ? `写入: ${truncate(path.split('/').pop() || path, 30)}` : base
      }
      if (name === 'execute_command') {
        const cmd = args.command || args.cmd || ''
        return cmd ? `执行: ${truncate(cmd, 40)}` : base
      }
      if (name === 'finalize') {
        const outcome = args.outcome || ''
        return outcome ? `完成: ${truncate(outcome, 30)}` : base
      }
      if (name === 'create_slide' || name === 'generate_slide') {
        const num = args.slide_number || args.number || args.page || ''
        return num ? `生成第 ${num} 页幻灯片` : base
      }
      if (name === 'edit_slide') {
        const num = args.slide_number || args.number || args.page || ''
        return num ? `编辑第 ${num} 页幻灯片` : base
      }
    } catch {
      // JSON解析失败，使用默认描述
    }
    return base
  }

  function truncate(str: string, maxLen: number): string {
    if (str.length <= maxLen) return str
    return str.slice(0, maxLen - 3) + '...'
  }

  function formatMessageContent(data: any): string {
    const role = data.role || 'assistant'

    // system 消息：凝练为阶段描述
    if (role === 'system' || role === 'System') {
      const content = data.content || ''
      // 替换冗长的系统消息
      if (content.includes('DeepPresenter running')) {
        return '启动任务，正在准备...'
      }
      // 已经是简洁描述的直接返回
      return content
    }

    // tool 消息：跳过，因为assistant消息已显示工具调用摘要
    if (role === 'tool' || role === 'Tool') {
      return ''
    }

    // assistant 消息
    const parts: string[] = []
    const content = (data.content || '').trim()

    // 如果有工具调用，处理工具调用摘要
    if (data.tool_calls && data.tool_calls.length > 0) {
      // 先提取内部工具（thinking）的思考内容
      const thinkingContent = extractThinkingContent(data.tool_calls)
      if (thinkingContent) {
        parts.push(thinkingContent)
      }

      // 再提取真实工具调用的摘要
      const realToolCalls = filterRealToolCalls(data.tool_calls)
      realToolCalls.forEach((tool: any) => {
        parts.push(summarizeToolCall(tool.name, tool.arguments))
      })

      if (parts.length > 0) {
        // 如果同时有文本内容（非tool_call JSON），也附带
        if (content && !isThinkingJsonContent(content) && content.length < 100) {
          parts.unshift(content)
        }
        return parts.join('\n')
      }
    }

    // 没有tool_calls字段时，尝试从content中提取thinking内容
    // 兼容旧后端：旧版yield_msg.text会把thinking工具调用序列化进content
    if (content) {
      const extractedFromContent = tryExtractThinkingFromContent(content)
      if (extractedFromContent) {
        return extractedFromContent
      }

      // 普通文本内容
      if (content.length < 150) {
        return content
      }
      const lines = content.split('\n').filter((l: string) => l.trim())
      if (lines.length <= 3) {
        return content
      }
      return lines.slice(0, 2).join('\n') + '\n...'
    }

    return ''
  }

  // 从content字段中提取thinking内容（兼容旧后端）
  // 旧后端yield_msg.text会将tool_calls序列化进content，格式如：
  //   {"name":"thinking","arguments":"{\"thought\":\"...\"}"}
  //   或多个tool_call的数组字符串
  function tryExtractThinkingFromContent(content: string): string {
    // 单个tool_call JSON
    if (content.startsWith('{')) {
      try {
        const obj = JSON.parse(content)
        if (obj.name && INTERNAL_TOOLS.has(obj.name) && obj.arguments) {
          const args = typeof obj.arguments === 'string' ? JSON.parse(obj.arguments) : obj.arguments
          const thought = args?.thought || args?.thinking || args?.content || ''
          if (thought && thought.trim()) return thought.trim()
        }
      } catch {
        // 不是有效JSON，当做普通文本处理
      }
    }
    // 多个tool_call的数组字符串
    if (content.startsWith('[')) {
      try {
        const arr = JSON.parse(content)
        if (Array.isArray(arr)) {
          const thoughts: string[] = []
          for (const item of arr) {
            if (item.name && INTERNAL_TOOLS.has(item.name) && item.arguments) {
              const args = typeof item.arguments === 'string' ? JSON.parse(item.arguments) : item.arguments
              const thought = args?.thought || args?.thinking || args?.content || ''
              if (thought && thought.trim()) thoughts.push(thought.trim())
            }
          }
          if (thoughts.length > 0) return thoughts.join('\n')
        }
      } catch {
        // 不是有效JSON
      }
    }
    return ''
  }

  function clearChat() {
    messages.value = []
    taskId.value = null
    downloadUrl.value = null
    isGenerating.value = false
    // 清空聊天时重置完成去重标记
    hasCompleted.value = false
    slidePreviews.value = []
    isInQueue.value = false
    queuePosition.value = null

    // 清理排队持久化状态
    clearQueueTask()

    if (ws.value) {
      ws.value.close()
      ws.value = null
    }

    if (queueWs.value) {
      queueWs.value.close()
      queueWs.value = null
    }
  }

  async function cancelQueue() {
    if (!taskId.value) {
      return
    }

    try {
      await cancelQueueApi(taskId.value, currentModel.value)
      isInQueue.value = false
      queuePosition.value = null
      isGenerating.value = false  

      // 清理排队持久化状态
      clearQueueTask()

      if (queueWs.value) {
        queueWs.value.close()
        queueWs.value = null
      }

      // 更新消息
      const lastMsg = messages.value[messages.value.length - 1]
      if (lastMsg && lastMsg.content.includes('正在排队等待')) {
        lastMsg.content = `<img src="${cancelIcon}" style="width:18px;height:18px;vertical-align:middle;margin-right:4px;"> 排队已取消`
      }
    } catch (error) {
      console.error('Failed to cancel queue:', error)
      ElMessage.error('取消排队失败')
    }
  }

  async function beforecancelTask(){
      if (!taskId.value) {
      ElMessage.warning('没有正在执行的任务')
      return
    }
    console.log(taskId.value)
    console.log(currentModel.value)
    try {
      await cancelTaskApi(taskId.value, currentModel.value)
    } catch (error) {
      console.error('Failed to cancel task:', error)
      ElMessage.error('取消任务失败')
    }
  }

  async function cancelTask() {
    if (!taskId.value) {
      ElMessage.warning('没有正在执行的任务')
      return
    }

    try {
      // await cancelTaskApi(taskId.value, currentModel.value)
      
      // 关闭 WebSocket 连接
      if (ws.value) {
        ws.value.close()
        ws.value = null
      }
      if (queueWs.value) {
        queueWs.value.close()
        queueWs.value = null
      }

      // 重置状态
      isGenerating.value = false
      isInQueue.value = false
      queuePosition.value = null
      taskId.value = null
      // downloadUrl.value = null
      console.log(isGenerating.value)

      // 更新消息
      const lastMsg = messages.value[messages.value.length - 1]
      if (lastMsg && (lastMsg.content.includes('正在排队等待') || lastMsg.content.includes('正在生成'))) {
        lastMsg.content = `<img src="${cancelIcon}" style="width:18px;height:18px;vertical-align:middle;margin-right:4px;"> 任务已取消`
      }

      ElMessage.success('任务已取消')
    } catch (error) {
      console.error('Failed to cancel task:', error)
      ElMessage.error('取消任务失败')
    }
  }

  return {
    messages,
    isGenerating,
    isGeneratingRef,
    pendingResume,
    pendingTaskCount,
    runningTaskIds,
    taskId,
    downloadUrl,
    templates,
    slidePreviews,
    userId,
    isInQueue,
    queuePosition,
    currentModel,
    numPages,
    svgStatus,
    loadTemplates,
    sendMessage,
    clearChat,
    cancelQueue,
    cancelTask,
    tryResumeTask,
    confirmResume,
    cancelResumeTask,
    setCurrentTask,
    clearRunningTask,
    saveRunningTask,
    tryResumeQueue,
    saveQueueTask,
    clearQueueTask,
    initUserId,
    beforecancelTask,
    userName,
    loginName,
    linkedOrgName
  }
})