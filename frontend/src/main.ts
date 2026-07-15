import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import App from './App.vue'
import { useChatStore } from '@/stores/chat'

async function bootstrap() {
  const app = createApp(App)
  const pinia = createPinia()

  app.use(pinia)
  app.use(ElementPlus)

  const chatStore = useChatStore()

  // 优先从 URL 参数 User 读取用户身份
  const params = new URLSearchParams(window.location.search)
  const urlUser = params.get('User')

  if (urlUser) {
    chatStore.userName = urlUser
    chatStore.loginName = urlUser
    chatStore.linkedOrgName = urlUser
    const w = window as any
    const guwpToken = w.getGuwpToken?.() || ''
    chatStore.setGuwpToken(guwpToken)
  } else {
    const w = window as any

    // 先获取用户信息，再挂载应用
    if (w.getGuipToken || w.promise?.globalInfo) {
      try {
        let info: any = {}
        if (w.promise?.globalInfo) {
          info = await w.promise.globalInfo()
        } else {
          info = w.globalInfo?.()
        }
        

        const user = info?.userInfo || {}
        console.log('%c[GUIP] Token 信息', 'color: #8b5cf6; font-weight: bold; font-size: 14px;')
        console.log('  guipToken  :', w.getGuipToken?.() || '（空）')
        console.log('  guipToken2 :', w.getGuipToken2?.() || '（空）')
        console.log('  guwpToken  :', w.getGuwpToken?.() || '（空）')
        console.log('%c[GUIP] 用户信息', 'color: #8b5cf6; font-weight: bold; font-size: 14px;')
        console.log('  userId           :', user.userId || '（空）')
        console.log('  userCode (柜员号)  :', user.userCode || '（空）')
        console.log('  userName (姓名)   :', user.userName || '（空）')
        console.log('  loginName (登录名) :', user.loginName || '（空）')
        console.log('  linkedOrgName (机构):', user.linkedOrgName || '（空）')
        console.log('  bbosOrgCode (机构号):', user.bbosOrgCode || '（空）')
        console.log('  bbosBranchCode (分行号):', user.bbosBranchCode || '（空）')
        console.log('%c[GUIP] globalInfo 完整数据', 'color: #8b5cf6; font-weight: bold; font-size: 14px;')
        console.log(info)
        // 用户信息存入 store（在 mount 之前完成）
        const chatStore = useChatStore()
        chatStore.userName = user.userName || 'shanghai'
        chatStore.loginName = user.loginName || 'shanghai'
        chatStore.linkedOrgName = user.linkedOrgName || 'shanghai'
        const guwpToken = w.getGuwpToken?.() || ''
        chatStore.setGuwpToken(guwpToken)
      } catch (error) {
        console.error('获取 GUIP 用户信息失败:', error)
      }
    } else {
      // GuipAPI.xc2.js 不可用（外网环境），使用默认值
      console.log('%c[GUIP] GuipAPI 不可用，使用默认用户信息', 'color: #f59e0b; font-weight: bold; font-size: 14px;')
      const chatStore = useChatStore()
      chatStore.userName = 'shanghai'
      chatStore.loginName = 'shanghai'
      chatStore.linkedOrgName = 'shanghai'
      chatStore.setGuwpToken('')
    }
  }

  // 所有初始化完成后，再挂载应用
  app.mount('#app')
}

bootstrap()