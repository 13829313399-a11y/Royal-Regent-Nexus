<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { ChevronDown, Check, LockKeyhole } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { stageLabels, subcontractReturnable, type Stage, type SubOrder, type SubWorkspace } from '@/api/fabricSubcontract'
import { fabricQuantity } from './fabricDisplay'
import { fabricRollStock } from './fabricRollIssue'
import { remaining, engineeringRolls, subcontractNeedsSupply, sendableSubcontractInputs } from './operations'
import FabricSubcontractProgress from './FabricSubcontractProgress.vue'

const props = defineProps<{
  order: SubOrder; data: SubWorkspace; locked: boolean
  restrictedReceiptIds?: ReadonlySet<string>
}>()
const emit = defineEmits<{ start: [kind: Stage, target?: string] }>()
const open = computed(() => !props.order.closure)
const canChange = computed(() => open.value && props.data.can_operate)
const positive = (n?: string) => Number(n) > 0
const supplying = computed(() => subcontractNeedsSupply(props.order))
const required = computed(() => props.order.requirements?.map(line => ({
  line, due: remaining(line.planned, line.net_sent),
  inStock: engineeringRolls(props.order, props.data.stock, line.id).length > 0,
})))
const carried = computed(() => props.order.inputs.length > 0 && props.order.inputs.every(line => line.cutover_raw_outside !== undefined))
const raw = computed(() => {
  const limits = new Map(sendableSubcontractInputs(props.order.inputs, props.data.stock).map(row => [row.batch.id, row.max]))
  return props.order.inputs.map(line => ({
    line, max: limits.get(line.id),
    due: remaining(line.planned, line.net_sent ?? line.sent),
  }))
})
const products = computed(() => props.order.outputs.map(line => ({
  line,
  deliveries: props.order.events.filter(e => e.kind === 'DELIVER' && !e.voided && e.target_id === line.id && positive(e.remaining)),
  stock: props.order.batches.filter(b => b.output_id === line.id && positive(b.available) && !['HOLD', 'REJECTED'].includes(b.quality_status ?? '')),
})))
const waiting = computed(() => products.value.some(row => positive(row.line.uncounted)))
const lossPending = computed(() => props.order.loss_approvals?.some(item => item.status === 'PENDING'))
const extra = computed(() => {
  const { order } = props
  const actions: Stage[] = []
  if (!order.closure) {
    const sent = order.events.filter(e => e.kind === 'SEND' && !e.voided)
    if (sent.some(e => positive(subcontractReturnable(e)))) actions.push('RAW_RETURN')
    if (order.rework_batches?.some(b => positive(b.rework_limit))) actions.push('REWORK')
    if (sent.some(e => positive(e.remaining))) actions.push('SIGN')
  }
  if (!order.source_no) actions.push('SOURCE')
  return actions
})
</script>

<template>
  <div class="sub-flow" :role="data.can_operate ? 'group' : undefined" :aria-label="data.can_operate ? '单内操作' : undefined">
    <section class="flow-block" aria-label="加工需求">
      <header><h3><span>1</span>加工需求</h3><small class="paper-lock"><LockKeyhole :size="14" />料号和数量已锁定</small></header>
      <div v-for="product in order.outputs" :key="product.id" class="flow-part paper-product">
        <span><b>{{ product.item_name }}</b>　{{ product.item_code }}<template v-if="product.article_no"> · 货号 {{ product.article_no }}</template></span>
        <strong>应回 {{ fabricQuantity(product.planned) }} {{ product.unit }}</strong>
      </div>
    </section>
    <section class="flow-block" aria-label="发原料给加工厂">
      <header><h3><span>2</span>按单发料</h3>
        <small v-if="!open">已结单</small>
        <small v-else-if="carried">切账原料已发出，无需重复发料</small>
        <small v-else-if="!supplying">产物已收齐，停止发料</small>
        <small v-else>{{ required ? '仅可选工程单指定的原料' : '按原单登记的批次发料' }}</small>
      </header>
      <template v-if="required">
        <div v-for="{line, due, inStock} in required" :key="line.id" class="flow-line">
          <div class="flow-item"><strong>{{ line.item_name }}</strong><small>{{ line.item_code }}</small></div>
          <div class="flow-qty"><small>工程用量</small>{{ fabricQuantity(line.planned) }} {{ line.unit }}</div>
          <div class="flow-qty"><small>净发</small>{{ fabricQuantity(line.net_sent) }} {{ line.unit }}</div>
          <div class="flow-qty" :class="{due:supplying && positive(due)}"><small>{{ supplying ? '待发' : '未发' }}</small>{{ fabricQuantity(due) }} {{ line.unit }}</div>
          <div class="flow-action">
            <Button v-if="canChange && inStock" size="sm" :disabled="locked" :aria-label="'选卷发料 ' + line.item_name"
              @click="emit('start','SEND',line.id)">选卷发料</Button>
            <small v-else-if="!positive(due)" class="flow-done"><Check :size="15" />已发完</small>
            <small v-else-if="supplying && !inStock">暂无匹配库存</small>
          </div>
        </div>
      </template>
      <div v-else>
      <p v-if="!raw.length" class="flow-note">原单没有登记本仓供料。如需供料，请核对工程单。</p>
      <div v-for="{line, due, max} in raw" :key="line.id" class="flow-line" :data-raw-id="line.id">
        <div class="flow-item">
          <strong v-if="line.cutover_raw_outside !== undefined">{{ line.item_name }} · 切账在外</strong>
          <RouterLink v-else :to="fabricRollStock(line.id)">{{ line.item_name }}</RouterLink>
          <small>{{ [line.item_code, line.location, line.lot && '缸 ' + line.lot, line.roll_no && '卷 ' + line.roll_no].filter(Boolean).join(' · ') }}</small>
          <small v-if="positive(line.returned)">已发 {{ fabricQuantity(line.sent) }} {{ line.unit }}，已退 {{ fabricQuantity(line.returned) }} {{ line.unit }}，净发 {{ fabricQuantity(line.net_sent ?? line.sent) }} {{ line.unit }}</small>
        </div>
        <div class="flow-qty"><small>计划</small>{{ fabricQuantity(line.planned) }} {{ line.unit }}</div>
        <div class="flow-qty"><small>{{ positive(line.returned) ? '净发' : '已发' }}</small>{{ fabricQuantity(line.net_sent ?? line.sent) }} {{ line.unit }}</div>
        <div v-if="line.cutover_raw_outside !== undefined" class="flow-qty"><small>已退</small>{{ fabricQuantity(line.returned ?? '0') }} {{ line.unit }}</div>
        <div v-else class="flow-qty" :class="{due: supplying && positive(due)}"><small>{{ supplying ? '待发' : '未发' }}</small>{{ fabricQuantity(due) }} {{ line.unit }}
          <small v-if="supplying && max && Number(max) < Number(due)">可发 {{ fabricQuantity(max) }} {{ line.unit }}</small>
        </div>
        <div class="flow-action">
          <small v-if="line.cutover_raw_outside !== undefined">{{ open ? '切账承接' : '已结单' }}</small>
          <Button v-else-if="canChange && supplying && max" size="sm" :disabled="locked" :aria-label="'办理发料 ' + line.item_name + ' ' + line.roll_no"
            data-send @click="emit('start','SEND',line.id)">办理发料</Button>
          <small v-else-if="!open">已结单</small>
          <small v-else-if="!positive(due)" class="flow-done"><Check :size="15" />已发完</small>
          <small v-else-if="supplying && !max">本批暂无可发库存</small>
        </div>
      </div>
      </div>
    </section>

    <section class="flow-block" aria-label="加工厂送回">
      <header><h3><span>3</span>加工厂送回</h3></header>
      <template v-for="{line, deliveries} in products" :key="line.id">
        <div class="flow-line">
          <div class="flow-item"><strong>{{ line.item_name }}</strong><small>{{ line.item_code }}<template v-if="line.article_no"> · 货号 {{ line.article_no }}</template><template v-if="positive(line.reworked)"> · 退厂返工 {{ fabricQuantity(line.reworked) }} {{ line.unit }}</template></small>
            <small v-if="positive(line.closed_shortfall)">结单少回 {{ fabricQuantity(line.closed_shortfall) }} {{ line.unit }}</small>
            <small v-if="open && positive(line.undelivered)">尚未送回 {{ fabricQuantity(line.undelivered) }} {{ line.unit }}</small>
            <small v-if="deliveries.length === 1">送货单 {{ deliveries[0]?.voucher }} · {{ deliveries[0]?.business_date }}</small>
          </div>
          <div class="flow-qty"><small>应回</small>{{ fabricQuantity(line.planned) }} {{ line.unit }}</div>
          <div class="flow-qty"><small>净实收</small>{{ fabricQuantity(line.received) }} {{ line.unit }}</div>
          <div class="flow-qty" :class="{due:positive(line.uncounted)}"><small>待点收</small>{{ fabricQuantity(line.uncounted) }} {{ line.unit }}</div>
          <div class="flow-action">
            <Button v-if="canChange && deliveries.length === 1" size="sm" :disabled="locked"
              :aria-label="'办理点收 ' + deliveries[0]!.voucher" @click="emit('start','RECEIVE',deliveries[0]!.id)">办理点收</Button>
            <Button v-if="canChange && positive(line.undelivered)" size="sm" :variant="deliveries.length ? 'outline' : 'default'"
              :disabled="locked" @click="emit('start','DELIVER',line.id)">登记到货</Button>
            <small v-if="!open">已结单</small>
            <small v-else-if="!positive(line.outstanding) && !positive(line.uncounted)" class="flow-done"><Check :size="15" />已收齐</small>
            <small v-else-if="positive(line.uncounted) && !deliveries.length">请核对送货凭证</small>
          </div>
        </div>
        <template v-if="deliveries.length > 1">
          <div v-for="d in deliveries" :key="d.id" class="flow-part">
            <span>送货单 {{ d.voucher }} · {{ d.business_date }}</span>
            <strong>待点收 {{ fabricQuantity(d.remaining!) }} {{ d.unit }}</strong>
            <Button v-if="canChange" size="sm" :disabled="locked" :aria-label="'办理点收 ' + d.voucher" @click="emit('start','RECEIVE',d.id)">办理点收</Button>
          </div>
        </template>
      </template>
    </section>

    <section class="flow-block" aria-label="部门领用">
      <header><h3><span>4</span>部门领用</h3></header>
      <template v-for="{line, stock} in products" :key="line.id">
        <FabricSubcontractProgress :order="order" :output="line" :restricted-receipt-ids="restrictedReceiptIds">
          <template #summary="{issued, returned, ambiguous, restricted, checking}">
            <div class="flow-line">
              <div class="flow-item"><strong>{{ line.item_name }}</strong>
                <small>{{ line.item_code }}<template v-if="line.article_no"> · 货号 {{ line.article_no }}</template><template v-if="stock.length === 1"> · {{ [stock[0]?.location, stock[0]?.lot, stock[0]?.roll_no].filter(Boolean).join(' · ') }}</template></small>
                <small v-if="positive(returned)">车间已退 {{ returned }} {{ line.unit }}</small>
                <small v-if="ambiguous">含裁床 / 台账领用，请核对流水</small>
              </div>
              <div class="flow-qty"><small>净实收</small>{{ fabricQuantity(line.received) }} {{ line.unit }}</div>
              <div class="flow-qty"><small>{{ ambiguous ? '单内已领' : '已领用' }}</small>{{ issued }} {{ line.unit }}</div>
              <div class="flow-qty" :class="{due:positive(line.available)}"><small>可领用</small>{{ fabricQuantity(line.available) }} {{ line.unit }}</div>
              <div class="flow-action">
                <Button v-if="data.can_operate && stock.length === 1" size="sm" :disabled="locked"
                  :aria-label="'办理领用 ' + line.item_name" @click="emit('start','ISSUE',stock[0]!.id)">办理领用</Button>
                <small v-else-if="!stock.length">{{ restricted ? '有暂停 / 不合格库存' : checking ? '批次状态待核对' : !positive(line.received) && open ? '待点收入库' : '暂无可领库存' }}</small>
                <small v-else-if="stock.length > 1">按下方批次领用</small>
              </div>
            </div>
          </template>
        </FabricSubcontractProgress>
        <template v-if="stock.length > 1">
          <div v-for="batch in stock" :key="batch.id" class="flow-part">
            <span>{{ [batch.location, batch.lot && '缸 ' + batch.lot, batch.roll_no && '卷 ' + batch.roll_no, batch.customer_name].filter(Boolean).join(' · ') }}</span>
            <strong>可领 {{ fabricQuantity(batch.available!) }} {{ batch.unit }}</strong>
            <Button v-if="data.can_operate" size="sm" :disabled="locked" :aria-label="'办理领用 ' + batch.location + ' ' + batch.roll_no" @click="emit('start','ISSUE',batch.id)">办理领用</Button>
          </div>
        </template>
      </template>
    </section>

    <section v-if="data.can_operate && (open || extra.length)" class="flow-block flow-other">
      <header><h3><span>5</span>其他处理</h3>
        <small v-if="waiting">还有到货未点收，点收后再结单。</small>
        <small v-else-if="lossPending">损耗结单待审批</small>
        <Button v-else-if="open" size="sm" variant="outline" :disabled="locked" @click="emit('start','CLOSE')">手动结单</Button>
      </header>
      <details v-if="extra.length">
        <summary>退料、返工及其他操作<ChevronDown :size="16" /></summary>
        <div class="sub-extra-actions">
          <Button v-for="action in extra" :key="action" variant="outline" size="sm" :disabled="locked" @click="emit('start',action)">{{ stageLabels[action] }}</Button>
        </div>
      </details>
    </section>
  </div>
</template>
