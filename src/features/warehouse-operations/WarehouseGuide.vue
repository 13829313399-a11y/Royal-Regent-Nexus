<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { X } from '@lucide/vue'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui'
import { useAuthStore } from '@/stores/auth'
import { fabricInitializationAccess, WAREHOUSE_FACTORY, warehousePath, type WarehouseWorkspace } from './navigation'

import FabricUsageGuide from './FabricUsageGuide.vue'
import type { FabricGuideDestination } from './fabricUsageGuide'

const router = useRouter()
const auth = useAuthStore()
const setupAccess = computed(() => fabricInitializationAccess(auth))
const props = defineProps<{ warehouse: WarehouseWorkspace }>()
const open = defineModel<boolean>('open', { required: true })
const search = ref('')
const instructions = [
  {
    "title": "日常收发与加工交接",
    "paragraphs": [
      "库存台账按物料名称、数量和仓位显示已入库物料，正式仓位的库存每行可直接出库或调仓，也可勾选后批量出库。旧记录显示“仓位待核实”时，先由有更正权限的人员核实关联，原数量不变。出库填写领用方和本次数量，有领料申请时再关联；放产单分配选填，填写后合计须等于出库数量。普通用途和备注选填。质检由 QC 模块负责，仓库不再登记质检；已有暂停或不合格记录仍限制出库。退料关联原发出，调仓保留原批次信息、总量不变。",
      "半成品每轮发出关联加工任务；回货分别填写实际产出与本轮核销发出量，跨单位不自动换算。包装发出与仓库代录接收回执分开，实际接收人必填，接收依据选填。返工可建立新任务并选择退回批次，旧加工轮次保留。",
      "半成品仓期初和盘点、正式月结确认尚未开放。"
    ]
  },
  {
    "title": "查看单据字段样式",
    "paragraphs": [
      "工作看板提供收料单、发料单和库存详情预览；收料入库、库存管理也有对应入口。可以临时填写字段，再切换到详情核对。关闭或离开会清空预览内容，不保存单据、不增加库存；已有填写时会提示确认清空。",
      "临时预览不自动换算、合计或生成金额；布料实际入库请从待收料的采购明细行或送货单办理。实际发料可直接从库存台账办理，有领料申请时再关联；布料扫码收发已接通，半成品扫码尚待接入。"
    ]
  },
  {
    "title": "准备基础资料，再衔接实际收发",
    "paragraphs": [
      "两仓入库、退料入仓和调入必须选择已启用的正式仓位；没有仓位时先在基础资料建档。停用仓位可发出或调走已有库存，不能新增入库。不能通过修改仓位资料移动实物。",
      "半成品仓接收外发、车间和手工回货，区分加工状态；二次加工的发出、回收与包装交接分别记录。",
      "需求、送货、实收和实发分别保留。质量由 QC 核实，缺价保留待核依据；期初库存需先确认实物、账期和正式账。",
      "每次实际收发应保留原单、批次、仓位与经办人。库存汇总和月报从同一份收发流水形成，更正保留原记录。"
    ]
  }
]
const visibleInstructions = computed(() => instructions.filter(section =>
  [section.title, ...section.paragraphs].some(text => text.includes(search.value.trim()))))
async function openDestination(destination: FabricGuideDestination) {
  const failure = await router.push({ path: destination.path, query: destination.query })
  if (!failure || router.currentRoute.value.fullPath === router.resolve(destination).fullPath) open.value = false
}
const sections = computed(() => props.warehouse.sections.filter(section => [section.title, section.description, ...section.views.flatMap(view => [view.title, view.description, ...view.columns])].join(' ').includes(search.value.trim())))
</script>

<template>
  <FabricUsageGuide v-if="warehouse.id === 'fabric-warehouse' && open" :setup-access="setupAccess" @close="open = false" @navigate="openDestination" />
  <DialogRoot v-else-if="warehouse.id !== 'fabric-warehouse'" v-model:open="open">
    <DialogPortal>
      <DialogOverlay class="warehouse-guide-overlay" />
      <DialogContent class="warehouse-guide">
        <header class="warehouse-guide-heading"><div><DialogTitle>{{ warehouse.title }}使用说明</DialogTitle><DialogDescription>半成品仓可登记加工任务、实际收货、分批加工发回和包装交接。外部接口、历史导入和月结尚待建设。</DialogDescription></div><DialogClose class="warehouse-guide-close" aria-label="关闭使用说明"><X :size="20" /></DialogClose></header>
        <div class="warehouse-guide-body">
          <label class="warehouse-guide-search">查找说明<input v-model="search" type="search" aria-label="查找仓库使用说明" placeholder="栏目 / 业务分区 / 字段" /></label>
          <section v-for="section in visibleInstructions" :key="section.title" class="warehouse-guide-intro">
            <h3>{{ section.title }}</h3>
            <p v-for="paragraph in section.paragraphs" :key="paragraph">{{ paragraph }}</p>
          </section>
          <section v-for="section in sections" :key="section.path" class="warehouse-guide-section"><h3>{{ section.title }}</h3><p>{{ section.description }}</p><ul><li v-for="view in section.views" :key="view.id"><RouterLink :to="{ path: warehousePath(warehouse, section.path), query: { factory: WAREHOUSE_FACTORY, view: view.id } }" @click="open = false">{{ view.title }}</RouterLink><p>{{ view.description }}</p></li></ul></section>
          <p v-if="!sections.length && !visibleInstructions.length" role="status">没有匹配的说明，请换一个栏目或字段名称。</p>
        </div>
        <footer class="warehouse-guide-footer">点击业务分区可查看对应页面；打开或关闭说明不会登记业务。</footer>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
