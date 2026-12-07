import { createApp } from 'vue'
import App from './App.vue'
import { createShippingAuth } from './auth/useAuth'
import { createShippingRouter } from './router'
import './styles/theme.css'
const auth = createShippingAuth()
createApp(App, { auth }).use(createShippingRouter(auth)).mount('#root')
