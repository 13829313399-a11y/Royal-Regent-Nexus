<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useScheduleAdvice, adviceFor } from "../scheduleAdvice";
import ScheduleHint from "../components/ScheduleHint.vue";
import LegacyDialog from "../components/LegacyDialog.vue";
import ProductPicker from "../components/ProductPicker.vue";
import PageControls from "../components/PageControls.vue";
import TdpButton from "../components/TdpButton.vue";
import { Plus, Search, Route, RefreshCw } from "@lucide/vue";
import { useWorkspaceContext } from "../context";
const {
  scheduleEditId,
  editSchedule,
  listPages,
  collectionError,
  loadPage,
  dashboard,
  saving,
  errorMessage,
  canOperate,
  scheduleForm,
  chooseScheduleProduct,
  submitSchedule,
  changeScheduleStatus,
  removeSchedule,
  CalendarDays,
  Trash2,
  todayText,
} = useWorkspaceContext();
const showForm = ref(!!scheduleEditId.value && canOperate.value);
const statusNames = { pending: '待排', printing: '打印中', done: '已完成', cancelled: '已取消' };
const priorities = { high: '高', normal: '普通', low: '低' };
const { suggestions, notice, adviceError, calculating, refreshAdvice } = useScheduleAdvice();
const queue = computed(() => dashboard.value?.schedules.map(item => ({
  item, advice: adviceFor(item, suggestions.value),
})) ?? []);
watch(() => dashboard.value?.schedules.map(s => [s.id,s.revision].join(':')).join(','),
  () => { if (dashboard.value?.schedules.some(s => s.status === 'pending')) void refreshAdvice(); },
  { immediate: true });
function closeForm() {
  if (saving.value) return;
  showForm.value = false;
  scheduleEditId.value = "";
}
function openAdd() {
  scheduleEditId.value = "";
  Object.assign(scheduleForm, {
    business_date: todayText(),
    product_id: "",
    product_name: "",
    customer: "",
    material_name: "",
    weight_g: 1,
    quantity: 1,
    machine_no: 0,
    priority: "normal",
    status: "pending",
    remark: "",
  });
  showForm.value = true;
}
watch(
  () => scheduleEditId.value,
  (value) => {
    if (value) showForm.value = true;
  },
);
async function saveForm() {
  await submitSchedule();
  if (!errorMessage.value) showForm.value = false;
}
</script>
<template>
  <template v-if="dashboard">
    <section class="tdp-planning">
      <form
        class="collection-filters flex flex-wrap gap-3 rounded-xl border bg-white p-3"
        @submit.prevent="loadPage('schedules')"
      >
        <input
          v-model="listPages.schedules!.q"
          placeholder="搜索名称 / 客户 / 材料" aria-label="搜索排期" maxlength="100"
          class="rounded border p-2"
        /><TdpButton tone="soft" type="submit" :busy="listPages.schedules!.busy"><template #icon><Search :size="16" /></template>查询</TdpButton>
        <TdpButton v-if="canOperate" tone="primary" @click="openAdd"><template #icon><Plus :size="16" /></template>添加排期</TdpButton>
      </form>
      <PageControls
        v-if="!collectionError"
        :page="listPages.schedules!.page"
        :total="listPages.schedules!.total"
        :busy="listPages.schedules!.busy"
        @change="loadPage('schedules', $event)"
      />
      <LegacyDialog v-model:error="errorMessage" :open="showForm" :title="scheduleEditId ? '编辑计划' : '新增生产计划'" @close="closeForm">
        <form
          v-if="canOperate"
          class="panel-card p-5"
          @submit.prevent="saveForm"
        >
          <div class="section-heading">
            <div>
              <h2>
                {{ scheduleEditId ? "编辑计划（确认后保存）" : "新增生产计划" }}
              </h2>
              <p>计划可分配机台并按待排、打印、完成、取消流转。</p>
            </div>
          </div>
          <p class="mb-4 text-sm text-slate-600">确认机台和交期后保存。保存只更新生产计划，不会启动打印。</p>
          <div class="form-grid">
            <label
              >日期<input
                v-model="scheduleForm.business_date"
                required
                type="date" /></label
            ><label
              >产品<ProductPicker
                v-model="scheduleForm.product_id"
                @selected="chooseScheduleProduct" /></label
            ><label
              >产品名称<input
                v-model="scheduleForm.product_name"
                required /></label
            ><label>客户<input v-model="scheduleForm.customer" /></label
            ><label
              >材料<input
                v-model="scheduleForm.material_name"
                required /></label
            ><label
              >单件重量(g)<input
                v-model.number="scheduleForm.weight_g"
                min="0.01"
                step="0.01"
                type="number" /></label
            ><label
              >数量<input
                v-model.number="scheduleForm.quantity"
                min="1"
                type="number" /></label
            ><label
              >机号(0=待分配)<input
                v-model.number="scheduleForm.machine_no"
                min="0"
                max="100"
                type="number" /></label
            ><label
              >优先级<select v-model="scheduleForm.priority">
                <option value="high">高</option>
                <option value="normal">普通</option>
                <option value="low">低</option>
              </select></label
            ><label class="md:col-span-2"
              >备注<input v-model="scheduleForm.remark"
            /></label>
          </div>
          <TdpButton class="mt-4" tone="primary" type="submit" :busy="saving"><template #icon><CalendarDays class="size-4" /></template>保存计划</TdpButton>
        </form>
      </LegacyDialog>
      <div v-if="!collectionError" class="panel-card plan-queue">
        <div class="section-heading">
          <div>
            <h2><Route :size="18" aria-hidden="true" />计划队列</h2>
            <p v-if="canOperate">建议按设备与材料情况估算。可在生产协同中采用机台，调整计划需保存，不会启动打印。</p>
            <p v-else>可查看计划、推荐机台与交期风险。机台分配由获授权人员办理。</p>
          </div>
          <TdpButton :busy="calculating" @click="refreshAdvice"><template #icon><RefreshCw :size="14"/></template>刷新建议</TdpButton>
        </div>
        <p v-if="adviceError || notice" role="status" class="plan-warning">{{ adviceError || notice }}</p>
        <div class="table-wrap" tabindex="0" role="region" aria-label="计划队列">
          <table>
            <thead>
              <tr>
                <th>交期</th>
                <th>产品</th>
                <th>材料 / 数量</th>
                <th>当前分配</th>
                <th class="advice-cell">机台建议与依据 · 北京时间</th>
                <th>优先级</th>
                <th>状态</th>
                <th v-if="canOperate">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="{ item, advice } in queue" :key="item.id">
                <td class="whitespace-nowrap">{{ item.business_date }}</td>
                <td>
                  <strong>{{ item.product_name }}</strong
                  ><small>{{ item.customer }}</small>
                </td>
                <td>{{ item.material_name }} · {{ item.quantity }}</td>
                <td><span :class="item.machine_no ? 'assigned' : 'unassigned'">{{ item.machine_no ? '已分配 · ' + item.machine_no + ' 号' : '待分配' }}</span></td>
                <td class="advice-cell" :class="{ 'advice-pending': item.status === 'pending' }">
                  <ScheduleHint v-if="advice" :advice="advice" />
                  <span v-else-if="item.status === 'pending'">{{ calculating ? '读取中…' : adviceError ? '读取失败' : suggestions.has(item.id) ? '版本已变化，请刷新' : '暂无建议' }}</span>
                  <span v-else>—</span>
                </td>
                <td :class="{ 'plan-high': item.priority === 'high' }">{{ priorities[item.priority] }}</td>
                <td>
                  <span class="tag">{{ statusNames[item.status] }}</span>
                </td>
                <td v-if="canOperate">
                  <div class="row-actions" :inert="saving">
                    <button
                      type="button"
                      @click="
                        showForm = true;
                        editSchedule(item);
                      "
                    >
                      编辑</button
                    ><button
                      v-if="item.status === 'pending'"
                      type="button"
                      @click="changeScheduleStatus(item, 'printing')"
                    >
                      开始</button
                    ><button
                      v-if="item.status === 'printing'"
                      type="button"
                      @click="changeScheduleStatus(item, 'done')"
                    >
                      完成</button
                    ><button
                      v-if="!['done', 'cancelled'].includes(item.status)"
                      class="danger"
                      type="button"
                      @click="changeScheduleStatus(item, 'cancelled')"
                    >
                      取消</button
                    ><button
                      class="danger"
                      type="button"
                      :aria-label="'删除计划 · ' + item.product_name" @click="removeSchedule(item)"
                    >
                      <Trash2 class="size-3" />
                    </button>
                  </div>
                </td>
              </tr>
              <tr v-if="!queue.length"><td :colspan="canOperate ? 8 : 7" role="status">{{ listPages.schedules!.busy ? '正在读取计划…' : errorMessage ? '读取计划失败' : '暂无匹配的计划' }}</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </template>
</template>
<style scoped>
.tdp-planning { min-width: 0; }
.plan-queue { overflow: hidden; }
.plan-queue .section-heading { align-items: center; margin: 0; padding: 17px 20px; background: #f5f6ff; }
.plan-queue h2 { display: flex; align-items: center; gap: 8px; }
.plan-queue h2 svg { color: #5354b8; }
.plan-queue .section-heading p { font-size: 13px; }
.plan-queue table { min-width: 1020px; }
.plan-queue table :is(th,td) { padding: 14px 9px; }
.plan-queue .row-actions { min-width: 138px; }
.plan-queue td:nth-child(2) { text-align: left; min-width: 115px; max-width: 175px; }
.plan-queue .advice-cell { width: 31%; min-width: 240px; max-width: 320px; background: #f7f8ff; text-align: left; padding-inline: 14px; color: #50568c; }
.plan-queue td.advice-pending { height: 78px; padding-block: 8px; }
.plan-queue th.advice-cell { background: #e9edfc; }
.plan-queue tr:hover .advice-cell { background: #eff1ff; }
.plan-queue .assigned, .plan-queue .unassigned { font-weight: 600; color: #006550; white-space: nowrap; }
.plan-queue .unassigned { color: #665836; }
.plan-high { color: #a23b14 !important; font-weight: bold; }
.plan-warning { padding: 12px 20px; color: #884105; background: #fff7e8; font-size: 13px; }
</style>
