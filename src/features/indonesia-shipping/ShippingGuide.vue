<script setup lang="ts">
import { ref } from 'vue'
import { BookOpen, ChevronLeft, ChevronRight, Lightbulb, X } from '@lucide/vue'
import {
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
  DialogTrigger,
  TabsContent,
  TabsList,
  TabsRoot,
  TabsTrigger,
} from 'reka-ui'
import { Button } from '@/components/ui/button'
import { shippingLessons } from './usageGuide'

const open = ref(false)
const current = ref(0)

function advance() {
  if (current.value < shippingLessons.length - 1) {
    current.value++
  } else {
    open.value = false
    current.value = 0
  }
}
</script>

<template>
  <DialogRoot v-model:open="open">
    <DialogTrigger as-child><slot /></DialogTrigger>
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 z-[1050] bg-[#02191f]/65 print:hidden" />
      <DialogContent
        class="fixed top-1/2 left-1/2 z-[1051] flex h-[42rem] max-h-[92dvh] w-[calc(100%-1.5rem)] max-w-3xl -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-2xl bg-white text-slate-900 shadow-2xl print:hidden"
      >
        <header class="flex shrink-0 items-center gap-3 bg-[#0b3038] px-4 py-3 text-white sm:px-6">
          <BookOpen class="size-5 shrink-0 text-teal-200" aria-hidden="true" />
          <DialogTitle class="text-base font-bold sm:text-lg">印尼走货明细 · 使用教程</DialogTitle>
          <DialogDescription class="sr-only"
            >按顺序阅读，或选择要查看的业务。关闭教程后可以继续处理当前单据。</DialogDescription
          >
          <DialogClose as-child>
            <Button
              variant="ghost"
              size="icon"
              aria-label="关闭使用教程"
              class="ml-auto text-white hover:bg-white/15 hover:text-white focus-visible:ring-white"
            >
              <X class="size-5" aria-hidden="true" />
            </Button>
          </DialogClose>
        </header>
        <TabsRoot v-model="current" class="flex min-h-0 flex-1 flex-col">
          <TabsList
            aria-label="教程章节"
            class="grid shrink-0 grid-cols-3 gap-1 border-b border-slate-200 bg-slate-50 p-2 sm:grid-cols-6 sm:px-5"
          >
            <TabsTrigger
              v-for="(lesson, index) in shippingLessons"
              :key="lesson.label"
              :value="index"
              class="min-h-9 cursor-pointer rounded-md text-sm font-semibold text-slate-600 hover:bg-teal-50 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-teal-800 data-[state=active]:bg-teal-800 data-[state=active]:text-white"
            >
              {{ lesson.label }}
            </TabsTrigger>
          </TabsList>
          <TabsContent
            v-for="(lesson, index) in shippingLessons"
            :key="lesson.label"
            :value="index"
            class="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-teal-700 sm:px-6"
          >
            <h3 class="text-base font-bold text-teal-950 sm:text-lg">{{ lesson.title }}</h3>
            <ol class="mt-4 space-y-3">
              <li v-for="([title, detail], n) in lesson.steps" :key="title" class="flex gap-3 text-sm leading-6">
                <span
                  class="size-6 shrink-0 rounded-full bg-teal-50 text-center font-bold text-teal-800"
                  aria-hidden="true"
                  >{{ n + 1 }}</span
                >
                <div>
                  <h4 class="font-bold">{{ title }}</h4>
                  <p class="text-slate-600">{{ detail }}</p>
                </div>
              </li>
            </ol>
            <aside class="mt-4 flex gap-2 rounded-lg bg-teal-50 p-3 text-sm leading-6 text-teal-950">
              <Lightbulb class="mt-1 size-4 shrink-0 text-teal-700" aria-hidden="true" />
              <p>{{ lesson.hint }}</p>
            </aside>
          </TabsContent>
        </TabsRoot>
        <footer class="flex shrink-0 items-center gap-2 border-t border-slate-200 px-4 py-3 sm:px-6">
          <span class="mr-auto text-sm text-slate-600 tabular-nums" aria-live="polite">
            {{ current + 1 }} / {{ shippingLessons.length }}
            <span class="sr-only">{{ shippingLessons[current]?.label }}</span>
          </span>
          <Button type="button" variant="outline" :disabled="current === 0" @click="current--">
            <ChevronLeft aria-hidden="true" />上一节
          </Button>
          <Button type="button" class="bg-teal-800 text-white hover:bg-teal-900" @click="advance">
            <template v-if="current < shippingLessons.length - 1">
              下一节<span class="hidden sm:inline">{{ shippingLessons[current + 1]?.label }}</span
              ><ChevronRight aria-hidden="true" />
            </template>
            <template v-else>完成</template>
          </Button>
        </footer>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
