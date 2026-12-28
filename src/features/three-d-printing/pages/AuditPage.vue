<script setup lang="ts">
import { useWorkspaceContext } from "../context";
import TdpButton from "../components/TdpButton.vue";
import { chinaTime } from '../printerPresentation';
import { RotateCcw, RefreshCw } from "@lucide/vue";
const {
  auditEvents,
  auditLoading,
  auditError,
  loadAudit,
  deletedRecords,
  saving,
  canOperate,
  canReadAudit,
  settingsForm,
  settingsDirty,
  resetSettings,
  saveSettings,
  restoreRecord,
  History,
  Save,
  Settings2,
} = useWorkspaceContext();
</script>
<template>
  <section class="audit-layout">
    <form class="panel-card p-5" @submit.prevent="saveSettings">
      <div class="section-heading">
        <div>
          <h2><Settings2 :size="17" aria-hidden="true" />计费设置</h2>
          <p>用于当前成本估算与自动报价。保存不会重算已有记录的历史快照。</p>
        </div>
      </div>
      <div class="space-y-3">
        <label
          >机器数量<input
            v-model.number="settingsForm.machine_count"
            :disabled="!canOperate"
            min="1"
            max="100"
            type="number" /></label
        ><label
          >单机每日电费<input
            v-model.number="settingsForm.electricity_per_machine_day"
            :disabled="!canOperate"
            min="0"
            step="0.01"
            type="number" /></label
        ><label
          >每日人工<input
            v-model.number="settingsForm.labor_per_day"
            :disabled="!canOperate"
            min="0"
            step="0.01"
            type="number" /></label
        ><label
          >材料损耗系数<input
            v-model.number="settingsForm.material_loss_rate"
            :disabled="!canOperate"
            min="0.01"
            step="0.01"
            type="number" /></label
        ><label
          >利润率(%)<input
            v-model.number="settingsForm.profit_rate_percent"
            :disabled="!canOperate"
            min="0"
            step="0.1"
            type="number"
        /></label>
      </div>
      <p v-if="settingsDirty" role="status" class="change-note">设置尚未保存。保存后将影响后续的计费与报价。</p>
      <TdpButton
        v-if="canOperate"
        class="mt-4"
        tone="primary"
        type="submit"
        :busy="saving"
      >
        <template #icon><Save class="size-4" /></template>保存设置
      </TdpButton>
      <TdpButton v-if="canOperate && settingsDirty" class="mt-4 ml-2" tone="secondary" :disabled="saving" @click="resetSettings">取消修改</TdpButton>
    </form>
    <div v-if="canReadAudit" class="panel-card p-5 revoked-list">
      <h2>已撤销记录（最近500条）</h2>
      <p class="text-sm text-slate-500">
        恢复后重新检查库存；缺料记录需补料后编辑重试。迁移历史凭证不重放期初库存。
      </p>
      <p v-if="auditLoading" role="status" class="tdp-empty">正在加载已撤销记录…</p>
      <p v-else-if="!auditError && !deletedRecords.length" class="tdp-empty">暂无已撤销记录</p>
      <div
        v-for="record in deletedRecords"
        :key="record.id"
        class="flex items-center justify-between gap-3 border-b py-3"
      >
        <span
          >{{ record.business_date }} · {{ record.product_name }} ·
          {{ record.machine_no }}号机</span
        ><TdpButton
          v-if="canOperate"
          tone="secondary"
          :disabled="saving"
          @click="restoreRecord(record)"
        >
          <template #icon><RotateCcw :size="16" /></template>恢复记录
        </TdpButton>
      </div>
    </div>
    <div class="panel-card p-5 audit-log">
      <div class="section-heading">
        <div>
          <h2><History :size="17" aria-hidden="true"/>审计记录</h2>
          <p>远程控制、图片、库存和业务变更均保留操作人及时间。</p>
        </div>
        <TdpButton v-if="canReadAudit" :busy="auditLoading" @click="loadAudit"><template #icon><RefreshCw :size="15" /></template>刷新审计</TdpButton>
      </div>
      <div
        v-if="!canReadAudit"
        class="rounded-xl bg-slate-50 p-6 text-sm text-slate-500"
      >
        当前岗位无审计查看权限。
      </div>
      <p v-else-if="auditError" class="legacy-error" role="alert">{{ auditError }}</p>
      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>时间（北京）</th>
              <th>操作人</th>
              <th>对象</th>
              <th>动作</th>
              <th>详情</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="event in auditEvents" :key="event.id">
              <td :title="event.created_at">{{ chinaTime(event.created_at, true) }}</td>
              <td>{{ event.actor_name || event.actor_type }}</td>
              <td>
                {{ event.entity_type }}<small>{{ event.entity_id }}</small>
              </td>
              <td>
                <span class="tag">{{ event.action }}</span>
              </td>
              <td class="max-w-md">
                <pre class="whitespace-pre-wrap text-xs">{{
                  JSON.stringify(event.detail, null, 2)
                }}</pre>
              </td>
            </tr>
            <tr v-if="!auditEvents.length"><td colspan="5">{{ auditLoading ? '加载中…' : auditError ? '读取失败，请刷新审计。' : '暂无审计记录' }}</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>
<style scoped>
.audit-layout { display: grid; grid-template-columns: minmax(0,1fr); gap: 18px; }
.audit-layout h2 { font-weight: 660; font-size: 17px; display: flex; align-items: center; gap: 7px; margin-bottom: 6px; }
.audit-layout .section-heading p, .revoked-list p { font-size: 13px; line-height: 1.7; }
.audit-layout form { background: linear-gradient(155deg,#f5fcfa,#fff 55%); }
.audit-layout form label { display: flex; align-items: center; justify-content: space-between; font-size: 13px; gap: 6px; }
.audit-layout form input { width: 45%; margin: 0; text-align: right; }
.revoked-list { max-height: 490px; overflow-y: auto; }
.revoked-list > div { flex-wrap: wrap; font-size: 14px; overflow-wrap: anywhere; }
.change-note { background: #fff6de; color: #805005; padding: 10px; margin-top: 15px; border-radius: 10px; font-size: 13px; }
.audit-log { grid-column: 1/-1; }
.audit-log pre { text-align: left; overflow-wrap: anywhere; background: var(--tdp-surface-inset); padding: 12px; border-radius: 10px; max-height: 16rem; overflow: auto; }
@media(min-width: 1060px) { .audit-layout:has(.revoked-list) { grid-template-columns: minmax(340px, .85fr) minmax(0,1.35fr); } }
</style>
