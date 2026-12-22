import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'
import { resolve } from 'node:path'
const base=resolve(import.meta.dirname,'../../candidate')
export default defineConfig({
  root:import.meta.dirname,plugins:[vue(),tailwindcss()],
  resolve:{alias:[
    {find:'@/components/layout/AccountMenu.vue',replacement:resolve(import.meta.dirname,'AccountMenu.vue')},
    {find:'@/data/enterpriseMock',replacement:resolve(import.meta.dirname,'enterpriseMock.ts')},
    {find:'@/router',replacement:resolve(import.meta.dirname,'routerAdapter.ts')},
    {find:'@',replacement:resolve(base,'src')}
  ]},
  server:{host:'127.0.0.1',port:17685,strictPort:true,fs:{allow:[base,resolve(import.meta.dirname,'..')]},proxy:{'/api':'http://127.0.0.1:17686'}},
  preview:{host:'127.0.0.1',port:17685,strictPort:true,proxy:{'/api':'http://127.0.0.1:17686'}},
  build:{outDir:resolve(import.meta.dirname,'dist'),emptyOutDir:true}
})

