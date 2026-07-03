<template>
  <div class="home-container">
    <!-- 阶段1：初始空状态 - 居中输入界面 -->
    <div v-if="uiPhases === 'initial'" class="centered-layout">
      <div class="centered-content">
          <div class="centered-body">
            <div class="home-header">
            <h1 class="title">
              <img class="title-logo" :src="logoIcon" alt="PPT生成" /> PPT生成
            </h1>
            <p class="subtitle">AI驱动，一键生成专业级演示文稿！</p>
          </div>
        <!-- <div class="generate-header">
           <span >⭐只需要输入想法，AI为你构建完整演示文档</span>
            <ChatInput />
        </div> -->
          </div>
          <div class="ppt-generate-container">
            <!-- 标题栏（星星图标） -->
            <div class="generate-title">
              <img class="generate-title-icon" :src="pptGenerateLogo" alt="PPT生成" />
              <span>只需输入想法，AI为你构建完整演示文稿</span>
            </div>
            <ChatInput />
    
            <!-- <div class="input-wrapper">
              <textarea
                v-model="pptPrompt"
                type="text"
                class="ppt-input"
                placeholder="请输入PPT的主题和需求。例如，生成一份10页的季度工作汇报ppt。"
                maxlength="2000"
              />
            </div>
            <div class="toolbar">
                <div class="toolbar-left">
    
                    <el-select v-model="settings.numPages" size="small" class="page-select">
                      <el-option label="自动页数" value="auto" />
                      <el-option
                        v-for="i in 30"
                        :key="i"
                        :label="`${i}页`"
                        :value="String(i)"
                      />
                    </el-select>
                  </div>
                  <div class="toolbar-right">
                    <button class="upload-btn" @click="handleUpload">
                        <img :src="accessory" alt="附件" class="clip-icon" />
                        上传附件
                      </button>
                      <button class="generate-btn" @click="handleGenerate">立即生成</button>
                  </div>
                
              </div> -->
          </div>
           
      </div>
    </div>

    <!-- 阶段2：有聊天但无预览 - 居中聊天+输入 -->
    <div v-else-if="uiPhases === 'chatting'" class="centered-layout">
      <div class="centered-chat-content">
        <div class="centered-chat-messages">
          <ChatMessages />
        </div>
        <div class="centered-chat-input">
          <ChatInput />
        </div>
      </div>
    </div>

    <!-- 阶段3：有预览 - 左右分栏 -->
    <div v-else class="split-layout">

      <!-- 左右分栏 -->
      <div class="main-content">
        <div class="left-panel">
          <div class="template-header">
            <span class="template-header-name">自由生成</span>
          </div>
          <div class="chat-area">
            <ChatMessages />
          </div>
          <div class="input-area">
            <ChatInput />
          </div>
        </div>

        <transition name="slide-preview">
          <div class="preview-area">
            <SlidePreview :previews="slidePreviews" :is-generating="isGenerating" />
          </div>
        </transition>
      </div>
    </div>

    <!-- 排队弹窗 -->
    <QueueDialog />
  </div>
</template>

<script setup lang="ts">
    import {
        onMounted,
        computed,
        ref
    } from 'vue'
    import {
        storeToRefs
    } from 'pinia'
    import {
        useChatStore
    } from '@/stores/chat'
    import ChatMessages from '@/components/ChatMessages.vue'
    import ChatInput from '@/components/ChatInput.vue'
    import SlidePreview from '@/components/SlidePreview.vue'
    import QueueDialog from '@/components/QueueDialog.vue'
    import logoIcon from '@/assets/icons/logo.png'
    import pptGenerateLogo from '@/assets/icons/ppt生成logo.png'
    // import accessory from '@/assets/accessory.png'
    const chatStore = useChatStore()
    const {
        slidePreviews,
        isGenerating,
        messages
    } = storeToRefs(chatStore)

    // 三阶段渐进式UI状态
    type UIPhase = 'initial' | 'chatting' | 'previewing'
    const uiPhases = computed < UIPhase > (() => {
        console.log("messages.value.length", messages.value.length, slidePreviews.value.length)
        if (messages.value.length === 0) return 'initial'
        if (slidePreviews.value.length === 0) return 'chatting'
        return 'previewing'
    })
    const settings = ref({
        numPages: 'auto',
        convertType: 'freeform',
        template: 'ai',
    })

    onMounted(() => {
        // 加载模板列表
        chatStore.loadTemplates()
        // 每次进入页面时重置模型和页数选择
        chatStore.currentModel = 'GLM-5.1'
        chatStore.numPages = 'auto'
    })
</script>

<style scoped>
    /* ============ 全局容器 ============ */
    
    .home-container {
        height: calc(100% - 40px);
        display: flex;
        flex-direction: column;
        background: #f5f5f5;
        overflow: hidden;
    }
    
    .subtitle {
        font-size: 18px;
        color: #111;
        line-height: 1.2;
        margin-left: 15px;
    }
    
    .title {
        font-size: 35px;
        /* margin-bottom: 12px; */
        font-weight: 700;
        display: flex;
        align-items: center;
        justify-content: center;
        color: #000;
        line-height: 1;
    }
    
    .title-logo {
        width: 88px;
        height: 70px;
        /* margin-right: 12px; */
        margin-bottom: 30px;
        object-fit: contain;
    }
    
    .home-header {
        text-align: center;
        margin-bottom: 60px;
    }
    
    .generate-header {
        width: 100%;
    }
    
    .ppt-generate-container {
        background: linear-gradient(135deg, #fff 0%, #e8ebff 100%);
        border-radius: 16px;
        padding: 20px;
        width: 110%;
        /* margin: 0 auto; */
        box-sizing: border-box;
        flex-shrink: 0;
    }
    /* 标题栏样式 */
    
    .generate-title {
        display: flex;
        align-items: center;
        gap: 10px;
        margin-bottom: 16px;
        font-size: 15px;
        color: #333;
        font-family: "Microsoft YaHei", sans-serif;
    }
    
    .generate-title-icon {
        width: 24px;
        height: 24px;
        object-fit: contain;
    }
    
    /* 输入框容器 - 白色背景+蓝色边框 */
    
    .input-wrapper {
        background: #ffffff;
        border: 1px solid #4080FF;
        border-radius: 8px;
        padding: 8px 12px;
        position: relative;
        height: 100px;
        box-sizing: border-box;
    }
    /* 输入框样式 */
    
    .ppt-input {
        width: 100%;
        border: none;
        outline: none;
        font-size: 14px;
        padding: 8px 0;
        color: #333;
        box-sizing: border-box;
        font-family: "Microsoft YaHei", sans-serif;
        height: 100%;
    }
    
    .ppt-input::placeholder {
        color: #999;
    }
    /* 按钮区域 */
    
    .input-actions {
        right: 12px;
        top: 50%;
        /* transform: translateY(-50%); */
        display: flex;
        align-items: center;
        /* gap: 12px; */
        margin-top: 10px;
        float: right;
    }
    
    .page-select {
        width: 110px;
    }
    /* 上传附件按钮 */
    
    .upload-btn {
        display: flex;
        align-items: center;
        gap: 4px;
        border: none;
        background: transparent;
        font-size: 14px;
        color: #666;
        cursor: pointer;
        padding: 4px 8px;
        font-family: "Microsoft YaHei", sans-serif;
    }
    
    .upload-btn:hover {
        color: #4080FF;
    }
    
    .clip-icon {
        width: 16px;
        height: 16px;
        position: relative;
        color: #666;
    }
    
    .upload-btn:hover .clip-icon::before,
    .upload-btn:hover .clip-icon::after {
        background-color: #4080FF;
    }
    /* 立即生成按钮 - 蓝色背景+白色文字 */
    
    .generate-btn {
        background: #4080FF;
        color: #ffffff;
        border: none;
        border-radius: 4px;
        padding: 6px 16px;
        font-size: 14px;
        cursor: pointer;
        transition: background-color 0.2s;
        font-family: "Microsoft YaHei", sans-serif;
    }
    
    .generate-btn:hover {
        background: #1677ff;
    }
    
    .toolbar {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 10px 16px;
        border-top: 1px solid #f0f0f0;
        flex-shrink: 0;
    }
    
    .toolbar-left {
        display: flex;
        align-items: center;
        gap: 8px;
    }
    
    .toolbar-right {
        display: flex;
        align-items: center;
        gap: 8px;
    }
    /* ============ 阶段1：居中布局 ============ */
    
    .centered-layout {
        height: 100vh;
        display: flex;
        align-items: center;
        justify-content: center;
        background-color: #f5f7fa;
    }
    
    .centered-content {
        display: flex;
        flex-direction: column;
        align-items: center;
        width: 780px;
        max-width: 92vw;
        height: 75vh;
        max-height: 75vh;
    }
    
    .centered-body {
        flex: 1;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        min-height: 0;
    }
    
    .centered-content :deep(.input-box) {
        width: 100%;
        /* min-height: 33vh; */
    }
    
    /* 阶段2：居中聊天内容 */
    
    .centered-chat-content {
        display: flex;
        flex-direction: column;
        width: 780px;
        max-width: 92vw;
        height: 90vh;
        max-height: 90vh;
    }
    
    .centered-chat-messages {
        flex: 1;
        min-height: 0;
        overflow: hidden;
    }
    
    .centered-chat-input {
        flex-shrink: 0;
        margin-top: 16px;
    }
    
    .centered-chat-input :deep(.input-box) {
        width: 100%;
    }
    
    /* 头部栏（与模板生成页统一） */
    .template-header {
        padding: 10px 16px;
        background: #fff;
        border-bottom: 1px solid #e8e8e8;
        display: flex;
        align-items: center;
        gap: 6px;
        flex-shrink: 0;
    }
    .template-header-name {
        color: #0067de;
        font-weight: 600;
        font-size: 14px;
    }
    /* ============ 标题样式 ============ */
    
    .centered-title-row {
        display: flex;
        align-items: center;
        gap: 14px;
    }
    
    .centered-logo {
        width: 48px;
        height: 48px;
        flex-shrink: 0;
    }
    
    .centered-title {
        font-size: 40px;
        font-weight: 700;
        color: #2c3e50;
        margin: 0;
        letter-spacing: 2px;
    }
    
    .centered-subtitle {
        font-size: 16px;
        color: #8899aa;
        margin: 0;
    }
    /* ============ 阶段3：左右分栏 ============ */
    
    .split-layout {
        height: 100vh;
        display: flex;
        flex-direction: column;
    }
    
    .header-bar {
        flex-shrink: 0;
        padding: 12px 24px;
        border-bottom: 1px solid #e8e8e8;
        background: #fff;
    }
    
    .header-title-row {
        display: flex;
        align-items: center;
        gap: 10px;
    }
    
    .header-logo {
        width: 28px;
        height: 28px;
        flex-shrink: 0;
    }
    
    .header-title {
        margin: 0;
        font-size: 18px;
        font-weight: 600;
        color: #2c3e50;
    }
    
    .main-content {
        /* flex: 1;
        min-height: 0; */
        display: flex;
        gap: 0;
        overflow: hidden;
        height: 90%;
    }
    
    .left-panel {
        flex: 0 0 50%;
        min-width: 0;
        display: flex;
        flex-direction: column;
        background: #F5F5F5;
        border-right: 1px solid #e8e8e8;
    }
    
    .chat-area {
        flex: 1;
        min-height: 0;
        display: flex;
        flex-direction: column;
    }
    
    .input-area {
        flex-shrink: 0;
        padding: 12px 16px;
        background-color: #f7f8fa;
    }
    
    .input-area :deep(.input-box) {
        box-shadow: none;
        /* border-radius: 10px; */
    }
    
    .preview-area {
        flex: 0 0 50%;
        min-width: 0;
        display: flex;
        flex-direction: column;
        background: #F5F5F5;
    }
    /* ============ 预览区域过渡动画 ============ */
    
    .slide-preview-enter-active {
        transition: all 0.4s cubic-bezier(0.4, 0, 0.2, 1);
    }
    
    .slide-preview-leave-active {
        transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
    }
    
    .slide-preview-enter-from {
        opacity: 0;
        transform: translateX(40px);
    }
    
    .slide-preview-leave-to {
        opacity: 0;
        transform: translateX(40px);
    }
    /* ============ 响应式 ============ */
    
    @media (max-width: 1200px) {
        .main-content {
            flex-direction: column;
        }
        .left-panel {
            flex: 0 0 100%;
        }
        .preview-area {
            flex: 0 0 100%;
            min-height: 400px;
            max-height: 500px;
        }
    }
    
    @media (max-width: 768px) {
        .centered-title {
            font-size: 28px;
        }
        .centered-subtitle {
            font-size: 14px;
        }
        .centered-content,
        .centered-chat-content {
            max-width: 96vw;
        }
        .header-title {
            font-size: 16px;
        }
    }
</style>