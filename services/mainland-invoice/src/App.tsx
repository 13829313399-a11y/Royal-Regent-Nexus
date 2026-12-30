import { useEffect, useState } from 'react'
import FactoryHka from './pages/FactoryHka'
import FactoryHkb from './pages/FactoryHkb'
import FactoryHkd from './pages/FactoryHkd'
import FactoryHxg from './pages/FactoryHxg'
import FactoryHdd from './pages/FactoryHdd'
import { assertOperationAllowed, invalidateSession, startSession } from './lib/session.js'

const pages = { 'huakang-a': FactoryHka, 'huakang-b': FactoryHkb, 'huakang-d': FactoryHkd, huaxing: FactoryHxg, huadeng: FactoryHdd }
type Source = keyof typeof pages

export default function App() {
  const [source, setSource] = useState<Source | null>(null)
  const [error, setError] = useState('')
  const params = new URLSearchParams(window.location.search)
  const factory = params.get('factory_id')
  const legacyD = factory === 'huakang-d' && params.get('legacy_d') === 'true'
  useEffect(() => {
    let disposed = false
    let authorized = false
    const lock = () => { if (!disposed) { setSource(null); setError('会话或权限已失效，请从会计部重新打开。') } }
    window.addEventListener('mainland-invoice-access-lost', lock)
    startSession(factory, legacyD).then(context => {
      if (!disposed) {
        authorized = true
        setSource(context.record_factory_id as Source)
      }
    }).catch((e: Error) => { if (!disposed) setError(e.message) })
    const validate = () => { if (authorized) void assertOperationAllowed().catch(lock) }
    const focus = () => { if (document.visibilityState === 'visible') validate() }
    const interval = window.setInterval(validate, 60000)
    document.addEventListener('visibilitychange', focus)
    window.addEventListener('focus', validate)
    return () => {
      disposed = true
      window.clearInterval(interval)
      window.removeEventListener('mainland-invoice-access-lost', lock)
      window.removeEventListener('focus', validate)
      document.removeEventListener('visibilitychange', focus)
      invalidateSession()
    }
  }, [factory, legacyD])
  const Page = source && pages[source]
  return <>
    {factory === 'huakang-d' && <nav className="border-b px-6 py-3 text-sm">
      <strong>{legacyD ? '当前使用旧 D 独立记录' : '当前使用 B/D 合并记录'}</strong>
      <a className="ml-4 text-teal-800 underline"
        href={legacyD ? '?factory_id=huakang-d' : '?factory_id=huakang-d&legacy_d=true'}
        onClick={event => {
          if (Page && !window.confirm('切换格式会清空已导入的记录和生成结果，请先下载需要保留的文件。确认切换？')) event.preventDefault()
        }}>
        {legacyD ? '切回 B/D 合并记录' : '使用旧 D 独立记录'}
      </a>
    </nav>}
    {Page ? <>
      <aside className="border-b border-teal-200 bg-teal-50 px-6 py-3 text-sm">
        记录仅在浏览器内处理。切换厂区会清空本页，下载后请核对金额与票号。
      </aside>
      <Page />
    </> : <main className="p-8" role="status">{error || '正在检查厂区权限与私有模板…'}</main>}
  </>
}
