<template>
  <el-card class="chat-card">
    <div ref="chatContainer" class="chat-container">
      <!-- 空状态 -->
      <div
        v-if="chatStore.messages.length === 0"
        class="empty-state"
      >
        <el-empty description="开始对话，生成你的PPT吧！" />
      </div>

      <!-- 消息列表 -->
      <div v-else class="messages">
        <TransitionGroup name="msg-slide">
          <div
            v-for="(message, index) in chatStore.messages"
            :key="index"
            class="message"
            :class="[
              message.role,
              {
                streaming: isStreaming(index),
              }
            ]"
          >
            <!-- =========================
                 消息行
            ========================== -->
            <div
              class="message-row"
              :class="message.role"
            >
              <!-- assistant 左侧头像 -->
              <div
                v-if="message.role !== 'user'"
                class="side-avatar"
              >
                <img
                  :src="getRoleIcon(message.role)"
                  :alt="getRoleName(message.role)"
                  class="role-avatar"
                />

                <span
                  v-if="isStreaming(index)"
                  class="streaming-indicator"
                ></span>
              </div>

              <!-- 内容区域 -->
              <div
                class="message-content-wrapper"
                :class="message.role"
              >
                <!-- =========================
                     用户消息
                ========================== -->
                <template v-if="message.role === 'user'">
                  <div class="message-content user-content">
                    <div
                      v-html="renderMarkdown(message.content)"
                      class="markdown-body"
                    ></div>
                  </div>
                </template>

                <!-- =========================
                     assistant消息
                ========================== -->
                <template v-else>
                  <!-- 思考过程 -->
                  <div
                    v-if="message.steps && message.steps.length > 0"
                    class="steps-section"
                    :class="{
                      'steps-collapsed': isStepsCollapsed(index)
                    }"
                  >
                    <div
                      class="steps-toggle"
                      @click="toggleStepsCollapse(index)"
                    >
                      <span class="steps-toggle-icon">
                        {{ isStepsCollapsed(index) ? '▶' : '▼' }}
                      </span>

                      <span class="steps-label">
                        思考过程
                      </span>

                      <span
                        v-if="isStreaming(index)"
                        class="streaming-indicator small"
                      ></span>
                    </div>

                    <div class="steps-body">
                      <div
                        v-for="(step, sIdx) in displaySteps(message.steps)"
                        :key="sIdx"
                        class="step-item"
                      >
                        <span class="step-dot"></span>

                        <span
                          class="step-text"
                          v-html="renderMarkdown(step.content)"
                        ></span>
                      </div>
                    </div>
                  </div>

                  <!-- assistant正文 -->
                  <div
                    class="message-content assistant-content sliding-window"
                    :class="{
                      'window-streaming': isStreaming(index)
                    }"
                  >
                    <div
                      v-if="message.content"
                      v-html="renderMarkdown(message.content)"
                      class="markdown-body"
                    ></div>

                    <div
                      v-else-if="isStreaming(index)"
                      class="thinking-placeholder"
                    >
                      <span class="thinking-dots">
                        正在思考
                      </span>

                      <span class="thinking-anim">
                        ...
                      </span>
                    </div>

                    <!-- 流式渐变遮罩 -->
                    <div
                      v-if="isStreaming(index)"
                      class="sliding-gradient-mask"
                    ></div>
                  </div>
                </template>
              </div>

              <!-- user 右侧头像 -->
              <div
                v-if="message.role === 'user'"
                class="side-avatar"
              >
                <img
                  :src="getRoleIcon(message.role)"
                  :alt="getRoleName(message.role)"
                  class="role-avatar"
                />

              </div>
            </div>
          </div>
        </TransitionGroup>
      </div>
    </div>
  </el-card>
</template>

<script setup lang="ts">
import { ref, watch, nextTick, reactive } from 'vue'
import { useChatStore } from '@/stores/chat'
import MarkdownIt from 'markdown-it'
import { storeToRefs } from 'pinia'

import assistantIcon from '@/assets/assistant.png'
import userIcon from '@/assets/user.png'

const chatStore = useChatStore()

const {
  slidePreviews,
  isGenerating,
  messages
} = storeToRefs(chatStore)

const chatContainer = ref<HTMLElement | null>(null)

/* =========================
   思考过程折叠状态
========================= */

const collapsedStepsMap = reactive(new Set<number>())

/* =========================
   Markdown
========================= */

const md = new MarkdownIt({
  html: true,
  linkify: true,
  typographer: true,
  breaks: true,
})

function renderMarkdown(content: string): string {
  if (!content) return ''
  return md.render(content)
}

/* =========================
   角色信息
========================= */

function getRoleIcon(role: string): string {
  const icons: Record<string, string> = {
    user: userIcon,
    assistant: assistantIcon,
    system: assistantIcon,
    tool: assistantIcon,
  }

  return icons[role] || assistantIcon
}

function getRoleName(role: string): string {
  const names: Record<string, string> = {
    user: '用户',
    assistant: '助手',
    system: '系统',
    tool: '工具',
  }

  return names[role] || role
}

/* =========================
   流式状态
========================= */

function isStreaming(index: number): boolean {
  if (!chatStore.isGenerating) return false

  const msg = chatStore.messages[index]

  if (!msg) return false

  return (
    msg.role === 'assistant' &&
    index === chatStore.messages.length - 1
  )
}

/* =========================
   思考过程折叠
========================= */

function isStepsCollapsed(index: number): boolean {
  return collapsedStepsMap.has(index)
}

function toggleStepsCollapse(index: number) {
  if (collapsedStepsMap.has(index)) {
    collapsedStepsMap.delete(index)
  } else {
    collapsedStepsMap.add(index)
  }
}

/* =========================
   只展示最近3条思考
========================= */

function displaySteps(
  steps: Array<{ content: string }>
) {
  if (steps.length <= 3) return steps

  return steps.slice(-3)
}

/* =========================
   自动滚动到底部
========================= */

watch(
  () => chatStore.messages,
  async () => {
    await nextTick()

    if (chatContainer.value) {
      chatContainer.value.scrollTop =
        chatContainer.value.scrollHeight
    }
  },
  { deep: true }
)
</script>

<style scoped>
/* =========================
   外层
========================= */

.chat-card {
  height: 100%;
  display: flex;
  flex-direction: column;
  background-color: #f7f8fa;
  border: none;
  box-shadow: none;
}

.chat-card :deep(.el-card__body) {
  flex: 1;
  display: flex;
  flex-direction: column;
  padding: 0;
  background: transparent;
  min-height: 0;
}

.chat-container {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
  min-height: 0;
  background: transparent;
}

.empty-state {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
}

/* =========================
   消息列表
========================= */

.messages {
  display: flex;
  flex-direction: column;
  gap: 24px;
}

/* =========================
   单条消息
========================= */

.message {
  width: 100%;
  position: relative;
}

/* =========================
   消息行布局
========================= */

.message-row {
  display: flex;
  align-items: flex-start;
  width: 100%;
  gap: 14px;
}

/* 用户靠右 */

.message-row.user {
  justify-content: flex-end;
}

/* assistant靠左 */

.message-row.assistant {
  justify-content: flex-start;
}

/* =========================
   头像区域
========================= */

.side-avatar {
  width: 52px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.role-avatar {
  width: 45px;
  height: 45px;
  border-radius: 50%;
  object-fit: cover;
}

.role-name {
  font-size: 12px;
  color: #7b8794;
}

/* =========================
   内容区域
========================= */

.message-content-wrapper {
  min-width: 0;
  display: flex;
  flex-direction: column;
}

/* 用户消息最大80% */

.message-content-wrapper.user {
  max-width: 80%;
}

/* assistant固定100% */

.message-content-wrapper.assistant {
  flex: 1;
  width: 100%;
}

/* =========================
   用户消息
========================= */

.user-content {
  background: #ffffff;
  /* border: 1px solid #e5e7eb; */
  border-radius: 14px;
  padding: 11px 18px;
  line-height: 1.7;
  box-shadow: 0 1px 2px rgba(0,0,0,0.04);
}

/* =========================
   assistant消息
========================= */

.assistant-content {
  width: 100%;
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 14px;
  padding: 16px 20px;
  line-height: 1.75;
  box-shadow: 0 1px 3px rgba(0,0,0,0.05);
  position: relative;
  overflow: hidden;
}

/* =========================
   assistant流式状态
========================= */

.message.streaming .assistant-content {
  animation: subtle-breathe 2s ease-in-out infinite;
}

@keyframes subtle-breathe {
  0%, 100% {
    box-shadow:
      0 1px 3px rgba(0,0,0,0.05);
  }

  50% {
    box-shadow:
      0 4px 14px rgba(64,158,255,0.12);
  }
}

/* =========================
   思考过程
========================= */

.steps-section {
  margin-bottom: 10px;
  border: 1px solid #eef2f7;
  border-radius: 10px;
  overflow: hidden;
  background: #fafbfc;
}

.steps-toggle {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  cursor: pointer;
  user-select: none;
  font-size: 13px;
  color: #8899aa;
  transition: background-color 0.2s;
}

.steps-toggle:hover {
  background: #f3f5f7;
}

.steps-toggle-icon {
  font-size: 10px;
  color: #9bb0d0;
}

.steps-label {
  font-weight: 500;
  color: #667788;
}

.steps-section.steps-collapsed .steps-body {
  max-height: 0;
  opacity: 0;
  overflow: hidden;
  transition:
    max-height 0.3s ease,
    opacity 0.2s ease;
}

.steps-section:not(.steps-collapsed) .steps-body {
  max-height: 600px;
  opacity: 1;
  transition:
    max-height 0.4s ease,
    opacity 0.3s ease;
}

.step-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 12px 6px 16px;
  font-size: 13px;
  line-height: 1.6;
  color: #5f6b7a;
}

.step-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #b4c6e7;
  margin-top: 7px;
  flex-shrink: 0;
}

.step-text {
  flex: 1;
}

.step-text :deep(p) {
  margin: 0;
}

/* =========================
   流式指示器
========================= */

.streaming-indicator {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #409eff;
  animation: pulse-dot 1.2s infinite;
}

.streaming-indicator.small {
  width: 5px;
  height: 5px;
}

@keyframes pulse-dot {
  0%,100% {
    opacity: 1;
    transform: scale(1);
  }

  50% {
    opacity: 0.3;
    transform: scale(0.7);
  }
}

/* =========================
   流式渐变遮罩
========================= */

.sliding-window.window-streaming {
  padding-bottom: 28px;
}

.sliding-gradient-mask {
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  height: 52px;

  background: linear-gradient(
    to bottom,
    rgba(255,255,255,0) 0%,
    rgba(255,255,255,0.7) 45%,
    rgba(255,255,255,1) 100%
  );

  pointer-events: none;
}

.sliding-gradient-mask::after {
  content: '';
  position: absolute;
  bottom: 10px;
  left: 0;
  right: 0;
  height: 2px;

  background: linear-gradient(
    90deg,
    transparent 0%,
    #409eff 50%,
    transparent 100%
  );

  animation: shimmer-line 2s ease-in-out infinite;
}

@keyframes shimmer-line {
  0% {
    transform: translateX(-100%);
    opacity: 0;
  }

  30% {
    opacity: 1;
  }

  70% {
    opacity: 1;
  }

  100% {
    transform: translateX(100%);
    opacity: 0;
  }
}

/* =========================
   thinking状态
========================= */

.thinking-placeholder {
  color: #a0acb8;
  font-size: 14px;
  padding: 4px 0;
}

.thinking-anim {
  display: inline-block;
  width: 1.2em;
  overflow: hidden;
  animation: thinking-dots 1.4s steps(3,end) infinite;
}

@keyframes thinking-dots {
  0% {
    width: 0;
  }

  33% {
    width: 0.4em;
  }

  66% {
    width: 0.8em;
  }

  100% {
    width: 1.2em;
  }
}

/* =========================
   Markdown
========================= */

.markdown-body {
  word-wrap: break-word;
}

.markdown-body :deep(pre) {
  background: #f6f8fa;
  padding: 14px;
  border-radius: 10px;
  overflow-x: auto;
}

.markdown-body :deep(code) {
  background: #f3f4f6;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 0.9em;
}

.markdown-body :deep(pre code) {
  background: transparent;
  padding: 0;
}

/* =========================
   TransitionGroup动画
========================= */

.msg-slide-enter-active {
  transition:
    opacity 0.35s ease,
    transform 0.35s ease;
}

.msg-slide-enter-from {
  opacity: 0;
  transform: translateY(12px);
}

.msg-slide-enter-to {
  opacity: 1;
  transform: translateY(0);
}

.msg-slide-leave-active {
  transition: opacity 0.2s ease;
}

.msg-slide-leave-to {
  opacity: 0;
}

.msg-slide-move {
  transition: transform 0.3s ease;
}

/* =========================
   滚动条
========================= */

.chat-container::-webkit-scrollbar {
  width: 8px;
}

.chat-container::-webkit-scrollbar-track {
  background: #f3f4f6;
  border-radius: 4px;
}

.chat-container::-webkit-scrollbar-thumb {
  background: #c8cdd4;
  border-radius: 4px;
}

.chat-container::-webkit-scrollbar-thumb:hover {
  background: #b0b6be;
}
</style>