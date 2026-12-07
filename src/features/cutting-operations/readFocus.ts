import type { Router } from 'vue-router'

// A read may replace its initiating button. Restore focus only while the user
// still intends to follow that read; an explicit move always takes precedence.
export function trackReadFocus(event?: Event, fromAction = false) {
  if (!event && !fromAction) return
  const active = document.activeElement
  const origin = active instanceof HTMLElement && active !== document.body
    ? active : event?.currentTarget instanceof HTMLElement ? event.currentTarget : undefined
  if (!origin) return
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
