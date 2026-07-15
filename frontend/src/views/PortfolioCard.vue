<template>
  <div class="portfolio-container">
    <!-- 顶部标签栏 -->
    <div class="fixed-tab-wrapper">
      <div class="main-tab-group">
        <div
          class="main-tab"
          :class="{ active: activeMainTab === 'portfolio' }"
          @click="switchMainTab('portfolio')"
        >我的作品</div>
        <div
          class="main-tab"
          :class="{ active: activeMainTab === 'reservation' }"
          @click="switchMainTab('reservation')"
        >我的预约</div>
        <div
          class="main-tab"
          :class="{ active: activeMainTab === 'template' }"
          @click="switchMainTab('template')"
        >我的模板</div>
      </div>
      <!-- 我的作品 - 子标签 -->
      <div v-if="activeMainTab === 'portfolio'" class="sub-tab-outer">
        <div class="sub-tab-group">
          <div
            v-for="tab in subTabs"
            :key="tab.key"
            class="sub-tab"
            :class="{ active: activeSubTab === tab.key }"
            @click="switchSubTab(tab.key)"
          >
            {{ tab.name }}
          </div>
          <!-- <span class="storage-tip"><img :src="tipIcon" class="tip-icon" />温馨提示：每份PPT的保存时间为1个月</span> -->
        </div>
      </div>
    </div>

    <!-- 月度额度显示 -->
    <div v-if="activeMainTab === 'portfolio' && userUsage" class="quota-bar">
      <span class="quota-item">本月总额：<b>{{ userUsage.limit }}</b>次</span>
      <span class="quota-sep">|</span>
      <span class="quota-item">已用：<b>{{ userUsage.used }}</b>次</span>
      <span class="quota-sep">|</span>
      <span class="quota-item" :class="{ 'quota-low': userUsage.remaining <= 0 }">剩余：<b>{{ userUsage.remaining }}</b>次</span>
    </div>

    <!-- 加载中 -->
    <div v-if="loading" class="scrollable-wrapper">
      <div class="empty-tip">加载中...</div>
    </div>

    <!-- 我的作品 - 任务列表 -->
    <template v-else-if="activeMainTab === 'portfolio'">
      <div class="scrollable-wrapper">
       <div v-if="tasks.length === 0" class="empty-tip">
          暂无历史作品，快去生成PPT吧！
        </div>
        <div v-else-if="filteredTasks.length === 0" class="empty-tip">
          该状态下暂无作品
        </div>
        <div v-else class="task-list">
          <div
            v-for="task in pagedTasks"
            :key="task.task_id"
            class="task-row"
          >
            <!-- 左侧：预览缩略图 -->
            <div
              class="task-thumb"
              @click="openPreview(task)"
              title="点击预览"
            >
              <img
                v-if="task.svg_urls && task.svg_urls.length > 0"
                :src="task.svg_urls[0].url"
                alt="封面"
                @error="onCoverError($event)"
              />
              <div v-else class="thumb-placeholder">
                {{ task.status === 'completed' ? 'PPT' : '···' }}
              </div>
            </div>

            <!-- 中间：提示词 + 日期 -->
            <div class="task-info">
              <div class="task-prompt" :title="task.prompt || '未命名作品'">{{ task.prompt || '未命名作品' }}</div>
              <div class="task-meta">
                <span class="task-date">{{ formatTime(task.created_at) }}</span>
                <span v-if="task.page_count" class="task-pages">{{ task.page_count }}页</span>
              </div>
            </div>

            <!-- 右侧：操作按钮 -->
            <div class="task-actions">
              <!-- 已完成：下载 + 删除 -->
              <template v-if="task.status === 'completed'">
                <button v-if="task.file_url" class="action-btn download-btn" @click="handleDownload(task)" title="下载PPT">
                  <img :src="downloadIcon" alt="下载" class="action-icon" />
                </button>
                <button class="action-btn delete-btn" @click="handleDelete(task)" title="删除">
                  <img :src="deleteIcon" alt="删除" class="action-icon" />
                </button>
              </template>

              <!-- 运行中：生成中 + 查看进度 + 取消任务 -->
              <template v-else-if="task.status === 'running'">
                <span class="status-badge running" title="生成中">生成中</span>
                <button class="action-btn view-btn" @click="viewProgress(task)" title="查看进度">
                  <span class="view-text">查看进度</span>
                </button>
                <button class="action-btn cancel-run-btn" @click="handleCancelTask(task)" title="取消任务">
                  <img :src="cancelIcon" alt="取消" class="action-icon" />
                </button>
              </template>

              <!-- 排队中：显示排队标签 + 排队位次 + 取消任务 -->
              <template v-else-if="task.status === 'pending'">
                <span class="status-badge pending" title="排队中">排队中</span>
                <button v-if="task.queue_position" class="action-btn view-btn queue-pos-btn" title="排队位次">
                  <span class="view-text">第{{ task.queue_position }}位</span>
                </button>
                <button class="action-btn cancel-run-btn" @click="handleCancelTask(task)" title="取消排队">
                  <img :src="cancelIcon" alt="取消" class="action-icon" />
                </button>
              </template>

              <!-- 失败/取消 -->
              <template v-else-if="task.status === 'failed' || task.status === 'cancelled'">
                <span class="status-badge failed" title="失败/取消">{{ task.status === 'failed' ? '失败' : '已取消' }}</span>
                <button class="action-btn delete-btn" @click="handleDelete(task)" title="删除">
                  <img :src="deleteIcon" alt="删除" class="action-icon" />
                </button>
              </template>

              <!-- 其他状态 -->
              <template v-else>
                <span class="status-badge pending">{{ task.status }}</span>
              </template>
            </div>
          </div>
        </div>
        <div class="task-count">共{{ filteredTasks.length }}个作品</div>
        <!-- 分页 -->
        <div v-if="totalPages > 1" class="pagination">
          <button
            class="page-btn"
            :disabled="currentPage <= 1"
            @click="goPage(currentPage - 1)"
          >‹</button>
          <template v-for="p in totalPages" :key="p">
            <button
              v-if="p === 1 || p === totalPages || Math.abs(p - currentPage) <= 1"
              class="page-btn"
              :class="{ active: p === currentPage }"
              @click="goPage(p)"
            >{{ p }}</button>
            <span
              v-else-if="p === currentPage - 2 || p === currentPage + 2"
              class="page-ellipsis"
            >…</span>
          </template>
          <button
            class="page-btn"
            :disabled="currentPage >= totalPages"
            @click="goPage(currentPage + 1)"
          >›</button>
        </div>
      </div>
    </template>

    <!-- 我的预约 -->
    <template v-else-if="activeMainTab === 'reservation'">
      <div class="scrollable-wrapper">
        <div v-if="reservations.length === 0" class="empty-tip">
          暂无预约记录
        </div>
        <div v-else class="reservation-list">
          <div
            v-for="item in reservations"
            :key="item.task_id"
            class="reservation-row"
          >
            <div class="reservation-info">
              <div class="reservation-prompt">{{ item.prompt || 'PPT生成' }}</div>
              <div class="reservation-meta">
                <span>执行日期：{{ item.slot_date }}</span>
                <span class="meta-sep">|</span>
                <span>{{ item.model || 'GLM-5.1' }}</span>
              </div>
            </div>
            <div class="reservation-status">
              <span
                class="status-tag"
                :class="{
                  'status-pending': item.status === 'pending',
                  'status-processing': item.status === 'processing',
                  'status-completed': item.status === 'completed',
                  'status-failed': item.status === 'failed',
                  'status-cancelled': item.status === 'cancelled',
                }"
              >{{ statusLabel(item.status) }}</span>
            </div>
            <div class="reservation-actions">
              <el-button
                v-if="item.status === 'scheduled' || item.status === 'pending'"
                size="small"
                type="danger"
                plain
                @click="handleCancelReservation(item)"
              >取消</el-button>
            </div>
          </div>
          <div class="reservation-count">共{{ reservations.length }}条预约</div>
        </div>
      </div>
    </template>

    <!-- 我的模板 -->
    <template v-else-if="activeMainTab === 'template'">
      <div class="scrollable-wrapper">
        <div class="empty-tip">
          暂无个人模板，等待开放上传模板功能
        </div>
      </div>
    </template>

    <!-- PPT预览弹窗 -->
    <teleport to="body">
      <div class="ppt-preview-modal" v-if="isPreviewOpen">
        <div class="modal-content">
          <div class="modal-title">
            {{ previewTask?.prompt || 'PPT预览' }}
          </div>

          <div class="preview-main">
            <img
              v-if="previewSvgUrls.length > 0"
              :src="previewSvgUrls[previewPage]?.url"
              class="main-img"
              :alt="`第${previewPage + 1}页`"
            />
            <div v-else class="no-preview">暂无预览内容</div>
            <button
              class="arrow left-arrow"
              @click="previewPrevPage"
              :disabled="previewPage === 0"
            >&lt;</button>
            <button
              class="arrow right-arrow"
              @click="previewNextPage"
              :disabled="previewPage >= previewSvgUrls.length - 1"
            >&gt;</button>
          </div>

          <div class="thumb-wrap">
            <div
              class="thumb-item"
              :class="{ active: idx === previewPage }"
              v-for="(svg, idx) in previewSvgUrls"
              :key="idx"
              @click="previewPage = idx"
            >
              <img :src="svg.url" :alt="`第${idx + 1}页`" />
            </div>
          </div>

          <div class="modal-footer">
            <button class="btn-cancel" @click="closePreview">关闭</button>
          </div>
        </div>
      </div>
    </teleport>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useChatStore } from '@/stores/chat'
import { getUserHistory, cancelTask, hardDeleteTask, downloadFile, encryptFile, getTaskStatus, getMonthlyCompletedCount, getUserReservations, cancelReservation } from '@/api/presentation'
import type { UserHistoryItem, ReservationResponse } from '@/types'
import downloadIcon from '@/assets/download.png'
import deleteIcon from '@/assets/icons/删除.png'
import cancelIcon from '@/assets/icons/暂停.png'
// import tipIcon from '@/assets/提示.png'

const chatStore = useChatStore()
const emit = defineEmits<{ (e: 'navigate', page: string): void }>()

// 主 Tab 切换
const activeMainTab = ref<'portfolio' | 'template' | 'reservation'>('portfolio')
function switchMainTab(tab: 'portfolio' | 'template' | 'reservation') {
  activeMainTab.value = tab
  if (tab === 'reservation' && reservations.value.length === 0) {
    loadReservations()
  }
}

// ─── 预约记录 ──────────────────────────────────────

const reservations = ref<ReservationResponse[]>([])

async function loadReservations() {
  try {
    const loginName = chatStore.loginName || 'shanghai'
    reservations.value = await getUserReservations(loginName, 100, 0)
  } catch (err) {
    console.error('加载预约记录失败:', err)
    reservations.value = []
  }
}

function statusLabel(status: string): string {
  const map: Record<string, string> = {
    pending: '排队中',
    running: '执行中',
    scheduled: '待执行',
    processing: '执行中',
    completed: '已完成',
    failed: '失败',
    cancelled: '已取消',
  }
  return map[status] || status
}

async function handleCancelReservation(item: ReservationResponse) {
  try {
    await ElMessageBox.confirm('确定要取消这个预约吗？', '取消预约', {
      confirmButtonText: '确定取消',
      cancelButtonText: '暂不取消',
      type: 'warning',
    })
    const result = await cancelReservation(item.task_id, chatStore.loginName || 'shanghai')
    if (result.success) {
      ElMessage.success('预约已取消')
      loadReservations()
    } else {
      ElMessage.error(result.message || '取消失败')
    }
  } catch {
    // 用户取消操作
  }
}

// 查看进度：跳转到生成页面并连接WS恢复任务
function viewProgress(task: UserHistoryItem) {
  chatStore.setCurrentTask(task.task_id, task.model || 'GLM-5.1')
  emit('navigate', 'freeGenerate')
}

// 取消生成中任务（弹窗确认）
async function handleCancelTask(task: UserHistoryItem) {
  try {
    await ElMessageBox.confirm('确定要取消这个任务吗？取消后PPT将停止生成。', '取消任务', {
      confirmButtonText: '确定取消',
      cancelButtonText: '暂不取消',
      type: 'warning',
    })
    await cancelTask(task.task_id, task.model || 'GLM-5.1')
    chatStore.clearRunningTask(task.task_id)
    ElMessage.success('任务已取消')
    await loadHistory()
  } catch {
    // 用户取消或操作失败
  }
}

// 标签配置
const subTabs = [
  { key: 'all', name: '全部' },
  { key: 'completed', name: '已完成' },
  { key: 'running', name: '生成中/排队中' },
  { key: 'failed', name: '失败/已取消' },
]
const activeSubTab = ref('all')

// 数据
const loading = ref(true)
const tasks = ref<UserHistoryItem[]>([])
const userUsage = ref<{ used: number; remaining: number; limit: number; login_name: string; user_name: string; linked_org_name: string } | null>(null)

// 分页
const pageSize = 5
const currentPage = ref(1)

// 按状态筛选
const filteredTasks = computed(() => {
  if (activeSubTab.value === 'all') return tasks.value
  if (activeSubTab.value === 'completed') return tasks.value.filter(t => t.status === 'completed')
  if (activeSubTab.value === 'running') return tasks.value.filter(t => t.status === 'running' || t.status === 'pending')
  // failed tab: failed + cancelled
  return tasks.value.filter(t => t.status === 'failed' || t.status === 'cancelled')
})

// 当前页数据
const pagedTasks = computed(() => {
  const start = (currentPage.value - 1) * pageSize
  return filteredTasks.value.slice(start, start + pageSize)
})

// 总页数
const totalPages = computed(() => Math.max(1, Math.ceil(filteredTasks.value.length / pageSize)))

function goPage(page: number) {
  if (page >= 1 && page <= totalPages.value) {
    currentPage.value = page
  }
}

// 预览弹窗
const isPreviewOpen = ref(false)
const previewTask = ref<UserHistoryItem | null>(null)
const previewPage = ref(0)

const previewSvgUrls = computed(() => {
  return previewTask.value?.svg_urls || []
})

// 加载历史数据
async function loadHistory() {
  loading.value = true
  try {
    const loginName = chatStore.loginName || 'shanghai'
    if (!loginName) {
      tasks.value = []
      return
    }
    const resp = await getUserHistory(loginName, 100, 0)
    tasks.value = resp.tasks || []
    currentPage.value = 1

    // 同步：将已结束的任务从 runningTaskIds 中移除
    syncRunningTasks(tasks.value)
  } catch (err) {
    console.error('加载历史记录失败:', err)
    tasks.value = []
  } finally {
    loading.value = false
    // 有活跃任务时启动轮询
    startStatusPolling()
  }
}

// 加载用户月度额度
async function loadUserUsage() {
  const loginName = chatStore.loginName || 'shanghai'
  if (!loginName) return
  try {
    userUsage.value = await getMonthlyCompletedCount(loginName)
  } catch (e) {
    console.error('Failed to load user usage:', e)
  }
}

// 根据后端返回的任务状态，清理本地已结束的运行中任务
function syncRunningTasks(backendTasks: UserHistoryItem[]) {
  const terminalStatuses = new Set(['completed', 'failed', 'cancelled'])
  const backendTaskMap = new Map(backendTasks.map(t => [t.task_id, t]))

  // 1. 清理已结束的任务
  for (const taskId of chatStore.runningTaskIds) {
    const backendTask = backendTaskMap.get(taskId)
    if (backendTask && terminalStatuses.has(backendTask.status)) {
      console.log(`Sync: task ${taskId} is ${backendTask.status}, removing from running tasks`)
      chatStore.clearRunningTask(taskId)
    }
  }

  // 2. 移除后端已不存在的运行任务（预约任务被后端过滤、已过期等）
  for (const taskId of chatStore.runningTaskIds) {
    if (!backendTaskMap.has(taskId)) {
      console.log(`Sync: task ${taskId} no longer in backend list, removing`)
      chatStore.clearRunningTask(taskId)
    }
  }

  // 3. 补充后端仍在运行但本地遗漏的任务（如 tryResumeTask 过期过滤掉的）
  for (const task of backendTasks) {
    if (task.status === 'running' && !chatStore.runningTaskIds.includes(task.task_id)) {
      console.log(`Sync: task ${task.task_id} is running on backend, adding to running tasks`)
      chatStore.saveRunningTask(task.task_id, task.model || 'GLM-5.1')
    }
  }
}

onMounted(() => {
  loadHistory()
  loadUserUsage()
})

// 后台任务数变化时刷新任务列表和额度
watch(() => chatStore.pendingTaskCount, (count, oldCount) => {
  if (count !== oldCount) {
    loadHistory()
    loadUserUsage()
  }
})

// 每10秒轮询排队任务获取最新位次
let statusPollTimer: ReturnType<typeof setInterval> | null = null

async function pollPendingPositions() {
  const list = tasks.value
  if (!list) return

  const pendingTasks = list.filter(t => t.status === 'pending')
  if (pendingTasks.length === 0) {
    stopStatusPolling()
    return
  }

  for (const task of pendingTasks) {
    try {
      const info = await getTaskStatus(task.task_id)
      const idx = list.findIndex(t => t.task_id === task.task_id)
      if (idx === -1 || !list[idx]) continue

      // 更新排队位次
      list[idx].queue_position = info.queue_position

      // pending→running 刷新完整列表（running 状态变更由 watch(pendingTaskCount) 处理）
      if (info.status !== 'pending') {
        loadHistory()
        return
      }
    } catch {
      // 单个任务查询失败不影响其他任务
    }
  }
}

function startStatusPolling() {
  stopStatusPolling()
  const hasPending = tasks.value?.some(t => t.status === 'pending')
  if (!hasPending) return
  statusPollTimer = setInterval(() => {
    pollPendingPositions()
  }, 10000)
}

function stopStatusPolling() {
  if (statusPollTimer !== null) {
    clearInterval(statusPollTimer)
    statusPollTimer = null
  }
}

onUnmounted(() => {
  stopStatusPolling()
})

// 格式时间
function formatTime(ts: number): string {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()} ${d.getHours().toString().padStart(2, '0')}:${d.getMinutes().toString().padStart(2, '0')}`
}

// 封面图片加载失败时的兜底
function onCoverError(event: Event) {
  const el = event.target as HTMLImageElement
  el.style.display = 'none'
  const parent = el.parentElement
  if (parent) {
    const placeholder = document.createElement('div')
    placeholder.className = 'thumb-placeholder'
    placeholder.textContent = 'PPT'
    parent.appendChild(placeholder)
  }
}

// 下载
async function handleDownload(task: UserHistoryItem) {
  if (!task.file_url) {
    ElMessage.warning('文件不可用')
    return
  }
  try {
    const response = await downloadFile(task.file_url)
    if (!response.ok) throw new Error(`Download failed: ${response.status}`)

    const urlFilename = task.file_url.split('/').pop() || 'presentation.pptx'
    const filename = urlFilename.split('?')[0]

    if (chatStore.guwpToken) {
      const blob = await response.blob()
      const encryptResponse = await encryptFile(blob, filename, chatStore.guwpToken)
      if (!encryptResponse.ok) {
        if (encryptResponse.status === 401) {
          const errData = await encryptResponse.json().catch(() => ({}))
          ElMessage.error(errData.detail || '请刷新后重试')
          return
        }
        console.warn('Encryption failed, falling back to unencrypted download')
        const fallbackUrl = window.URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = fallbackUrl
        a.download = filename
        document.body.appendChild(a)
        a.click()
        document.body.removeChild(a)
        window.URL.revokeObjectURL(fallbackUrl)
        return
      }
      const encryptedDisposition = encryptResponse.headers.get('Content-Disposition')
      let encryptedFilename = filename
      if (encryptedDisposition) {
        const utf8Match = encryptedDisposition.match(/filename\*=UTF-8''(.+)/i)
        if (utf8Match && utf8Match[1]) {
          encryptedFilename = decodeURIComponent(utf8Match[1])
        } else {
          const filenameMatch = encryptedDisposition.match(/filename="?(.+?)"?(?:;|$)/i)
          if (filenameMatch && filenameMatch[1]) {
            encryptedFilename = filenameMatch[1]
          }
        }
      }
      const encryptedBlob = await encryptResponse.blob()
      const url = window.URL.createObjectURL(encryptedBlob)
      const a = document.createElement('a')
      a.href = url
      a.download = encryptedFilename
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
      window.URL.revokeObjectURL(url)
    } else {
      const blob = await response.blob()
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
      window.URL.revokeObjectURL(url)
    }
  } catch {
    console.error('Download error')
    ElMessage.error('下载失败，请稍后重试')
  }
}


// 删除
async function handleDelete(task: UserHistoryItem) {
  try {
    await ElMessageBox.confirm('确定要删除这个作品吗？', '确认删除', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
    await hardDeleteTask(task.task_id, task.model || 'GLM-5.1')
    tasks.value = tasks.value.filter(t => t.task_id !== task.task_id)
    ElMessage.success('已从个人空间删除')
  } catch {
    // 用户取消或删除失败
  }
}

// 预览弹窗
function openPreview(task: UserHistoryItem) {
  previewTask.value = task
  previewPage.value = 0
  isPreviewOpen.value = true
  document.body.style.overflow = 'hidden'
}

function closePreview() {
  isPreviewOpen.value = false
  previewTask.value = null
  previewPage.value = 0
  document.body.style.overflow = ''
}

function previewPrevPage() {
  if (previewPage.value > 0) previewPage.value--
}

function previewNextPage() {
  if (previewPage.value < previewSvgUrls.value.length - 1) previewPage.value++
}

// 切换子标签
function switchSubTab(key: string) {
  activeSubTab.value = key
  currentPage.value = 1
}
</script>

<style scoped>
/* 整体容器 */
.portfolio-container {
  width: 90%;
  margin: 0 auto;
  padding: 20px;
  height: calc(100vh - 40px);
  display: flex;
  flex-direction: column;
  gap: 20px;
  box-sizing: border-box;
}

/* 顶部标签栏 */
.fixed-tab-wrapper {
  flex-shrink: 0;
  padding-bottom: 5px;
}

.main-tab-group {
  display: flex;
  gap: 8px;
  margin-bottom: 15px;
}

.main-tab {
  background: #f5f7fa;
  color: #666;
  border-radius: 18px;
  font-size: 16px;
  font-weight: 500;
  width: 80px;
  height: 40px;
  display: flex;
  justify-content: center;
  align-items: center;
  cursor: pointer;
  transition: all 0.2s;
}

.main-tab.active {
  background: #EDECFC;
  color: #8783F7;
}

.main-tab:hover:not(.active) {
  background: #eef1f5;
}

.sub-tab-outer {
  width: 100%;
  border-bottom: 2px solid #DFDDDD;
  padding-bottom: 5px;
}

.sub-tab-group {
  display: flex;
  align-items: center;
  gap: 40px;
}

.storage-tip {
  margin-left: auto;
  font-size: 14px;
  color: #666;
  background: #FFF7D6;
  padding: 4px 12px;
  border-radius: 20px;
  display: flex;
  align-items: center;
  gap: 4px;
}

.tip-icon {
  width: 14px;
  height: 14px;
}

.sub-tab {
  height: 40px;
  padding: 0 20px;
  border-radius: 18px;
  background: #f5f7fa;
  cursor: pointer;
  transition: all 0.2s;
  display: flex;
  justify-content: center;
  align-items: center;
  font-size: 16px;
  color: #333;
  white-space: nowrap;
}

.sub-tab.active {
  background: #EDECFC;
  color: #8783F7;
}

.sub-tab:hover:not(.active) {
  background: #eef1f5;
}

/* 月度额度显示条 */
.quota-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 6px 0;
  font-size: 14px;
  color: #555;
}

.quota-item b {
  color: #8783F7;
  font-weight: 600;
}

.quota-sep {
  color: #ddd;
}

.quota-low b {
  color: #e13e3e;
}

/* 可滚动列表区域 */
.scrollable-wrapper {
  flex: 1;
  overflow-y: auto;
  padding-top: 10px;
}

.scrollable-wrapper::-webkit-scrollbar {
  width: 6px;
}

.scrollable-wrapper::-webkit-scrollbar-thumb {
  background-color: #e0e0e0;
  border-radius: 3px;
}

/* 空状态 */
.empty-tip {
  text-align: center;
  padding: 50px 0;
  color: #999;
  font-size: 16px;
}

/* 任务列表 */
.task-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.task-row {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 12px 16px;
  border: 1px solid #e6e6e6;
  border-radius: 8px;
  transition: box-shadow 0.2s;
  background: #fff;
}

.task-row:hover {
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.1);
}

/* 左侧缩略图 */
.task-thumb {
  width: 120px;
  height: 75px;
  flex-shrink: 0;
  overflow: hidden;
  border-radius: 6px;
  background: #f5f5f5;
  cursor: pointer;
  position: relative;
}

.task-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.task-thumb:hover::after {
  content: '点击预览';
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  background: rgba(0, 0, 0, 0.5);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  border-radius: 6px;
}

.thumb-placeholder {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  color: #bbb;
  background: #f0f0f0;
}

/* 中间信息区 */
.task-info {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.task-prompt {
  font-size: 15px;
  color: #333;
  font-weight: 500;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  text-overflow: ellipsis;
  line-height: 1.4;
  max-height: 2.8em;
  word-break: break-word;
}

.task-meta {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 12px;
  color: #999;
}

/* 右侧操作按钮 */
.task-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.action-btn {
  width: 36px;
  height: 36px;
  border: none;
  background: transparent;
  border-radius: 8px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: background-color 0.2s;
  padding: 0;
}

.action-btn:hover {
  background-color: #f0f0f0;
}

.action-icon {
  width: 20px;
  height: 20px;
}

.status-badge {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 10px;
  display: inline-block;
}

.status-badge.failed {
  background: #f0f0f0;
  color: #999;
}

.status-badge.pending {
  background: #fff3e0;
  color: #e67e22;
}

.status-badge.running {
  background: #fff3e0;
  color: #e67e22;
}

.status-badge.cancelled {
  background: #f0f0f0;
  color: #999;
}

.task-count {
  text-align: center;
  margin-top: 20px;
  font-size: 13px;
  color: #999;
  padding-bottom: 5px;
}

/* 分页 */
.pagination {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding-bottom: 20px;
}

.page-btn {
  min-width: 32px;
  height: 32px;
  border: 1px solid #e0e0e0;
  background: #fff;
  border-radius: 4px;
  cursor: pointer;
  font-size: 14px;
  color: #666;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: all 0.2s;
  padding: 0 6px;
}

.page-btn:hover:not(:disabled) {
  border-color: #409eff;
  color: #409eff;
}

.page-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.page-btn.active {
  background: #409eff;
  color: #fff;
  border-color: #409eff;
}

.page-ellipsis {
  padding: 0 2px;
  color: #999;
}

/* PPT预览弹窗（保持不变） */
.ppt-preview-modal {
  position: fixed;
  top: 0;
  left: 0;
  width: 100vw;
  height: 100vh;
  background: rgba(0, 0, 0, 0.7);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 9999;
  padding: 20px;
  box-sizing: border-box;
}

.modal-content {
  width: 700px;
  height: 550px;
  background: #fff;
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.modal-title {
  padding: 15px 20px;
  font-size: 16px;
  font-weight: 500;
  color: #333;
  border-bottom: 1px solid #eee;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.download-btn {
  font-size: 14px;
  color: #409eff;
  text-decoration: none;
  font-weight: normal;
}

.download-btn:hover {
  color: #1677ff;
}

.pause-btn {
  font-size: 14px;
  color: #ff4d4f;
  text-decoration: none;
  font-weight: normal;
}

.pause-btn:hover {
  color: #cf1322;
}

/* 查看进度文本按钮 */
.view-btn {
  width: auto;
  height: auto;
  padding: 4px 10px;
  border: 1px solid #409eff;
  border-radius: 4px;
  background: transparent;
  cursor: pointer;
  transition: all 0.2s;
}
.view-btn:hover {
  background: #409eff;
}
.view-btn:hover .view-text {
  color: #fff;
}
.view-text {
  font-size: 12px;
  color: #409eff;
  white-space: nowrap;
}

/* 排队位次按钮 - 禁止变色，防止误以为可点击 */
.queue-pos-btn {
  cursor: default !important;
}
.queue-pos-btn:hover .view-text {
  color: #409eff !important;
}
.queue-pos-btn:hover {
  background: transparent !important;
}

/* 取消运行中任务的按钮 */
.cancel-run-btn {
  width: 36px;
  height: 36px;
  border: none;
  background: transparent;
  border-radius: 8px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: background-color 0.2s;
  padding: 0;
}
.cancel-run-btn:hover {
  background-color: #f0f0f0;
}

.preview-main {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  position: relative;
  background: #fafafa;
}

.main-img {
  max-width: 80%;
  max-height: 80%;
  border-radius: 4px;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
}

.no-preview {
  color: #999;
  font-size: 16px;
}

.arrow {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  width: 36px;
  height: 36px;
  border-radius: 50%;
  border: none;
  background: rgba(0, 0, 0, 0.3);
  color: #fff;
  font-size: 18px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
}

.arrow:disabled {
  background: rgba(0, 0, 0, 0.1);
  cursor: not-allowed;
}

.left-arrow {
  left: 20px;
}

.right-arrow {
  right: 20px;
}

.thumb-wrap {
  display: flex;
  gap: 10px;
  padding: 15px 20px;
  overflow-x: auto;
  background: #fff;
  border-top: 1px solid #eee;
}

.thumb-item {
  flex-shrink: 0;
  width: 100px;
  height: 60px;
  border: 2px solid transparent;
  border-radius: 4px;
  overflow: hidden;
  cursor: pointer;
}

.thumb-item.active {
  border-color: #409eff;
}

.thumb-item img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 15px;
  padding: 15px 20px;
  border-top: 1px solid #eee;
}

.btn-cancel {
  padding: 8px 20px;
  background: #f5f5f5;
  border: none;
  border-radius: 4px;
  cursor: pointer;
  font-size: 14px;
}

.btn-cancel:hover {
  background: #e8e8e8;
}

/* ─── 预约记录 ─── */
.reservation-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.reservation-row {
  display: flex;
  align-items: center;
  padding: 14px 16px;
  background: #fff;
  border-radius: 8px;
  border: 1px solid #e8e8e8;
  gap: 12px;
}

.reservation-row:hover {
  box-shadow: 0 2px 8px rgba(0,0,0,0.06);
}

.reservation-info {
  flex: 1;
  min-width: 0;
}

.reservation-prompt {
  font-size: 14px;
  color: #333;
  margin-bottom: 4px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.reservation-meta {
  font-size: 12px;
  color: #999;
  display: flex;
  align-items: center;
  gap: 6px;
}

.meta-sep {
  color: #ddd;
}

.reservation-status {
  flex-shrink: 0;
}

.status-tag {
  display: inline-block;
  padding: 3px 10px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 500;
}

.status-pending {
  background: #ecf5ff;
  color: #409eff;
}

.status-processing {
  background: #fdf6ec;
  color: #e6a23c;
}

.status-completed {
  background: #f0f9eb;
  color: #67c23a;
}

.status-failed {
  background: #fef0f0;
  color: #f56c6c;
}

.status-cancelled {
  background: #f4f4f5;
  color: #909399;
}

.reservation-actions {
  flex-shrink: 0;
}

.reservation-count {
  text-align: center;
  margin-top: 16px;
  font-size: 13px;
  color: #999;
  padding-bottom: 10px;
}
</style>