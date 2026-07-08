<template>
    <div class="template-generate-container">
        <div  v-if="uiPhase === 'chatting' && !isChatOpen" class="template-library-container">
            <!-- 顶部固定标签栏 -->
            <div class="fixed-tab-wrapper">
                <div class="main-tab-group">
                    <div
                        class="main-tab"
                        :class="{ active: activeMainTab === 'public' }"
                        @click="switchMainTab('public')"
                    >
                        公共
                    </div>
                    <div
                        class="main-tab"
                        :class="{ active: activeMainTab === 'personal' }"
                        @click="switchMainTab('personal')"
                    >
                        个人
                    </div>
                </div>
                <div class="sub-tab-outer">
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
                </div>
                </div>
            </div>
        
            <!-- 可滚动卡片列表 -->
            <div class="scrollable-card-wrapper">
                <div class="template-card-list">
                <!-- 增加空状态判断 -->
                <div v-if="filteredTemplates.length === 0" class="empty-tip">
                    暂无该分类下的模板
                </div>
                <div
                    v-else
                    v-for="(template, index) in filteredTemplates"
                    :key="index"
                    class="template-card"
                    @mouseenter="hoveredCardIndex = index"
                    @mouseleave="hoveredCardIndex = -1"
                >
                    <div class="template-cover">
                    <!-- 封面取PPT第一页图片 -->
                    <img :src="template.pptPages[0]" :alt="template.name" />
                    <!-- 悬浮预览按钮 -->
                    <div
                        class="preview-btn"
                        v-show="hoveredCardIndex === index"
                        @click.stop="openPptPreview(template)"
                    ><svg t="1778050713479" class="preview-icon" viewBox="0 0 1024 1024" version="1.1" xmlns="http://www.w3.org/2000/svg" p-id="5613" width="200" height="200">
                        <path d="M512 731.428571c162.377143 0 289.938286-64 386.194286-161.206857l2.486857-2.486857c30.939429-31.158857 42.130286-43.739429 48.64-55.222857-6.436571-12.214857-18.139429-25.526857-44.982857-52.662857l-6.070857-6.070857C802.157714 356.790857 674.084571 292.571429 512 292.571429c-160.914286 0-290.377143 64.658286-387.145143 161.426285C86.454857 492.397714 73.142857 510.171429 73.142857 512c0 1.828571 13.312 19.602286 51.712 58.002286C222.354286 667.428571 350.134857 731.428571 512 731.428571z m0 73.142858c-220.16 0-365.714286-109.714286-438.857143-182.857143C36.571429 585.142857 0 548.571429 0 512s36.571429-73.142857 73.142857-109.714286C146.285714 329.142857 293.156571 219.428571 512 219.428571c220.452571 0 365.714286 109.714286 438.125714 182.857143 35.84 36.059429 73.874286 73.142857 73.874286 109.714286s-37.302857 72.923429-73.874286 109.714286C877.714286 694.857143 732.891429 804.571429 512 804.571429z m0-219.428572a73.142857 73.142857 0 1 0 0-146.285714 73.142857 73.142857 0 0 0 0 146.285714z m0 73.142857a146.285714 146.285714 0 1 1 0-292.571428 146.285714 146.285714 0 0 1 0 292.571428z" fill="#8C8E90" p-id="5614"></path></svg>
                   
                        预览
                    </div>
                    </div>
                    <div class="template-name">{{ template.name }}</div>
                    <div class="template-tag">{{ template.tag }}</div>
                    <div class="template-info">
                    <span><img :src="pageNumIcon" alt="页数" class="template-icon" />{{ template.pageNum }}页</span>
                    <span><img :src="portfolioIcon" alt="个人空间" class="template-icon" />{{ template.createTime }}</span>
                    <button class="btn-use" @click="useTemplate(template)">使用此模板</button>
                    </div>
                </div>
                </div>
                <div class="template-count">共{{ filteredTemplates.length }}个作品</div>
            </div>
        
            <!-- PPT预览弹窗（保留取消/使用模板按钮） -->
            <teleport to="body">
                <div class="ppt-preview-modal" v-if="isPptModalOpen">
                <div class="modal-content">
                    <!-- 弹窗标题 -->
                    <div class="modal-title">{{ currTemplate.name }}</div>
        
                    <!-- 上半部分：PPT大图预览 -->
                    <div class="preview-main">
                    <img
                        :src="currTemplate.pptPages?.[currPage]"
                        class="main-img"
                        :alt="`第${currPage + 1}页`"
                    />
                    <!-- 左右翻页箭头 -->
                    <button
                        class="arrow left-arrow"
                        @click="prevPage"
                        :disabled="currPage === 0"
                    >
                        &lt;
                    </button>
                    <button
                        class="arrow right-arrow"
                        @click="nextPage"
                        :disabled="currPage >= (currTemplate.pptPages?.length ?? 0) - 1"
                    >
                        &gt;
                    </button>
                    </div>
        
                    <!-- 下半部分：横向缩略图列表 -->
                    <div class="thumb-wrap">
                    <div
                        class="thumb-item"
                        :class="{ active: idx === currPage }"
                        v-for="(img, idx) in currTemplate.pptPages ?? []"
                        :key="idx"
                        @click="currPage = idx"
                    >
                        <img :src="img" alt="第{{ idx + 1 }}页缩略图" />
                    </div>
                    </div>
        
                    <!-- 底部按钮（完全保留取消/使用此模板） -->
                    <div class="modal-footer">
                    <button class="btn-cancel" @click="closeModal">取消</button>
                    </div>
                </div>
                </div>
            </teleport>
        </div>

        <!-- 阶段2：有聊天但无预览 - 居中聊天+输入 -->
        <div  v-else-if="uiPhase === 'chatting' && isChatOpen" class="centered-layout">
            <div class="centered-chat-content">
            <div class="centered-chat-messages">
                <ChatMessages />
            </div>
            <div class="centered-chat-input">
                <ChatInput  ref="chatInputRef1" @ready="onChildReady"/>
            </div>
            </div>
        </div>
    
        <!-- 阶段3：有预览 - 左右分栏 -->
        <div v-else class="split-layout">
        
            <!-- 左右分栏 -->
            <div class="main-content">
            <div class="left-panel">
                <div class="chat-area">
                <ChatMessages />
                </div>
                <div class="input-area">
                <ChatInput ref="chatInputRef2" @ready="set_ref2_template"/>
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
        ref,
        computed,
        onMounted, 
        watchEffect,
        watch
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
    import { ElMessage } from 'element-plus'
    // 核心：import引入assets下的PPT图片（请确保你的图片文件存在）
    // 👇 重点：替换成你实际的图片文件名，确保路径和文件存在！
    import party1 from '@/assets/ppt/party1.jpg'
    import party2 from '@/assets/ppt/party2.jpg'
    import party3 from '@/assets/ppt/party3.jpg'
    import bocomm1 from '@/assets/ppt/bocomm1.jpg'
    import bocomm2 from '@/assets/ppt/bocomm2.jpg'
    import bocomm3 from '@/assets/ppt/bocomm3.jpg'
    import bocomm4 from '@/assets/ppt/bocomm4.jpg'
    // import InternalTraining1 from '@/assets/ppt/InternalTraining/InternalTraining1.png'
    // import InternalTraining2 from '@/assets/ppt/InternalTraining/InternalTraining2.png'
    // import InternalTraining3 from '@/assets/ppt/InternalTraining/InternalTraining3.png'
    // import InternalTraining4 from '@/assets/ppt/InternalTraining/InternalTraining4.png'
    // import InternalTraining5 from '@/assets/ppt/InternalTraining/InternalTraining5.png'

    // import DataOperation1 from '@/assets/ppt/DataOperation/DataOperation1.png'
    // import DataOperation2 from '@/assets/ppt/DataOperation/DataOperation2.png'
    // import DataOperation3 from '@/assets/ppt/DataOperation/DataOperation3.png'
    // import DataOperation4 from '@/assets/ppt/DataOperation/DataOperation4.png'
    // import DataOperation5 from '@/assets/ppt/DataOperation/DataOperation5.png'

    // import ProjectProposal1 from '@/assets/ppt/ProjectProposal/ProjectProposal1.png'
    // import ProjectProposal2 from '@/assets/ppt/ProjectProposal/ProjectProposal2.png'
    // import ProjectProposal3 from '@/assets/ppt/ProjectProposal/ProjectProposal3.png'
    // import ProjectProposal4 from '@/assets/ppt/ProjectProposal/ProjectProposal4.png'

    // import MarketingPresentation1 from '@/assets/ppt/MarketingPresentation/MarketingPresentation1.png'
    // import MarketingPresentation2 from '@/assets/ppt/MarketingPresentation/MarketingPresentation2.png'
    // import MarketingPresentation3 from '@/assets/ppt/MarketingPresentation/MarketingPresentation3.png'
    // import MarketingPresentation4 from '@/assets/ppt/MarketingPresentation/MarketingPresentation4.png'
    // import MarketingPresentation5 from '@/assets/ppt/MarketingPresentation/MarketingPresentation5.png'
    import pageNumIcon from '@/assets/icons/模板页数.png'
    import portfolioIcon from '@/assets/icons/个人空间.png'

    import pptGenerateLogo from '@/assets/icons/ppt生成logo.png'

    const chatStore = useChatStore()
    const {
        slidePreviews,
        isGenerating,
        messages
    } = storeToRefs(chatStore)
    const chatInputRef1 = ref()
    const chatInputRef2 = ref()
    const childRef = computed(() => {
        // 根据当前阶段返回对应的ref
        return isChatOpen.value ? chatInputRef1.value : chatInputRef2.value
    })
    // 三阶段渐进式UI状态
    type UIPhase = 'initial' | 'chatting' | 'previewing'
    const uiPhase = computed < UIPhase > (() => {

        // if (messages.value.length === 0) return 'initial'
        if (slidePreviews.value.length === 0) return 'chatting'
        return 'previewing'
    })

    // 模板 key 到显示名称的映射
    const templateNameMap: Record<string, string> = {
        'v2_bocom': '营销宣讲',
        'bocomm': '总行规划报告',
        'v3_bocom':'内部培训',
        'v4_bocom':'项目方案',
        'v5_bocom':'数据经营',
        'party':'党建办公'
    }
    const settings = ref({
            numPages: 'auto',
            convertType: 'freeform',
            template: 'ai',
        })
        // 标签配置
    const subTabs = computed(() => {
        const tabs: { key: string; name: string }[] = [{
            key: 'all',
            name: '全部'
        }]
        if (accessibleTemplateKeys.value.has('party')) {
            tabs.push({ key: 'party', name: '党建' })
        }
        // 只要有任何汇报模板（key 含 bocom）就显示汇报标签
        const hasBocomm = [...accessibleTemplateKeys.value].some(k => k.includes('bocom'))
        if (hasBocomm) {
            tabs.push({ key: 'bocomm', name: '汇报' })
        }
        return tabs
    })
    const activeSubTab = ref('all')
    const activeMainTab = ref('public')

    // 切换公共/个人标签
    const switchMainTab = (tab: string) => {
        if (tab === 'personal') {
            ElMessage.closeAll();
            ElMessage({
                message: '该功能正在开发，暂不支持',
                type: 'info',
                duration: 2000
            })
            return
        }
        activeMainTab.value = tab
    }

    // 悬浮卡片索引（控制预览按钮显示）
    const hoveredCardIndex = ref(-1)

    // 弹窗相关状态
    const isPptModalOpen = ref(false)
    const isChatOpen = ref(false)
    interface Template {
        name?: string
        key?: string
        tag?: string
        pageNum?: number
        createTime?: string
        pptPages?: string[]
    }
    const currTemplate = ref<Template>({}) // 当前预览的模板
    const currPage = ref(0) // 当前预览页码
 
    // 修复:监听messages变化,当清空聊天时重置isChatOpen
    watch(messages, (newMessages) => {
        if (newMessages.length === 0) {
            isChatOpen.value = false
        }
    }, { deep: true })
 
    const templateList = ref([{
        name: '树立和践行正确政绩观',
        tag: '党建',
        key: 'party',
        pageNum: 3,
        createTime: '2026-05-07',
        pptPages: [party1, party2, party3]
    }, {
        name: '总行规划报告',
        tag: '汇报', // 必须和subTabs里的key（bocomm对应的name）一致
        key: 'bocomm',
        pageNum: 4,
        createTime: '2026-05-07',
        pptPages: [bocomm1, bocomm2,bocomm3,bocomm4]
    },
    // {
    //    name: '营销宣讲',
    //    tag: '汇报',
    //    key: 'v2_bocom',
    //    pageNum: 5,
    //    createTime: '2026-05-07',
    //    pptPages: [MarketingPresentation1, MarketingPresentation2, MarketingPresentation3,MarketingPresentation4,MarketingPresentation5]
    // }, 
    // {
    //    name: '内部培训',
    //    tag: '汇报',
    //    key: 'v3_bocom',
    //    pageNum: 5,
    //    createTime: '2026-05-07',
    //    pptPages: [InternalTraining1, InternalTraining2, InternalTraining3,InternalTraining4,InternalTraining5]
    // }, 
    // {
    //    name: '项目方案',
    //    tag: '汇报',
    //    key: 'v4_bocom',
    //    pageNum: 4,
    //    createTime: '2026-05-07',
    //    pptPages: [ProjectProposal1, ProjectProposal2, ProjectProposal3,ProjectProposal4]
    // }, 
    // {
    //    name: '数据经营',
    //    tag: '汇报',
    //    key: 'v5_bocom',
    //    pageNum: 5,
    //    createTime: '2026-05-07',
    //    pptPages: [DataOperation1, DataOperation2, DataOperation3,DataOperation4,DataOperation5]
    // }
])

    // 服务端按权限过滤后返回的可用模板 key 集合
    const accessibleTemplateKeys = computed<Set<string>>(() => {
        const keys = new Set<string>()
        for (const t of chatStore.templates) {
            if (t.key) keys.add(t.key)
        }
        return keys
    })

    // 过滤：子标签筛选 + 权限过滤
    const filteredTemplates = computed(() => {
        let list = templateList.value
        // 先按子标签筛选
        if (activeSubTab.value === 'party') {
            list = list.filter(item => item.key === 'party')
        } else if (activeSubTab.value === 'bocomm') {
            list = list.filter(item => item.key && item.key.includes('bocom'))
        }
        // 再按权限过滤（仅保留服务端允许的模板）
        if (accessibleTemplateKeys.value.size > 0) {
            list = list.filter(item => item.key && accessibleTemplateKeys.value.has(item.key))
        }
        return list
    })

    // 切换子标签
    const switchSubTab = (key: string) => {
        activeSubTab.value = key
    }
        
        
    const onChildReady =() =>{
        console.log("settings.value.template",settings.value.template,childRef.value)
        if(childRef.value){
            console.log("settings.value.template",settings.value.template)
            childRef.value.updateTemplate(settings.value.template);
        }
    }
    const set_ref2_template =() =>{
        console.log("settings.value.template",settings.value.template,chatInputRef2.value)
        if(chatInputRef2.value){
            console.log("settings.value.template",settings.value.template)
            chatInputRef2.value.updateTemplate(settings.value.template);
        }
    }
    // 打开PPT预览弹窗
    const openPptPreview = (template: Template) => {
        currTemplate.value = template
        currPage.value = 0
        isPptModalOpen.value = true
        document.body.style.overflow = 'hidden' // 禁止页面滚动
    }

    // 关闭弹窗
    const closeModal = () => {
        isPptModalOpen.value = false
        currTemplate.value = {}
        currPage.value = 0
        document.body.style.overflow = '' // 恢复页面滚动
    }

    // 上一页
    const prevPage = () => {
        if (currPage.value > 0) currPage.value--
    }

    // 下一页
    const nextPage = () => {
        if (currPage.value < (currTemplate.value.pptPages?.length ?? 0) - 1) {
            currPage.value++
        }
    }

    // 使用此模板（你可替换成自己的业务逻辑）
    const useTemplate = async(template: Template) => {
        console.log("filteredTemplates", filteredTemplates.value)
        console.log("template.value.key", template)
        isChatOpen.value = true
        settings.value.template = template.key ?? '';
        // childRef.value.updateTemplate( settings.value.template ),

        // await chatStore.sendMessage("", [], settings.value, true); // true表示使用模板

        chatStore.numPages = ''
        emit('isChatOpenChange', true, templateNameMap[settings.value.template] || '模板生成')
        closeModal() // 可选：使用后关闭弹窗
    }

      // 1. 定义要触发的事件
    const emit = defineEmits(['isChatOpenChange'])

    // 2. 监听子组件值变化，主动通知父组件
    watch(
    () => isChatOpen.value, // 监听目标值
    (newVal) => {
        if(!newVal){
            emit('isChatOpenChange', newVal) // 触发事件，传递新值
        }
    }
    )
onMounted(() => {
    chatStore.loadTemplates()
  })
</script>

<style scoped>
    /* 整体容器样式 */
    
    .template-generate-container {
        height: calc(100% - 40px);
        display: flex;
        flex-direction: column;
        background: #F6F9F8;
    }
    
    .template-library-container {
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
    /* Tab 外层容器，底部整条横线 */
    
    .sub-tab-outer {
        width: 100%;
        border-bottom: 2px solid #DFDDDD;
        padding-bottom: 5px;
    }
    
    .sub-tab-group {
        display: flex;
        gap: 40px;
    }
    /* 默认标签样式：无背景、无下边框 */
    
    .sub-tab {
        /* padding: 6px 16px;
        font-size: 14px;
        cursor: pointer;
        border-radius: 20px;
        border-bottom: none;
        line-height: normal; */
        width: 80px;
        height: 40px;
        /* 标签高度 */
        border-radius: 18px;
        background: #f5f7fa;
        cursor: pointer;
        transition: all 0.2s;
        /* 2. 关键：flex 强制文字居中 */
        display: flex;
        justify-content: center;
        align-items: center;
        font-size: 16px;
        color: #333;
    }
    /* 选中态：圆形背景 + 文字变色 */
    
    .sub-tab.active {
        background: #EDECFC;
        color: #8783F7;
        /* border-bottom: none;
        width: 100px;
        display: flex;
        justify-content: center;
        align-items: center; */
    }
    /* 卡片列表区域 */
    
    .scrollable-card-wrapper {
        flex: 1;
        overflow-y: auto;
        padding-top: 10px;
    }
    
    .template-card-list {
        display: grid;
        grid-template-columns: repeat(4, 1fr);
        gap: 20px;
    }
    /* 空状态样式 */
    
    .empty-tip {
        grid-column: 1 / -1;
        /* 跨所有列 */
        text-align: center;
        padding: 50px 0;
        color: #999;
        font-size: 16px;
    }
    
    .template-card {
        border: 1px solid #e6e6e6;
        border-radius: 8px;
        padding: 10px;
        transition: box-shadow 0.2s;
        position: relative;
        background: #FFFFFD
    }
    
    .template-card:hover {
        box-shadow: 0 2px 12px rgba(0, 0, 0, 0.1);
    }
    
    .template-cover {
        width: 100%;
        height: 150px;
        overflow: hidden;
        border-radius: 4px;
        background: #f5f5f5;
        margin-bottom: 10px;
        position: relative;
    }
    
    .template-cover img {
        width: 100%;
        height: 100%;
        object-fit: cover;
    }

    /* 图标样式 */
    
    .preview-icon {
        width: 20px;
        height: 20px;
        flex-shrink: 0;
        /* 防止图标被压缩 */
    }
    
    .preview-btn {
        position: absolute;
        display: inline-flex;
        top: 50%;
        left: 50%;
        transform: translate(-50%, -50%);
        background: #fff;
        padding: 8px 20px;
        border-radius: 4px;
        cursor: pointer;
        font-size: 14px;
        z-index: 10;
    }
    
    .template-name {
        font-size: 14px;
        margin: 0 0 5px 0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    
    .template-tag {
        font-size: 12px;
        /* color: #999; */
        margin-bottom: 8px;
        background: #f5f5f5;
        display: inline-block;
        padding: 2px 8px;
        border-radius: 8px;
        padding: 3px 20px;
    }
    
    .template-name {
        display: flex;
        align-items: center;
        gap: 4px;
    }
    
    .template-icon {
        width: 14px;
        height: 14px;
        object-fit: contain;
        flex-shrink: 0;
    }
    
    .template-info {
        display: flex;
        align-items: center;
        justify-content: space-between;
        font-size: 12px;
        color: #666;
    }
    
    .template-info span {
        display: flex;
        align-items: center;
        gap: 4px;
    }
    
    .delete-icon {
        color: #f56c6c;
        cursor: pointer;
    }
    
    .template-count {
        text-align: center;
        margin-top: 30px;
        font-size: 14px;
        color: #666;
        padding-bottom: 10px;
    }
    /* 滚动条样式 */
    
    .scrollable-card-wrapper::-webkit-scrollbar {
        width: 6px;
    }
    
    .scrollable-card-wrapper::-webkit-scrollbar-thumb {
        background-color: #e0e0e0;
        border-radius: 3px;
    }
    /* PPT预览弹窗样式 */
    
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
    }
    /* 大图预览区域 */
    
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
        max-height: 100%;
        border-radius: 4px;
        box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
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
    /* 横向缩略图区域 */
    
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
        /* 当前页缩略图高亮 */
    }
    
    .thumb-item img {
        width: 100%;
        height: 100%;
        object-fit: cover;
    }
    /* 底部按钮（取消/使用此模板 样式完全保留） */
    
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
    
    .btn-use {
        padding: 4px 10px;
        background: #0067de;
        color: #fff;
        border: none;
        border-radius: 4px;
        cursor: pointer;
        font-size: 12px;
    }
    /* ============ 全局容器 ============ */
    
    .home-container {
        height: 100vh;
        display: flex;
        flex-direction: column;
        background: #f5f5f5;
    }
    
    .subtitle {
        font-size: 18px;
        color: #666;
    }
    
    .title {
        font-size: 38px;
        /* margin-bottom: 12px; */
        font-weight: 600;
    }
    
    .home-header {
        text-align: center;
        margin-bottom: 50px;
    }
    
    .generate-header {
        width: 100%;
    }
    
    .ppt-generate-container {
        background: linear-gradient(135deg, #f0f2ff 0%, #e8ebff 100%);
        border-radius: 16px;
        padding: 16px 20px;
        /* max-width: 800px; */
        width: 100%;
        margin: 0 auto;
        box-sizing: border-box;
    }
    /* 标题栏样式 */
    
    .generate-title {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-bottom: 12px;
        font-size: 15px;
        color: #333;
        font-family: "Microsoft YaHei", sans-serif;
    }
    /* CSS绘制魔法棒图标（替代SVG） */
    
    .generate-title-icon {
        width: 24px;
        height: 24px;
        object-fit: contain;
    }
    
    .magic-icon {
        width: 18px;
        height: 18px;
        background-color: #4080FF;
        clip-path: polygon( 50% 0%, 55% 25%, 75% 30%, 60% 45%, 65% 70%, 50% 60%, 35% 70%, 40% 45%, 25% 30%, 45% 25%);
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
        gap: 12px;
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
    /* ============ 阶段1 & 2：居中布局 ============ */
    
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
        gap: 68px;
        width: 780px;
        max-width: 92vw;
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
        height: 70vh;
        max-height: 80vh;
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
        background: #f7f8fa;
        /* border-right: 1px solid #e8e8e8; */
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