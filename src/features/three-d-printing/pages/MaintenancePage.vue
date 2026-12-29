<script setup lang="ts">
import { ref } from "vue";
import { threeDPrintingApi } from "@/api/threeDPrinting";
import type { ThreeDMaintenance } from "@/types/threeDPrinting";
import LegacyDialog from "../components/LegacyDialog.vue";
import PageControls from "../components/PageControls.vue";
import TdpButton from "../components/TdpButton.vue";
import { Plus, Search } from "@lucide/vue";
import { useWorkspaceContext } from "../context";
const {
  listPages,
  maintenancePeriod,
  collectionError,
  loadPage,
  dashboard,
  saving,
  mutate,
  errorMessage,
  canOperate,
  maintenanceForm,
  money,
  submitMaintenance,
  removeMaintenance,
  Wrench,
} = useWorkspaceContext();
const showForm = ref(false);
const filters = listPages.maintenance!;
const machine = ref<number | string>(filters.machine_no || "");
function query() {
  filters.machine_no = Number(machine.value || 0);
  void loadPage('maintenance');
}
function clear() {
  filters.q = "";
  machine.value = "";
  maintenancePeriod.from = "";
  maintenancePeriod.to = "";
  query();
}
const editId = ref("");
const revision = ref(1);
function openAdd() {
  editId.value = "";
  Object.assign(maintenanceForm, {
    business_date: new Date().toLocaleDateString("en-CA"),
    machine_no: 0,
    maintenance_type: "日常保养",
    description: "",
    cost: 0,
    vendor: "",
    remark: "",
  });
  showForm.value = true;
}
function edit(item: ThreeDMaintenance) {
  editId.value = item.id;
  revision.value = item.revision;
  for (const key of Object.keys(
    maintenanceForm,
  ) as (keyof typeof maintenanceForm)[])
    Object.assign(maintenanceForm, { [key]: item[key] });
  showForm.value = true;
}

async function saveForm() {
  if (editId.value)
    await mutate(
      () =>
        threeDPrintingApi.updateMaintenance(editId.value, {
          factory_id: "huakang-a",
          ...maintenanceForm,
          revision: revision.value,
        }),
      "维修记录已更新",
    );
  else await submitMaintenance();
  if (!errorMessage.value) showForm.value = false;
}
</script>
<template>
  <template v-if="dashboard">
    <section class="maintenance">
      <form class="maintenance-query collection-filters" @submit.prevent="query">
        <label>机号<input v-model.number="machine" type="number" min="1" max="28" placeholder="全部" /></label>
        <label>开始日期<input v-model="maintenancePeriod.from" type="date" :max="maintenancePeriod.to" /></label>
        <label>结束日期<input v-model="maintenancePeriod.to" type="date" :min="maintenancePeriod.from" /></label>
        <label>记录 ID<input v-model="filters.q" type="search" placeholder="查找记录 ID" maxlength="100" /></label>
        <TdpButton tone="soft" type="submit" :busy="filters.busy"><template #icon><Search :size="16" /></template>查询</TdpButton>
        <TdpButton :disabled="filters.busy" @click="clear">重置</TdpButton>
        <TdpButton v-if="canOperate" tone="primary" @click="openAdd"><template #icon><Plus :size="16" /></template>添加维修记录</TdpButton>
      </form>
      <PageControls
        v-if="!collectionError"
        :page="listPages.maintenance!.page"
        :total="listPages.maintenance!.total"
        :busy="listPages.maintenance!.busy"
        @change="loadPage('maintenance', $event)"
      />
      <LegacyDialog v-model:error="errorMessage" :open="showForm" :title="editId ? '编辑维修记录' : '添加维修记录'" @close="!saving && (showForm = false)">
        <form
          v-if="canOperate"
          class="panel-card p-5"
          @submit.prevent="saveForm"
        >
          <div class="section-heading">
            <div>
              <h2>新增维护记录</h2>
              <p>保养、维修和耗材更换统一纳入成本。</p>
            </div>
          </div>
          <div class="form-grid">
            <label
              >日期<input
                v-model="maintenanceForm.business_date"
                required
                type="date" /></label
            ><label
              >机号(0=公共)<input
                v-model.number="maintenanceForm.machine_no"
                min="0"
                max="100"
                type="number" /></label
            ><label
              >类型<input
                v-model="maintenanceForm.maintenance_type"
                required /></label
            ><label
              >费用<input
                v-model.number="maintenanceForm.cost"
                min="0"
                step="0.01"
                type="number" /></label
            ><label>供应商<input v-model="maintenanceForm.vendor" /></label
            ><label class="md:col-span-2"
              >维护内容<input
                v-model="maintenanceForm.description"
                required /></label
            ><label class="md:col-span-2"
              >备注<input v-model="maintenanceForm.remark"
            /></label>
          </div>
          <TdpButton class="mt-4" tone="primary" type="submit" :busy="saving"><template #icon><Wrench class="size-4" /></template>保存维护记录</TdpButton>
        </form>
      </LegacyDialog>
      <div v-if="!collectionError" class="panel-card p-5">
        <div class="section-heading">
          <div>
            <h2><Wrench :size="17" aria-hidden="true" />维护历史</h2>
            <p>共 {{ filters.total }} 条 · 按登记时间倒序</p>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>日期</th>
                <th>机台</th>
                <th>类型</th>
                <th>内容</th>
                <th>供应商</th>
                <th>费用</th>
                <th v-if="canOperate">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in dashboard.maintenance" :key="item.id">
                <td>{{ item.business_date }}</td>
                <td><b class="machine-ref">{{ item.machine_no ? `#${item.machine_no}` : "公共" }}</b></td>
                <td><span class="tag">{{ item.maintenance_type }}</span></td>
                <td>
                  {{ item.description }}<small>{{ item.remark }}</small>
                </td>
                <td>{{ item.vendor || "—" }}</td>
                <td><b>{{ money(item.cost) }}</b></td>
                <td v-if="canOperate"><div class="row-actions" :inert="saving">
                  <button class="mr-3 text-blue-700" @click="edit(item)">
                    编辑
                  </button>
                  <button
                    class="danger"
                    type="button"
                    @click="removeMaintenance(item)"
                  >
                    删除
                  </button>
                </div></td>
              </tr>
              <tr v-if="!dashboard.maintenance.length"><td :colspan="canOperate ? 7 : 6" role="status">{{ filters.busy ? '正在查询…' : errorMessage ? '查询失败，请重试。' : '暂无匹配的维修记录' }}</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </template>
</template>
<style scoped>
.maintenance-query { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; }
.maintenance-query label { flex: 1 1 155px; min-width: 0; }
.maintenance-query label:first-child { flex: 0 1 100px; }
.maintenance-query label input { display: block; width: 100%; min-width: 0; margin-top: 6px; }
.maintenance .section-heading > div { display: flex; align-items: center; gap: 15px; flex-wrap: wrap; }
.maintenance h2 { display: flex; gap: 8px; align-items: center; }
.maintenance h2 svg, .machine-ref { color: var(--primary); }
.maintenance .section-heading p { font-size: 13px; margin: 0; }
.maintenance td:nth-child(4) { text-align: left; max-width: 270px; }
.maintenance td:nth-child(4) small { white-space: normal; overflow-wrap: anywhere; color: var(--tdp-muted); }
.maintenance td:first-child { white-space: nowrap; }
</style>
