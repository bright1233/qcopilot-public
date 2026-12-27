<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertOutlined, ApartmentOutlined, DatabaseOutlined, FileSearchOutlined } from '@ant-design/icons-vue'
import { isApiMode } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const username = ref('')
const password = ref('')
const remember = ref(true)
const login = async (): Promise<void> => {
  if (!isApiMode()) {
    await router.push('/projects')
    return
  }
  try {
    await authStore.signIn(username.value, password.value, remember.value)
    await router.push(String(route.query.redirect ?? '/projects'))
  } catch {
    /* Store exposes the user-facing error. */
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-glow glow-one" />
    <div class="login-glow glow-two" />
    <div class="login-brand">
      <span class="brand-mark"><i /><b /></span>
      <div><strong>QCopilot</strong><small>地矿智能体助手</small></div>
    </div>
    <main class="login-content">
      <section class="login-hero">
        <div class="hero-eyebrow"><span />GEO-INTELLIGENCE PLATFORM</div>
        <h1>让地质数据<br /><em>真正参与决策</em></h1>
        <p class="hero-description">从数据治理、知识检索到空间分析与报告交付，QCopilot 将地矿工作流连接到同一个可追溯的智能工作台。</p>
        <div class="hero-features">
          <div class="hero-feature">
            <span class="feature-icon"><DatabaseOutlined /></span>
            <div><strong>数据治理</strong><small>统一管理图层、文件与服务</small></div>
          </div>
          <div class="hero-feature">
            <span class="feature-icon"><FileSearchOutlined /></span>
            <div><strong>知识检索</strong><small>基于来源和引用回答问题</small></div>
          </div>
          <div class="hero-feature">
            <span class="feature-icon"><ApartmentOutlined /></span>
            <div><strong>空间工作流</strong><small>受控执行分析并沉淀成果</small></div>
          </div>
        </div>
      </section>
      <section class="login-card panel">
        <div class="card-topline">
          <div class="eyebrow">SECURE ACCESS</div>
          <span class="auth-badge"><i />后端认证</span>
        </div>
        <h2>欢迎回到 QCopilot</h2>
        <p class="login-subtitle">登录后继续进入您的项目工作台</p>
        <a-form layout="vertical" @submit.prevent="login">
          <a-form-item label="用户名"
            ><a-input v-model:value="username" size="large" placeholder="请输入用户名" autocomplete="username"
          /></a-form-item>
          <a-form-item label="密码"
            ><a-input-password v-model:value="password" size="large" placeholder="请输入密码" autocomplete="current-password"
          /></a-form-item>
          <div class="login-options"><a-checkbox v-model:checked="remember">记住登录状态</a-checkbox><span>凭据由服务端安全校验</span></div>
          <a-alert v-if="authStore.error" type="error" show-icon :message="authStore.error"
            ><template #icon><AlertOutlined /></template
          ></a-alert>
          <a-button type="primary" size="large" block html-type="submit" :loading="authStore.loading">登录 QCopilot</a-button>
        </a-form>
        <div class="login-note"><span class="lock-dot">✓</span> 当前会话受项目权限与安全策略保护</div>
      </section>
    </main>
    <div class="login-footer">QCopilot <span>·</span> 地质、矿产与空间数据智能工作平台</div>
  </div>
</template>

<style scoped lang="scss">
.login-page {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  place-items: center;
  overflow: hidden;
  color: var(--q-text-primary);
  background: var(--q-page-ambient);
}
.login-glow {
  position: absolute;
  width: 420px;
  height: 420px;
  border: 1px solid rgba(75, 162, 240, 0.15);
  border-radius: 50%;
  box-shadow: 0 0 90px rgba(35, 125, 217, 0.15);
}
.glow-one {
  top: -190px;
  left: -150px;
}
.glow-two {
  right: -180px;
  bottom: -160px;
  width: 510px;
  height: 510px;
}
.login-brand {
  position: absolute;
  top: 30px;
  left: 42px;
  display: flex;
  align-items: center;
  gap: 10px;
}
.login-content {
  position: relative;
  z-index: 1;
  display: grid;
  width: min(1120px, calc(100% - 84px));
  grid-template-columns: minmax(0, 1fr) 430px;
  align-items: center;
  gap: clamp(64px, 9vw, 150px);
  margin-top: 14px;
}
.login-hero {
  max-width: 535px;
  padding: 24px 0;
}
.hero-eyebrow {
  display: flex;
  align-items: center;
  gap: 9px;
  color: #65b8ee;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.18em;
}
.hero-eyebrow span {
  width: 24px;
  height: 2px;
  border-radius: 2px;
  background: linear-gradient(90deg, #43c8ee, #4389f6);
}
.login-hero h1 {
  margin: 22px 0 18px;
  color: var(--q-text-primary);
  font-size: clamp(38px, 4.5vw, 60px);
  font-weight: 600;
  letter-spacing: -0.04em;
  line-height: 1.15;
}
.login-hero h1 em {
  color: var(--q-cyan);
  font-style: normal;
  text-shadow: 0 0 26px rgba(53, 200, 239, 0.17);
}
.hero-description {
  max-width: 500px;
  margin: 0;
  color: var(--q-text-secondary);
  font-size: 15px;
  line-height: 1.9;
}
.hero-features {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin-top: 38px;
}
.hero-feature {
  display: flex;
  min-height: 88px;
  flex-direction: column;
  gap: 13px;
  padding: 14px;
  border: 1px solid var(--q-border);
  border-radius: 9px;
  background: var(--q-bg-surface-soft);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.025);
}
.feature-icon {
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border-radius: 7px;
  color: #66c7ef;
  background: rgba(50, 154, 219, 0.15);
  font-size: 15px;
}
.hero-feature strong,
.hero-feature small {
  display: block;
}
.hero-feature strong {
  color: var(--q-text-primary);
  font-size: 13px;
}
.hero-feature small {
  margin-top: 5px;
  color: var(--q-text-secondary);
  font-size: 11px;
  line-height: 1.5;
}
.login-brand strong {
  display: block;
  color: var(--q-text-primary);
  font-size: 24px;
}
.login-brand small {
  color: var(--q-text-secondary);
  font-size: 12px;
}
.brand-mark {
  position: relative;
  display: block;
  width: 41px;
  height: 41px;
  border: 8px solid #4389f6;
  border-right-color: transparent;
  border-radius: 50%;
  transform: rotate(35deg);
}
.brand-mark::after {
  position: absolute;
  inset: 5px -9px -4px 7px;
  border: 6px solid #42c4e8;
  border-left-color: transparent;
  border-radius: 50%;
  content: '';
}
.brand-mark i {
  position: absolute;
  inset: 12px;
  z-index: 2;
  border-radius: 50%;
  background: #b3eaf1;
}
.login-card {
  position: relative;
  width: 420px;
  padding: 34px 38px 29px;
  border-color: var(--q-border-strong);
  background: var(--q-bg-surface);
  box-shadow:
    0 22px 70px rgba(0, 0, 0, 0.3),
    inset 0 1px 0 rgba(255, 255, 255, 0.04);
}
.card-topline {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.auth-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  border: 1px solid rgba(66, 211, 146, 0.2);
  border-radius: 999px;
  color: #6fdda6;
  background: rgba(66, 211, 146, 0.08);
  font-size: 10px;
}
.auth-badge i,
.lock-dot {
  display: inline-grid;
  width: 6px;
  height: 6px;
  place-items: center;
  border-radius: 50%;
  background: #42d392;
}
.login-card h2 {
  margin: 22px 0 7px;
  color: var(--q-text-primary);
  font-size: 26px;
}
.login-subtitle {
  margin: 0 0 28px;
  color: var(--q-text-secondary);
  font-size: 14px;
}
.login-card :deep(.ant-form-item) {
  margin-bottom: 20px;
}
.login-card :deep(.ant-form-item-label > label) {
  color: var(--q-text-secondary);
  font-size: 13px;
  font-weight: 500;
}
.login-card :deep(.ant-input),
.login-card :deep(.ant-input-affix-wrapper),
.login-card :deep(.ant-input-affix-wrapper > input.ant-input) {
  min-height: 42px;
  border-color: var(--q-control-border) !important;
  color: var(--q-text-primary) !important;
  background: var(--q-control-bg) !important;
  -webkit-text-fill-color: var(--q-text-primary) !important;
  color-scheme: inherit;
}
.login-card :deep(.ant-input-affix-wrapper input) {
  min-height: 40px;
  color: var(--q-text-primary) !important;
  background: var(--q-control-bg) !important;
  -webkit-text-fill-color: var(--q-text-primary) !important;
  caret-color: var(--q-text-primary);
}
.login-card :deep(.ant-input::placeholder),
.login-card :deep(.ant-input-affix-wrapper input::placeholder) {
  color: var(--q-text-muted) !important;
  -webkit-text-fill-color: var(--q-text-muted) !important;
  opacity: 1;
}
.login-card :deep(.ant-input-affix-wrapper .ant-input-password-icon) {
  color: var(--q-text-secondary);
}
.login-card :deep(.ant-input-affix-wrapper:hover .ant-input-password-icon),
.login-card :deep(.ant-input-affix-wrapper-focused .ant-input-password-icon) {
  color: var(--q-primary-hover);
}
.login-card :deep(input:-webkit-autofill),
.login-card :deep(input:-webkit-autofill:hover),
.login-card :deep(input:-webkit-autofill:focus) {
  -webkit-text-fill-color: var(--q-text-primary) !important;
  -webkit-box-shadow: 0 0 0 1000px var(--q-control-bg) inset !important;
  caret-color: var(--q-text-primary);
  transition: background-color 9999s ease-out;
}
.login-card :deep(.ant-input-affix-wrapper-focused),
.login-card :deep(.ant-input-affix-wrapper:focus-within) {
  background: var(--q-control-hover) !important;
}
.login-options {
  display: flex;
  justify-content: space-between;
  margin: -1px 0 22px;
  color: var(--q-text-secondary);
  font-size: 13px;
}
.login-card :deep(.ant-checkbox-wrapper) {
  color: var(--q-text-secondary) !important;
  font-size: 13px;
}
.login-card :deep(.ant-checkbox-wrapper:hover) {
  color: var(--q-text-primary) !important;
}
.login-card :deep(.ant-checkbox-inner) {
  border-color: var(--q-control-border);
  background: var(--q-control-bg);
}
.login-card :deep(.ant-checkbox-checked .ant-checkbox-inner) {
  border-color: #3e94f2;
  background: #2f80ed;
}
.login-options a {
  color: var(--q-primary-hover);
}
.login-note {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  margin-top: 20px;
  color: var(--q-text-muted);
  font-size: 12px;
  text-align: center;
}
.lock-dot {
  width: 15px;
  height: 15px;
  color: #062038;
  font-size: 9px;
  font-weight: 700;
}
.login-footer {
  position: absolute;
  bottom: 23px;
  color: var(--q-text-muted);
  font-size: 12px;
}
.login-footer span {
  margin: 0 7px;
  color: var(--q-text-secondary);
}
@media (max-width: 900px) {
  .login-content {
    width: min(500px, calc(100% - 40px));
    grid-template-columns: 1fr;
    gap: 18px;
    margin-top: 54px;
  }
  .login-hero {
    display: none;
  }
  .login-card {
    width: 100%;
  }
  .login-brand {
    top: 22px;
    left: 24px;
  }
  .login-footer {
    bottom: 16px;
    font-size: 10px;
  }
}
@media (max-width: 460px) {
  .login-content {
    width: calc(100% - 28px);
  }
  .login-card {
    padding: 27px 23px 23px;
  }
  .login-brand {
    left: 18px;
  }
  .login-brand strong {
    font-size: 20px;
  }
  .login-options {
    align-items: flex-start;
    flex-direction: column;
    gap: 8px;
  }
}
</style>
