<template>
  <div class="input-box">
    <div class="input-wrapper" :class="{ 'input-wrapper--has-file': fileList.length > 0 }">
      <div v-if="fileList.length > 0" class="file-list">
        <div v-for="(file, idx) in fileList" :key="file.uid" class="file-item">
          <div
            class="file-icon"
            :class="`file-icon--${getFileType(file.name)}`"
            :title="getFileType(file.name)"
          >
            <img v-if="getFileType(file.name) === 'word'" :src="docxIcon" alt="Word" class="file-icon-img" />
            <img v-else-if="getFileType(file.name) === 'powerpoint'" :src="pptIcon" alt="PowerPoint" class="file-icon-img" />
            <span v-else>{{ getFileTypeLabel(file.name) }}</span>
          </div>
          <span class="file-name">{{ file.name }}</span>
          <span class="file-remove" @click="removeFile(idx)">×</span>
        </div>
      </div>

      <textarea
        v-model="inputText"
        placeholder="请输入PPT的主题和需求。例如，生成一份10页的季度工作汇报ppt。"
        :disabled="chatStore.isGenerating"
        @keydown.enter.exact="handleSend"
        class="input-textarea"
        :class="{ 'input-textarea--with-file': fileList.length > 0 }"
        maxlength="2000"
      ></textarea>
      <div class="input-actions">
      <el-select v-model="choiceMadel" size="small" class="page-select" placement="top" :disabled="chatStore.isGenerating" placeholder="模型选择" popper-class="model-select-popper">
        <el-option label="GLM-5.1(默认)" value="GLM-5.1">
          <span style="display: flex; justify-content: space-between; width: 100%;">
          <span>GLM-5.1(默认)</span>
          <span style="color: #999;">效果好</span>
          </span>
        </el-option>
        <el-option label="DeepSeek-V4-Flash" value="DeepSeek-V4-Flash">
          <span style="display: flex; justify-content: space-between; width: 100%;">
          <span>DeepSeek-V4-Flash</span>
          <span style="color: #999;">速度快</span>
          </span>
        </el-option>
      </el-select>
      <el-select v-model="chatStore.numPages" size="small" class="page-select" placement="top" :disabled="chatStore.isGenerating" placeholder="页数选择">
        <el-option label="自动页数" value="auto">自动页数</el-option>
        <el-option
          v-for="i in 15"
          :key="i"
          :label="`${i}页`"
          :value="String(i)"
        />
      </el-select>
      <!-- 【修改点1】el-upload上传组件，内部用el-tooltip包裹触发区域 -->
      <el-upload
        v-model:file-list="fileList"
        :auto-upload="false"
        :on-change="handleFileChange"
        :on-remove="handleFileRemove"
        :limit="1"
        :on-exceed="handleExceed"
        :before-upload="beforeUpload"
        :show-file-list="false"
        accept=".txt,.md,.docx,.doc,.pdf,.pptx,.ppt,.xlsx,.xls,.csv"
        class="upload-btn"
      >
        <!-- 【修改点2】鼠标悬停时显示蓝色提示框 -->
        <el-tooltip placement="top" :show-after="0" effect="dark" popper-class="upload-tooltip-popper">
          <template #content>
            <!-- 提示框内容：两行提示文字 -->
            <div class="upload-tooltip-content">
              <div>1、请勿上传涉密文件</div>
              <div>2、暂不支持图片解析</div>
            </div>
          </template>
          <!-- 原上传触发区域，被tooltip包裹 -->
          <div class="upload-trigger" :class="{ disabled: chatStore.isGenerating }">
            <img :src="accessory" alt="附件" class="clip-icon" />
            <span class="upload-label">上传附件</span>
          </div>
        </el-tooltip>
      </el-upload>

      <button
        v-if="!chatStore.isGenerating"
        class="generate-btn"
        :class="{ disabled: (!inputText && fileList.length === 0) || chatStore.isGenerating }"
        :disabled="(!inputText && fileList.length === 0) || chatStore.isGenerating"
        @click="handleSend"
      >
        <img :src="sendIcon" alt="发送" class="send-icon" />
      </button>
      <button
       v-if="chatStore.isGenerating && !chatStore.backgroundQueue" class="cancel-btn"
        @click="handleCancel"
      >
        <!-- <svg t="1778231132323" class="cancel-icon" viewBox="0 0 1024 1024" version="1.1" xmlns="http://www.w3.org/2000/svg" p-id="12904" width="200" height="200"><path d="M512 158.254545c198.749091 0 360.727273 161.978182 360.727273 360.727273S710.749091 879.709091 512 879.709091s-360.727273-161.978182-360.727273-360.727273S313.250909 158.254545 512 158.254545m0-62.836363c-233.658182 0-423.563636 189.44-423.563636 423.098182s189.44 423.563636 423.563636 423.563636 423.563636-189.44 423.563636-423.563636-189.905455-423.098182-423.563636-423.098182z" fill="#0067de" p-id="12905"></path><path d="M344.436364 351.418182m55.389091 0l224.34909 0q55.389091 0 55.389091 55.389091l0 224.349091q0 55.389091-55.389091 55.389091l-224.34909 0q-55.389091 0-55.389091-55.389091l0-224.349091q0-55.389091 55.389091-55.389091Z" fill="#0067de" p-id="12906"></path></svg> -->
        <span>取消</span>
      </button>
    </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref, watch} from 'vue'
import { useChatStore } from '@/stores/chat'
import { ElMessage } from 'element-plus'
import type { UploadFile } from 'element-plus'
import accessory from '@/assets/icons/上传附件.png'
import docxIcon from '@/assets/icons/docx.png'
import pptIcon from '@/assets/icons/ppt.png'
import sendIcon from '@/assets/icons/发送.png'

type FileType = 'word' | 'excel' | 'powerpoint' | 'pdf' | 'markdown' | 'text' | 'default'

const chatStore = useChatStore()
const inputText = ref('')
const fileList = ref<UploadFile[]>([])
const uploadedFiles = ref<File[]>([])
const choiceMadel = ref(chatStore.currentModel)
const settings = ref({
  convertType: 'freeform',
  template: 'ai',
})

watch(() => chatStore.currentModel, (newModel) => {
  choiceMadel.value = newModel
})

const emit = defineEmits(['ready'])

const MAX_FILE_SIZE = 10 * 1024 * 1024
const ALLOWED_EXTENSIONS = ['.txt', '.md', '.docx', '.doc', '.pdf', '.pptx', '.ppt', '.xlsx', '.xls', '.csv']
const FILE_TYPE_LABELS: Record<FileType, string> = {
  word: 'W',
  excel: 'X',
  powerpoint: 'P',
  pdf: 'PDF',
  markdown: 'MD',
  text: 'TXT',
  default: 'FILE',
}
const FILE_FORMAT_MESSAGE = '仅支持上传 .txt、.md、.docx、.doc、.pdf、.pptx、.ppt、.xlsx、.xls、.csv 格式的文件'

onMounted(() => {
  emit('ready')
})

function isAllowedFile(file: File): boolean {
  const fileName = file.name.toLowerCase()
  return ALLOWED_EXTENSIONS.some((ext) => fileName.endsWith(ext))
}

function getFileType(fileName = ''): FileType {
  const lowerFileName = fileName.toLowerCase()

  if (lowerFileName.endsWith('.doc') || lowerFileName.endsWith('.docx')) return 'word'
  if (lowerFileName.endsWith('.xls') || lowerFileName.endsWith('.xlsx') || lowerFileName.endsWith('.csv')) return 'excel'
  if (lowerFileName.endsWith('.ppt') || lowerFileName.endsWith('.pptx')) return 'powerpoint'
  if (lowerFileName.endsWith('.pdf')) return 'pdf'
  if (lowerFileName.endsWith('.md')) return 'markdown'
  if (lowerFileName.endsWith('.txt')) return 'text'

  return 'default'
}

function getFileTypeLabel(fileName = '') {
  return FILE_TYPE_LABELS[getFileType(fileName)]
}

function beforeUpload(file: File) {
  if (!isAllowedFile(file)) {
    ElMessage.error(FILE_FORMAT_MESSAGE)
    return false
  }

  if (file.size > MAX_FILE_SIZE) {
    ElMessage.error('附件大小不能超过 10MB')
    return false
  }

  return true
}

function handleExceed() {
  ElMessage.warning('最多只能上传 1 个附件')
}

function handleFileChange(file: UploadFile) {
  if (!file.raw) return

  if (!isAllowedFile(file.raw)) {
    const index = fileList.value.findIndex((f) => f.uid === file.uid)
    if (index !== -1) fileList.value.splice(index, 1)
    ElMessage.error(FILE_FORMAT_MESSAGE)
    return
  }

  if (file.raw.size > MAX_FILE_SIZE) {
    const index = fileList.value.findIndex((f) => f.uid === file.uid)
    if (index !== -1) fileList.value.splice(index, 1)
    ElMessage.error('附件大小不能超过 10MB')
    return
  }

  uploadedFiles.value = [file.raw]
}

function handleFileRemove(file: UploadFile) {
  const index = uploadedFiles.value.findIndex((f) => f.name === file.name)
  if (index !== -1) {
    uploadedFiles.value.splice(index, 1)
  }
}

function removeFile(index: number) {
  const removed = fileList.value.splice(index, 1)[0]
  if (!removed) return

  const uploadIdx = uploadedFiles.value.findIndex((f) => f.name === removed.name)
  if (uploadIdx !== -1) {
    uploadedFiles.value.splice(uploadIdx, 1)
  }
}

async function handleSend(e?: Event) {
  if (e) e.preventDefault()

  // 将模型选择转换为后端参数
  // const model = choiceMadel.value === 'auto' ? 'GLM-5.1' : choiceMadel.value
  let model = ''
  if (!choiceMadel.value || choiceMadel.value === 'auto') {
    model = 'GLM-5.1'
  } else {
    model = choiceMadel.value
  }

  const sendSettings = {
    ...settings.value,
    numPages: chatStore.numPages,
  }

  chatStore.downloadUrl = null
  // 更新 store 中的模型（每个窗口独立）
  chatStore.currentModel = model

  await chatStore.sendMessage(inputText.value, uploadedFiles.value, sendSettings, false, model)

  if (!chatStore.numPages) {
    chatStore.numPages = 'auto'
  }
  
  inputText.value = ''
  fileList.value = []
  uploadedFiles.value = []

  if (!chatStore.isGenerating) {
    inputText.value = ''
    fileList.value = []
    uploadedFiles.value = []
  }
}

function handleCancel() {
  if (chatStore.isInQueue) {
    chatStore.cancelQueue()
  } else if (chatStore.taskId) {
    chatStore.beforecancelTask()
  }
}

const updateTemplate = (template: string) => {
  settings.value.template = template
}

defineExpose({ updateTemplate })
</script>

<style scoped>
.input-box {
  display: flex;
  flex-direction: column;
  border-radius: 8px;
  overflow: hidden;
}

.input-wrapper {
      position: relative;
    display: flex;
    box-sizing: border-box;
    /* min-height: 54px; */
    padding: 12px 12px 2px 12px;
    background: #ffffff;
    border: 1px solid #9CC4F3;
    border-radius: 8px !important;
    transition: border 0.2s ease;
    flex-direction: column;
    flex-wrap: nowrap;
}
.input-wrapper:hover {
   border: 2px solid #9CC4F3;
}
.input-wrapper--has-file {
  align-items: stretch;
}

.input-textarea {
  flex: 1;
  width: 100%;
  min-height: 56px;
  max-height: 150px;
  border: none;
  outline: none;
  resize: none;
  background: transparent;
  color: #333;
  font-size: 14px;
  line-height: 1.5;
  font-family: "Microsoft YaHei", sans-serif;
  overflow-y: scroll;
  scrollbar-width: none;
}

.input-textarea::-webkit-scrollbar {
  display: none;
}

.input-textarea--with-file {
  padding-top: 34px;
}

.input-textarea::placeholder {
  color: #999;
}

.input-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  padding-top: 8px;
}

.clip-icon {
  width: 16px;
  height: 16px;
}

.file-list {
  position: absolute;
  top: 10px;
  left: 12px;
  right: 12px;
  display: flex;
  pointer-events: none;
}

.file-item {
  display: flex;
  align-items: center;
  gap: 8px;
  max-width: min(320px, 100%);
  background: #ffffff;
  border-radius: 8px;
  color: #606266;
  font-size: 12px;
  pointer-events: auto;
}

.file-icon {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  line-height: 1;
}

.file-icon--word {
  background: linear-gradient(135deg, #2f73ff 0%, #1d4ed8 100%);
}

.file-icon--excel {
  background: linear-gradient(135deg, #21a366 0%, #15803d 100%);
}

.file-icon--powerpoint {
  background: linear-gradient(135deg, #ff8a3d 0%, #ea580c 100%);
}

.file-icon--pdf {
  background: linear-gradient(135deg, #ff6b6b 0%, #dc2626 100%);
}

.file-icon--markdown {
  background: linear-gradient(135deg, #64748b 0%, #334155 100%);
}

.file-icon--text {
  background: linear-gradient(135deg, #38bdf8 0%, #0284c7 100%);
}

.file-icon--default {
  background: linear-gradient(135deg, #94a3b8 0%, #64748b 100%);
}

.file-icon span {
  transform: scale(0.9);
}

.file-icon-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.file-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-remove {
  cursor: pointer;
  color: #c0c4cc;
  font-size: 14px;
  line-height: 1;
  margin-left: 2px;
}

.file-remove:hover {
  color: #f56c6c;
}

.toolbar {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  padding: 10px 0;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.page-select :deep(.el-select-dropdown) {
  min-width: 320px !important;
  width: auto !important;
}

.page-select {
  width: 110px;
  font-size: 13px;
  text-align: center;
  border: gray 1px solid;
  border-radius: 8px;
  --el-input-border-color: transparent !important;
  --el-input-hover-border-color: transparent !important;
  --el-input-focus-border-color: transparent !important;
}
.page-select:hover {
  /* color: #4080ff; */
  border-radius: 8px;
  background-color: #E4E4E7;
}
.page-select :deep(.el-input__wrapper) {
  box-shadow: none !important;
  background: transparent !important;
  border: none !important;
  border-radius: 0;
  padding: 0;
}

.page-select :deep(.el-input__wrapper:hover) {
  background: transparent !important;
  border: none !important;
  box-shadow: none !important;
}

.page-select :deep(.el-input__wrapper.is-focus) {
  background: transparent !important;
  border: none !important;
  box-shadow: none !important;
}

.page-select :deep(.el-input__suffix) {
  display: none !important;
}

.page-select :deep(.el-input__suffix-inner) {
  display: none !important;
}

.page-select :deep(.el-select__caret) {
  display: none !important;
}

.page-select :deep(.el-input__inner) {
  border: none !important;
  background: transparent !important;
  box-shadow: none !important;
}

.page-select :deep(.el-input__wrapper::before),
.page-select :deep(.el-input__wrapper::after) {
  display: none !important;
}

.page-select :deep(.el-select) {
  border: none !important;
  background: transparent !important;
}

.page-select :deep(.el-input) {
  border: none !important;
  background: transparent !important;
}

.page-select :deep(.el-input__wrapper) * {
  border: none !important;
  background: transparent !important;
}

.page-select :deep(*) {
  border: none !important;
  background: transparent !important;
  outline: none !important;
  box-shadow: none !important;
  border-width: 0 !important;
  border-style: none !important;
  text-align: center;
  font-size: 13px;
}



.upload-btn {
  display: flex;
  align-items: center;
  gap: 4px;
  border: gray 1px solid;
  border-radius: 8px;
  background: transparent;
  color: #666;
  font-size: 12px;
  cursor: pointer;
  padding: 4px 8px;
  font-family: "Microsoft YaHei", sans-serif;
}

.upload-btn:hover {
  /* color: #4080ff; */
  border-radius: 8px;
  background-color: #E4E4E7;
}

.upload-trigger {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 0 10px;
  cursor: pointer;
  transition: color 0.2s;
}

.upload-trigger:hover:not(.disabled) {
  color: #4080ff;
}

.upload-trigger.disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.upload-label {
  color: #666;
  font-size: 13px;
  white-space: nowrap;
}

/* 【修改点3】上传附件按钮悬停提示框内容样式 */
/* 蓝色背景、白色文字、圆角 */
.upload-tooltip-content {
  line-height: 1.8;
  font-size: 15px;
  color: #fff;
  background: #409EFF;
  padding: 8px 12px;
  border-radius: 8px;
}

.generate-btn {
  background: transparent;
  border: none;
  padding: 8px;
  cursor: pointer;
  transition: all 0.2s ease;
  display: flex;
  align-items: center;
  justify-content: center;
}

.generate-btn:hover:not(.disabled) {
  transform: scale(1.1);
}

.send-icon {
  width: 28px;
  height: 28px;
  object-fit: contain;
  transition: all 0.2s ease;
}

.generate-btn.disabled {
  cursor: not-allowed;
}

.generate-btn.disabled .send-icon {
  filter: grayscale(100%) opacity(0.4);
}

.cancel-btn {
  height: 28px;
  padding: 0 12px;
  border: 1px solid #f56c6c;
  border-radius: 4px;
  background: white;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  color: #f56c6c;
  font-size: 13px;
  transition: all 0.2s;
}

.cancel-btn:hover {
  background: #f56c6c;
  color: #fff;
}

.cancel-icon {
  width: 30px;
  height: 30px;
}
.loading-dot {
  animation: pulse 1.2s ease-in-out infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.3; }
}
</style>

<!-- 【修改点4】全局样式（非scoped） -->
<!-- el-tooltip的popper通过teleport挂载到body上，scoped样式无法穿透 -->
<!-- 必须用全局样式覆盖Element Plus默认的边框 -->
<style>
/* 通过popper-class="upload-tooltip-popper"精准定位到该提示框 */
/* 隐藏默认边框线，设置蓝色背景和圆角 */
.upload-tooltip-popper {
  /* 设置背景色为蓝色 */
  background: #409EFF !important;
  /* 移除默认边框线（这是白色/黑色框线的来源） */
  border: none !important;
  /* 移除默认阴影，避免视觉干扰 */
  box-shadow: none !important;
  /* 移除轮廓线 */
  outline: none !important;
  /* 圆角边框 */
  border-radius: 8px !important;
}

/* 箭头背景色与蓝色背景融合 */
.upload-tooltip-popper .el-popper__arrow::before {
  background: #409EFF !important;
  border: none !important;
}

/* 隐藏箭头的边框线 */
.upload-tooltip-popper .el-popper__arrow::after {
  display: none !important;
}
</style>