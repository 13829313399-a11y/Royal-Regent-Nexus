import type { Router } from 'vue-router'
import { readScheduleBucket, type ScheduleBucket } from './location'
import { CUTTING_BASE, CUTTING_FACTORY } from './navigation'

// A read may replace its initiating button. Restore focus only while the user
// still intends to follow that read; an explicit move always takes precedence.
export function trackReadFocus(event?: Event, fromAction = false) {
  if (!event && !fromAction) return
  const active = document.activeElement
  const origin = active instanceof HTMLElement && active !== document.body
    ? active : event?.currentTarget instanceof HTMLElement ? event.currentTarget : undefined
  if (!origin) return
  return trackFocus(origin)
}

function trackFocus(origin:HTMLElement) {
  const tracker = new AbortController()
  const options = { signal: tracker.signal }
  const cancel = () => tracker.abort()
  document.addEventListener('focusin', e => {
    if (e.target !== origin && e.target !== document.body) cancel()
  }, options)
  document.addEventListener('pointerdown', cancel, options)
  document.addEventListener('keydown', e => { if (e.key === 'Tab') cancel() }, options)
  return {
    cancel,
    finish() {
      const restore = !tracker.signal.aborted &&
        (document.activeElement === origin || document.activeElement === document.body)
      cancel()
      return restore
    },
  }
}

const scheduleHeadingFocus = new WeakMap<Router, { path:string; focus:NonNullable<ReturnType<typeof trackReadFocus>> }>()

export function requestScheduleHeadingFocus(router:Router,path:string,event:MouseEvent) {
  const focus=trackReadFocus(event)
  if(!focus)return
  scheduleHeadingFocus.get(router)?.focus.cancel()
  const intent={path,focus}
  scheduleHeadingFocus.set(router,intent)
  return ()=>{
    if(scheduleHeadingFocus.get(router)===intent)scheduleHeadingFocus.delete(router)
    focus.cancel()
  }
}

export function takeScheduleHeadingFocus(router:Router,path:string) {
  const intent=scheduleHeadingFocus.get(router)
  if(!intent)return
  scheduleHeadingFocus.delete(router)
  if(intent.path===path)return intent.focus
  intent.focus.cancel()
}

const scheduleReturnFocus = new WeakMap<Router,{path:string;bucket:ScheduleBucket;focus:ReturnType<typeof trackFocus>}>()

export function watchScheduleReturnFocus(router:Router) {
  const stopHistory=router.options.history.listen((to,from,{direction})=>{
    scheduleReturnFocus.get(router)?.focus.cancel()
    scheduleReturnFocus.delete(router)
    if(direction!=='back')return
    const detail=router.resolve(from), workbench=router.resolve(to)
    const scope=readScheduleBucket(detail.query)
    if(!scope||detail.path!==`${CUTTING_BASE}/planning`||
      workbench.path!==`${CUTTING_BASE}/dashboard`||workbench.query.factory!==CUTTING_FACTORY)return
    const origin=document.activeElement instanceof HTMLElement?document.activeElement:document.body
    scheduleReturnFocus.set(router,{path:workbench.fullPath,bucket:scope.bucket,focus:trackFocus(origin)})
  })
  const stopNavigation=router.afterEach((to,_from,failure)=>{
    const intent=scheduleReturnFocus.get(router)
    if(intent&&(failure||to.fullPath!==intent.path)){
      intent.focus.cancel()
      scheduleReturnFocus.delete(router)
    }
  })
  return ()=>{stopHistory();stopNavigation()}
}

export function takeScheduleReturnFocus(router:Router,path:string) {
  const intent=scheduleReturnFocus.get(router)
  if(!intent)return
  scheduleReturnFocus.delete(router)
  if(intent.path===path)return intent
  intent.focus.cancel()
}
