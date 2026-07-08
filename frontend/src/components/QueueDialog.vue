<template>
  <el-dialog
    v-model="visible"
    width="500px"
    :close-on-click-modal="false"
    :close-on-press-escape="false"
    :show-close="false"
  >
    <template #header>
      <div class="dialog-header">
        <img :src="queueIcon" class="header-icon" alt="排队中" />
        <span>正在排队等待</span>
      </div>
    </template>
    <div class="queue-content">
      <div class="queue-position">
        当前位置：第 <span class="position-number">{{ position }}</span> 位
      </div>
      <div class="queue-hint">
        请耐心等待，轮到您时会自动开始生成
      </div>
	    <div class="queue-full-hint">
        当前模型 <span class="model-name">{{chatStore.currentModel}}</span> 已满载，请排队等待或切换其他模型
      </div>
    </div>
    <template #footer>
      <div class="dialog-footer">
        <el-button @click="handleBackgroundQueue">后台排队</el-button>
        <el-button type="danger" @click="handleCancel">取消排队</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useChatStore } from '@/stores/chat'
import { ElMessageBox, ElMessage } from 'element-plus'
import queueIcon from '@/assets/queue.png'
import { getRunningCount } from '@/api/presentation'
const chatStore = useChatStore()

const visible = computed({
  get: () => chatStore.isInQueue,
  set: () => {},
})

const position = computed(() => chatStore.queuePosition || 0)

async function handleCancel() {
  try {
    await ElMessageBox.confirm('确定要取消排队吗？', '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning',
    })
    chatStore.cancelQueue()
  } catch {
    // 用户取消操作
  }
}

function handleBackgroundQueue() {
  chatStore.dismissQueueDialog()
  ElMessage.success('排队任务已转入后台')
  const loginName = chatStore.loginName || 'shanghai'
  const resp = getRunningCount(loginName).then(resp => {
  chatStore.pendingTaskCount = resp.count ?? 0
  console.log(chatStore.pendingTaskCount) 
})


}
</script>

<style scoped>
.dialog-header {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 18px;
  font-weight: bold;
}

.queue-full-hint {
  margin-top: 20px;
  color: #000000;
  font-size: 16px;
  font-weight: bold;
}

.header-icon {
  width: 20px;
  height: 20px;
}

.queue-content {
  text-align: center;
  padding: 20px 0;
}

.queue-position {
  font-size: 18px;
  margin-bottom: 16px;
}

.position-number {
  font-size: 32px;
  font-weight: bold;
  color: #409eff;
}

.queue-hint {
  color: #909399;
  font-size: 14px;
}

.model-name{
  font-size: 24px;
  font-weight: bold;
  color: #409eff; 
}

.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
}
</style>
