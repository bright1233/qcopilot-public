import { createApp } from 'vue'
import { createPinia } from 'pinia'
import {
  Alert,
  Button,
  Checkbox,
  ConfigProvider,
  Descriptions,
  Drawer,
  Dropdown,
  Form,
  Input,
  InputNumber,
  Menu,
  Modal,
  Pagination,
  Popconfirm,
  Popover,
  Select,
  Slider,
  Spin,
  Switch,
  Tabs,
} from 'ant-design-vue'
import 'ant-design-vue/dist/reset.css'
import 'ol/ol.css'
import '@/styles/tokens.scss'
import '@/styles/global.scss'
import '@/styles/knowledge.scss'
import App from '@/App.vue'
import router from '@/router'
import { useAuthStore } from '@/stores/auth'

const pinia = createPinia()
const app = createApp(App)
const antdComponents = [
  Alert,
  Button,
  Checkbox,
  ConfigProvider,
  Descriptions,
  Drawer,
  Dropdown,
  Form,
  Input,
  InputNumber,
  Menu,
  Modal,
  Pagination,
  Popconfirm,
  Popover,
  Select,
  Slider,
  Spin,
  Switch,
  Tabs,
]
antdComponents.forEach((component) => app.use(component))
app.use(pinia).use(router).mount('#app')
void useAuthStore(pinia).hydrate()
