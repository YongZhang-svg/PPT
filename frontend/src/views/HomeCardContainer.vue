<template>
  <div class="app-container">
    <!-- 左侧悬浮导航 -->
    <div class="sidebar">
      <div
        v-for="item in navList"
        :key="item.key"
        class="sidebar-item"
        :class="{
          active: currentActiveKey === item.key,
          disabled: item.disabled
        }"
        @click="!item.disabled && handleNavClick(item.key)"
        :style="{ cursor: item.disabled ? 'not-allowed' : 'pointer' }"
      >
        <span class="icon-wrapper">
          <img class="icon" :src="currentActiveKey === item.key ? item.chooseIcon : item.icon" :alt="item.label" />
        </span>
        <span class="label">{{ item.label }}</span>
        <!-- 个人空间后台任务数小标与悬浮窗 -->
        <template v-if="item.key === 'portfolio'">
          <span
            v-if="pendingTaskCount > 0"
            class="task-badge"
            @click.stop="toggleTooltip()">{{ pendingTaskCount }}</span>
          <div
            v-if="showTooltip && pendingTaskCount > 0"
            class="task-tooltip"
          >
            {{ pendingTaskCount }}个PPT生成中
            <img :src="resumeIcon" class="tooltip-spinner" />
            <span class="tooltip-close" @click.stop="hideTooltip()">×</span>
          </div>
        </template>
      </div>
    </div>

    <!-- 右侧内容区域 -->
    <div class="content-area">
         <div v-if="currentActiveKey !== 'home'"
           class="goback-link"
           @click="goback()"> &lt {{text}}</div>
      <!-- 首页 -->
      <div v-if="currentActiveKey === 'home'" class="home-page">
        <div class="home-header">
          <h1 class="title">
            <img class="title-logo" :src="logoIcon" alt="PPT生成" /> PPT生成
          </h1>
          <p class="subtitle">AI驱动，一键生成专业级演示文稿！</p>
        </div>

        <div class="card-container">
          <!-- 自由生成卡片 -->
          <div class="card free-generate-card" @mouseenter="showBtn('free')" @mouseleave="hideBtn" @click="handleCardClick('freeGenerate')">
            <div class="card-icon-wrap">
              <img class="card-icon" :src="freeModuleIcon" alt="自由生成模块" />
            </div>
            <h2 class="card-title">自由生成</h2>
            <p class="card-desc">无预设模板，基于AI理解。从零开始构建。</p>
            <div class="card-img-placeholder">
              <img class="card-home-ai-img" :src="aiHomeIcon" alt="AI首页" />
            </div>
            <div
              v-if="hoveredCard === 'free'"
              class="start-link"
            >
              立即开始 <span class="arrow">›</span>
            </div>
          </div>

          <!-- 模板生成卡片 -->
          <div class="card template-generate-card" @mouseenter="showBtn('template')" @mouseleave="hideBtn" @click="handleCardClick('templateGenerate')">
            <div class="card-icon-wrap">
              <img class="card-icon" :src="templateModuleIcon" alt="模板生成模块" />
            </div>
            <h2 class="card-title">模板生成</h2>
            <p class="card-desc">使用公共模板或个人预设模板，快速生成高质量内容</p>
            <div class="card-template-list">
             <img class="card-home-mb-img" :src="templateIcon" alt="模板生成首页" />
             <img class="card-home-mb-img" :src="templateIcon1" alt="个人模板生成首页" />
            </div>
            <div
              v-if="hoveredCard === 'template'"
              class="start-link"
            >
              立即开始 <span class="arrow">›</span>
            </div>
          </div>

          <!-- 个人空间卡片 -->
          <div class="card portfolio-card" @mouseenter="showBtn('portfolio')" @mouseleave="hideBtn" @click="handleCardClick('portfolio')">
            <div class="card-icon-wrap">
              <img class="card-icon" :src="portfolioIcon" alt="个人空间模块" />
            </div>
            <h2 class="card-title">个人空间</h2>
            <p class="card-desc">管理历史生成的ppt,支持二次编辑和复用</p>
            <div class="card-template-list">
             <img class="card-portfolio-mb-img" :src="portfolioTemplateIcon" alt="个人空间首页" />
            </div>
            <div
              v-if="hoveredCard === 'portfolio'"
              class="start-link"
            >
              立即开始 <span class="arrow">›</span>
            </div>
          </div>
        </div>
      </div>

      <!-- 自由生成页面 -->
      <div v-if="currentActiveKey === 'freeGenerate'" class="page-view">
        <FreeGenerateCard ref="freeGenerateRef"/>
      </div>

      <!-- 模板生成页面 -->
      <div v-if="currentActiveKey === 'templateGenerate'" class="page-view">
        <TemplateGenerateCard 
        @isChatOpenChange="handleisChatOpenChange"/>
      </div>

      <!-- 个人空间页面 -->
      <div v-if="currentActiveKey === 'portfolio'">
        <PortfolioCard @navigate="handleNavigate"/>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
    import {
        ref,
        computed,
        onMounted,
        onUnmounted,
        watch
    } from 'vue'
    import {
        storeToRefs
    } from 'pinia'
    import FreeGenerateCard from '@/views/FreeGenerateCard.vue'
    import TemplateGenerateCard from '@/views/TemplateGenerateCard.vue'
    import PortfolioCard from '@/views/PortfolioCard.vue'
    import {
        useChatStore
    } from '@/stores/chat'
    import { getRunningCount } from '@/api/presentation'
    import homeIcon from '@/assets/icons/首页.png'
    import chooseHomeIcon from '@/assets/icons/首页白色.png'
    import freeGenerateIcon from '@/assets/icons/自由生成.png'
     import chooseFreeGenerateIcon from '@/assets/icons/自由生成模块.png'
    
    import templateGenerateIcon from '@/assets/icons/模板生成.png'
    import chooseTemplateGenerateIcon from '@/assets/icons/模板生成模块.png'
    import portfolioNavIcon from '@/assets/icons/个人空间.png'
    import choosePortfolioNavIcon from '@/assets/icons/个人空间模块.png'
    import logoIcon from '@/assets/icons/logo.png'
    import freeModuleIcon from '@/assets/icons/自由生成模块.png'
    import aiHomeIcon from '@/assets/icons/AI首页.jpg'
    import templateModuleIcon from '@/assets/icons/模板生成模块.png'
    import publicTemplateIcon from '@/assets/icons/公共模板.png'
    import templateIcon from '@/assets/icons/模板生成首页.png'
    import templateIcon1 from '@/assets/icons/模板生成首页1.png'
    import portfolioIcon from '@/assets/icons/个人空间模块.png'
    import personalTemplateIcon from '@/assets/icons/个人模板.png'
    import portfolioTemplateIcon from '@/assets/icons/个人空间首页.png'
    import resumeIcon from '@/assets/icons/缓冲.png'
    import { ElMessage } from 'element-plus'

    const freeGenerateRef = ref()
    const text = ref('')
    const showTooltip = ref(false)
    const chatStore = useChatStore()
    const {
        slidePreviews,
        isGenerating,
        pendingResume,
        pendingTaskCount,
        messages
    } = storeToRefs(chatStore)

    // 有后台任务时默认显示悬浮窗
    watch(pendingTaskCount, (count) => {
        if (count > 0) {
            showTooltip.value = true
        }
    })
    type UIPhase = 'initial' | 'chatting' | 'previewing'
    const uiPhase = computed < UIPhase > (() => {
        if (messages.value.length === 0) return 'initial'
        if (slidePreviews.value.length === 0) return 'chatting'
        return 'previewing'
    })
    // 有 pendingResume 时不禁用（让用户能点击导航）
    const navList = computed(() => {
        return [{
            key: 'home',
            label: '首页',
            icon: homeIcon,
            chooseIcon: chooseHomeIcon,
            disabled: false
        }, {
            key: 'freeGenerate',
            label: '自由生成',
            icon: freeGenerateIcon,
            chooseIcon: chooseFreeGenerateIcon,
            disabled: false
        }, {
            key: 'templateGenerate',
            label: '模板生成',
            icon: templateGenerateIcon,
            chooseIcon: chooseTemplateGenerateIcon,
            disabled: false
        }, {
            key: 'portfolio',
            label: '个人空间',
            icon: portfolioNavIcon,
            chooseIcon: choosePortfolioNavIcon,
            disabled: false
        }]
    })

    const currentActiveKey = ref('home')
    const hoveredCard = ref('')
    const isChatOpen = ref(false)
    // 记录从哪个页面导航过来，用于返回
    const previousPage = ref('home')

    const handleNavClick = async (key: string) => {
        if(key === 'freeGenerate'){
            text.value='自由生成'
        }else if (key === 'templateGenerate'){
            text.value='模板库'
        }else if (key === 'portfolio'){
            text.value='个人空间'
        }
        isChatOpen.value = false
        chatStore.clearChat()
        currentActiveKey.value = key
    }

    const showBtn = (cardKey: string) => {
        hoveredCard.value = cardKey
    }

    const hideBtn = () => {
        hoveredCard.value = ''
    }

    const handleCardClick = async (pageKey: string) => {
        const targetItem = navList.value.find(item => item.key === pageKey)
        if (pageKey === 'portfolio' || (targetItem && !targetItem.disabled)) {
            currentActiveKey.value = pageKey
        }
        if(pageKey === 'freeGenerate'){
            text.value='自由生成'
            chatStore.clearChat()
        }else if (pageKey === 'templateGenerate'){
            text.value='模板库'
            chatStore.clearChat()
        }else if (pageKey === 'portfolio'){
            text.value='个人空间'
        }
    }

     const goback = () => {
        console.log("uiPhase",uiPhase.value,isChatOpen.value)
        if(currentActiveKey.value === 'freeGenerate'){
            if(uiPhase.value === 'initial'){
                currentActiveKey.value = 'home'
            } else if (previousPage.value === 'portfolio') {
                // 从个人空间查看进度跳转来的，返回个人空间
                currentActiveKey.value = 'portfolio'
                text.value = '个人空间'
                chatStore.clearChat()
                return
            }
            text.value='自由生成'
        }else if (currentActiveKey.value === 'templateGenerate'){
            if((uiPhase.value === 'chatting'||uiPhase.value ==='initial') && !isChatOpen.value){
                currentActiveKey.value = 'home'
            }
            text.value='模板库'
        }else if (currentActiveKey.value === 'portfolio'){
            currentActiveKey.value = 'home'
        }
       chatStore.clearChat()
    }

    const handleisChatOpenChange = (newIsOpenChat: boolean)=> {
        console.log("newIsOpenChat",newIsOpenChat)
        if(newIsOpenChat){
            console.log("newIsOpenChat",newIsOpenChat)
            text.value='模板生成'
        }
        isChatOpen.value= newIsOpenChat
    }

    // 从 Portfolio 跳转到生成页面
    function handleNavigate(page: string) {
        previousPage.value = currentActiveKey.value
        currentActiveKey.value = page
    }

    function hideTooltip() {
        showTooltip.value = false
    }
    function toggleTooltip() {
        showTooltip.value = !showTooltip.value
    }

    // 应用挂载时，静默检测运行中任务
    onMounted(async () => {
        const resumed = await chatStore.tryResumeTask()
        if (resumed) {
            console.log('Found pending task, resume banner shown on home page')
        }
        // 同步首页任务计数：检查每个 runningTask 的真实后端状态
        syncRunningCount()
        // 启动轮询：每15秒同步一次后台任务数
        startPolling()
    })

    onUnmounted(() => {
        stopPolling()
    })

    let pollingTimer: ReturnType<typeof setInterval> | null = null

    function startPolling() {
        stopPolling()
        pollingTimer = setInterval(() => {
            syncRunningCount()
        }, 15000)
    }

    function stopPolling() {
        if (pollingTimer !== null) {
            clearInterval(pollingTimer)
            pollingTimer = null
        }
    }

    // 每次进入首页时刷新任务计数（从其他页面导航回来时）
    watch(currentActiveKey, (newKey) => {
        if (newKey === 'home') {
            syncRunningCount()
        }
    })

    // 同步首页运行中任务计数（使用轻量 running-count 接口）
    async function syncRunningCount() {
        try {
            const loginName = chatStore.loginName || 'shanghai'
            const resp = await getRunningCount(loginName)
            const backendCount = resp.count ?? 0
            console.log(`Home sync: backend running count = ${backendCount}, local = ${chatStore.runningTaskIds.length}`)

            if (backendCount === 0) {
                // 所有任务已结束，清空本地状态
                chatStore.runningTaskIds.forEach(id => chatStore.clearRunningTask(id))
                // 无任务时停止轮询
                stopPolling()
            } else if (chatStore.runningTaskIds.length !== backendCount) {
                // 本地计数与实际不符，以后端为准直接更新横幅计数
                // 保留 runningTaskIds 供个人空间同步时逐个核对
                chatStore.$patch({
                    pendingTaskCount: backendCount,
                    pendingResume: true
                })
            }
        } catch (e) {
            console.warn('Home sync: failed to get running count', e)
        }
    }

    // 新任务开始时重新启动轮询
    watch(isGenerating, (val) => {
        if (val) {
            startPolling()
        }
    })
</script>

<style scoped>
    * {
        margin: 0;
        padding: 0;
        box-sizing: border-box;
    }

    .app-container {
        display: flex;
        width: 100vw;
        height: 100vh;
        background-color: #f7f8fa;
        position: relative;
    }

    /* 左侧悬浮框：顶部15% */
    .sidebar {
        width: 60px;
        height: fit-content;
        border-radius: 30px;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.08);
        background-color: #fafafe;
        display: flex;
        flex-direction: column;
        align-items: center;
        padding: 16px 0;
        position: absolute;
        left: 24px;
        top: 30%;
        z-index: 10;
    }

    /* 导航项样式 */
    .sidebar-item {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        margin-bottom: 36px;
        cursor: pointer;
        background: transparent;
        border: none;
        /* 修复：添加相对定位，让提示语正确定位 */
        position: relative;
        padding: 6px 0;
    }
    
    .sidebar-item:last-child {
        margin-bottom: 0;
    }

    .icon-wrapper {
        width: 36px;
        height: 36px;
        border-radius: 50%;
        display: flex;
        background: rgba(128, 128, 128, 0.1);
        align-items: center;
        justify-content: center;
        transition: all 0.25s ease;
        /* background: transparent; */
    }

    .sidebar-item.active .icon-wrapper {
        background: linear-gradient(135deg, #8b5cf63b 0%, #a78bfaa1 100%);
    }

    .icon {
        width: 25px;
        height: 25px;
        object-fit: contain;
        transition: opacity 0.25s ease;
    }

    .sidebar-item.active .icon {
        opacity: 1;
    }

    .label {
        font-size: 11px;
        color: #999;
        margin-top: 6px;
        transition: color 0.25s ease;
    }

    .sidebar-item.active .label {
        color: #8b5cf6 !important;
        font-weight: 500;
    }

    .sidebar-item:not(.disabled):hover .icon-wrapper {
        background: rgba(139, 92, 246, 0.1);
    }

    .sidebar-item:not(.disabled):hover .icon {
        opacity: 0.9;
    }

    .sidebar-item:not(.disabled):hover .label {
        color: #8b5cf6;
    }

    .sidebar-item.disabled .icon-wrapper,
    .sidebar-item.disabled .label {
        pointer-events: none;
    }

    .sidebar-item.disabled .label,
    .sidebar-item.disabled:hover .label {
        color: #999 !important;
    }

    .disabled-tooltip {
        position: absolute;
        left: 70px;
        top: 50%;
        transform: translateY(-50%);
        background: #333;
        color: #fff;
        font-size: 12px;
        padding: 4px 8px;
        border-radius: 4px;
        white-space: nowrap;
        opacity: 0;
        visibility: hidden;
        transition: all 0.2s ease;
        z-index: 999;
    }

    .sidebar-item.disabled:hover .disabled-tooltip {
        opacity: 1;
        visibility: visible;
    }

    /* 个人空间后台任务数小标 */
    .task-badge {
        position: absolute;
        top: 2px;
        right: 2px;
        min-width: 16px;
        height: 16px;
        padding: 0 5px;
        background: #f56c6c;
        color: #fff;
        font-size: 11px;
        line-height: 16px;
        text-align: center;
        border-radius: 8px;
        white-space: nowrap;
        z-index: 20;
    }
    
    /* 个人空间后台任务悬浮提示窗 */
    .task-tooltip {
        position: absolute;
        left: calc(100% + 12px);
        top: 50%;
        transform: translateY(-50%);
        background: linear-gradient(135deg, #e6f4ff, #bae0ff);
        color: #0067de;
        font-size: 13px;
        padding: 8px 16px;
        border-radius: 8px;
        white-space: nowrap;
        z-index: 100;
        box-shadow: 0 4px 12px rgba(0, 103, 222, 0.3);
        display: flex;
        align-items: center;
        gap: 10px;
    }
    /* 小三角箭头 */
    .task-tooltip::before {
        content: '';
        position: absolute;
        right: 100%;
        top: 50%;
        transform: translateY(-50%);
        border: 6px solid transparent;
        border-right-color: #e6f4ff;
    }
    /* 关闭按钮 */
    .tooltip-close {
        cursor: pointer;
        font-size: 16px;
        line-height: 1;
        color: rgba(0, 103, 222, 0.6);
        transition: color 0.2s;
    }
    .tooltip-close:hover {
        color: #0067de;
    }
    /* 旋转图标 */
    .tooltip-spinner {
        width: 16px;
        height: 16px;
        animation: tooltip-spin 1.2s linear infinite;
        flex-shrink: 0;
    }
    @keyframes tooltip-spin {
        to { transform: rotate(360deg); }
    }

    .content-area {
        flex: 1;
        height: 100%;
        margin-left: 84px;
        padding: 40px 60px;
        background-color: #f7f8fa;
         /* overflow-y: hidden; */
         overflow: hidden;
        display: flex;
        flex-direction: column;
    }

    .page-view {
        flex: 1;
        min-height: 0;
        display: flex;
        flex-direction: column;
    }

    .home-page {
        flex: 1;
        display: flex;
        flex-direction: column;
        justify-content: center;
    }

    .home-header {
        text-align: center;
        margin-bottom: 60px;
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

    .subtitle {
        font-size: 18px;
        color: #111;
        line-height: 1.2;
        margin-left: 15px;
    }

    .card-container {
        display: flex;
        justify-content: center;
        gap: 48px;
        flex-wrap: wrap;
    }

    .card {
        width: 300px;
        height: 450px;
        padding: 36px 28px;
        border-radius: 24px;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.06);
        position: relative;
        transition: transform 0.3s ease;
        overflow: hidden;
    }

    .card:hover {
        transform: translateY(-8px);
        cursor: pointer;
    }

    .free-generate-card {
        background: linear-gradient(180deg, #eee9ff 0%, #f7f3ff 100%);
    }

    .template-generate-card {
        background: linear-gradient(180deg, #dce9f8 0%, #f7fbff 100%);
    }

    .portfolio-card {
        background: linear-gradient(180deg, #dcfce7 0%, #f0fdf4 100%);
    }

    .card-corner-icon {
        position: absolute;
        top: 40px;
        right: 32px;
        width: 60px;
        height: 60px;
        /* 预留位置，后续用background-image设置图片 */
    }

    .card-icon-wrap {
        position: absolute;
        top: 38px;
        right: 28px;
    }

    .card-icon {
        width: 54px;
        height: 54px;
        object-fit: contain;
        display: block;
        margin-top: 5px;
    }

    .card-title {
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 24px;
        text-align: center;
        margin-bottom: 42px;
        font-weight: 600;
        color: #333;
        line-height: 1.2;
        min-height: 66px;
    }

    .card-title-with-icon {
        gap: 28px;
    }

    .card-title-icon {
        width: 66px;
        height: 66px;
        object-fit: contain;
        flex-shrink: 0;
    }

    .card-desc {
        font-size: 16px;
        color: #9a9a9a;
        text-align: center;
        margin-bottom: 18px;
        line-height: 1.6;
        min-height: 52px;
    }

    .card-img-placeholder {
        width: calc(100% + 12px);
        height: 150px;
        margin-left: -6px;
        display: flex;
        align-items: center;
        justify-content: center;
        overflow: hidden;
    }

    .card-home-ai-img {
        width: 100%;
        height: 100%;
        object-fit: contain;
        display: block;
    }

    .card-home-mb-img {
        width: 100%;
        height: 100%;
        object-fit: contain;
        display: block;
        padding-top: 15px;
    }
    .card-portfolio-mb-img {
        width: 100%;
        height: 100%;
        object-fit: contain;
        display: block;
    }
    .card-preview {
        width: 100%;
        height: 160px;
        position: relative;
        margin-bottom: 24px;
    }

    .free-preview .preview-screen {
        width: 200px;
        height: 120px;
        background: #fff;
        border-radius: 8px;
        box-shadow: 0 4px 12px rgba(139, 92, 246, 0.15);
        position: relative;
        margin: 0 auto;
        overflow: hidden;
    }

    .preview-header {
        height: 20px;
        background: #f3f4f6;
        display: flex;
        align-items: center;
        padding-left: 8px;
        gap: 6px;
    }

    .preview-dot {
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: #d1d5db;
    }

    .preview-content {
        padding: 12px;
        height: calc(100% - 20px);
        display: flex;
        flex-direction: column;
        gap: 8px;
    }

    .preview-element {
        background: #ede9fe;
        border-radius: 4px;
    }

    .preview-text {
        height: 20px;
        width: 80%;
    }

    .preview-image {
        height: 40px;
        width: 100%;
    }

    .preview-sidebar {
        height: 16px;
        width: 40%;
        margin-left: auto;
    }

    .ai-badge {
        position: absolute;
        top: -8px;
        right: -8px;
        background: linear-gradient(135deg, #8b5cf6 0%, #a78bfa 100%);
        color: #fff;
        font-size: 12px;
        font-weight: 600;
        padding: 4px 10px;
        border-radius: 12px;
        box-shadow: 0 2px 8px rgba(139, 92, 246, 0.3);
    }

    .preview-decoration {
        position: absolute;
        background: rgba(139, 92, 246, 0.1);
        border-radius: 50%;
    }

    .deco-1 {
        width: 32px;
        height: 32px;
        bottom: 8px;
        left: 0;
    }

    .deco-2 {
        width: 20px;
        height: 20px;
        top: 20px;
        right: 10px;
    }

    .deco-3 {
        width: 24px;
        height: 24px;
        bottom: 20px;
        right: 0;
        background: rgba(139, 92, 246, 0.08);
    }

    .card-template-list {
        display: flex;
        flex-direction: column;
        gap: 16px;
        margin: 18px auto 0;
        width: 100%;
        align-items: center;
        justify-content: center;
    }

    .template-item {
        display: flex;
        align-items: center;
        padding: 10px 16px;
        border-radius: 10px;
        cursor: pointer;
        transition: all 0.2s ease;
        border: none;
        min-height: 54px;
    }

    .template-item.public {
        background: rgba(255, 255, 255, 0.68);
    }

    .template-item.personal {
        background: rgba(255, 255, 255, 0.68);
    }

    .template-item:hover {
        transform: translateX(4px);
    }

    .template-icon {
        width: 34px;
        height: 34px;
        object-fit: contain;
        margin-right: 16px;
        flex-shrink: 0;
    }

    .template-name {
        font-size: 16px;
        font-weight: 600;
        color: #333;
        margin-bottom: 4px;
    }

    .template-desc {
        font-size: 12px;
        color: #777;
    }

    .start-link {
        position: absolute;
        bottom: 30px;
        left: 50%;
        transform: translateX(-50%);
        font-size: 14px;
        color: #3b82f6;
        cursor: pointer;
        display: flex;
        align-items: center;
        gap: 6px;
        font-weight: 500;
    }

    .start-link:hover {
        color: #2563eb;
    }

    .arrow {
        font-size: 18px;
    }

    .empty-page {
        width: 100%;
        height: 100%;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        font-size: 20px;
        color: #666;
    }

    .empty-page h2 {
        font-size: 30px;
        margin-bottom: 16px;
    }
    .goback-link {
        position: fixed;
        /* bottom: 35px; */
        /* left: 50%; */
        transform: translateX(-50%);
        font-size: 17px;
        /* color: #2979ff; */
        cursor: pointer;
        display: flex;
        align-items: center;
        gap: 6px;
        top: 10px;
    }
</style>

<style>
.el-message--light-red {
    background-color: #fef2f2 !important;
    border-color: #fecaca !important;
}

.el-message--light-red .el-message__icon {
    color: #dc2626 !important;
}

.el-message--light-red .el-message__content {
    color: #dc2626 !important;
}
</style>
