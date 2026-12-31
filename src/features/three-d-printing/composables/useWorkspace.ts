import axios from "axios";
import { createRandomUuid } from "@/lib/randomUuid";
import { formatBusinessDate } from "@/lib/dateTime";
import {
  Activity,
  Archive,
  Boxes,
  CalendarDays,
  CirclePause,
  CirclePlay,
  Download,
  History,
  ImagePlus,
  PackagePlus,
  Printer,
  RefreshCw,
  Save,
  Settings2,
  ShieldCheck,
  Trash2,
  Wrench,
} from "@lucide/vue";
import {
  computed,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  watch,
} from "vue";
import { useRouter } from "vue-router";
import { getApiErrorMessage } from "@/lib/http";
import { threeDPrintingApi } from "@/api/threeDPrinting";
import { useThreeDLive } from "@/composables/useThreeDLive";
import { usePrinterSnapshots } from "./usePrinterFleet";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import { isPrinterPreparing } from "../printerPresentation";
import { registerFactoryChangeGuard } from '@/lib/factoryChangeGuard';
import { registerAssistantSelection } from '@/features/assistant/selection';
import { registerThreeDNavigationGuard, threeDEditorBlocks, threeDCanRead, threeDScopeKey } from '../navigationGuard';
import type {
  ThreeDAuditEvent,
  ThreeDDashboard,
  ThreeDInventory,
  ThreeDMaintenance,
  ThreeDMaterial,
  ThreeDPrinter,
  ThreeDProduct,
  ThreeDProductionRecord,
  ThreeDSchedule,
} from "@/types/threeDPrinting";
export function useWorkspace() {
  type TabId =
    | "overview"
    | "machines"
    | "warehouse"
    | "reports"
    | "records"
    | "products"
    | "materials"
    | "schedules"
    | "maintenance"
    | "audit"
    | "migration"
    | "operations";

  const FACTORY_ID = "huakang-a" as const;
  const allTabs: { id: TabId; label: string; icon: typeof Printer }[] = [
    { id: "overview", label: "仪表盘", icon: Activity },
    { id: "machines", label: "机器状态", icon: Printer },
    { id: "warehouse", label: "材料仓库", icon: Archive },
    { id: "reports", label: "报表导出", icon: Download },
    { id: "records", label: "每日记录", icon: Activity },
    { id: "products", label: "产品库", icon: ImagePlus },
    { id: "materials", label: "材料管理", icon: Boxes },
    { id: "schedules", label: "排期表", icon: CalendarDays },
    { id: "maintenance", label: "维修记录", icon: Wrench },
    { id: "audit", label: "设置", icon: ShieldCheck },
    { id: "migration", label: "历史数据迁移", icon: History },
    { id: "operations", label: "生产协同", icon: Activity },
  ];

  const router = useRouter();
  const appStore = useAppStore();
  const authStore = useAuthStore();
  const tabs = computed(() =>
    allTabs.filter(
      (t) =>
        t.id !== "migration" ||
        (authStore.grants?.some(
          (g) =>
            g.role_id === "admin" && ["*", FACTORY_ID].includes(g.factory_id),
        ) &&
          canReadAudit.value),
    ),
  );
  const ownerScope = threeDScopeKey(authStore);
  const currentTab = ref<TabId>("overview");
  const activeTab = computed({
    get: () => currentTab.value,
    set: (tab: TabId) => {
      if (tab === currentTab.value || !canNavigate()) return;
      // Mount the destination only after navigation is accepted. Its initial
      // loading state must not block the navigation that opened it.
      void router.replace({ query: { ...router.currentRoute.value.query, tab, printer: undefined } });
    },
  });
  const dashboard = ref<ThreeDDashboard | null>(null);
  // Share the same estimate across tabs and the detail drawer, scoped to this workspace.
  const printerSnapshots = usePrinterSnapshots(() => dashboard.value?.printers ?? []);
  const auditEvents = ref<ThreeDAuditEvent[]>([]);
  const deletedRecords = ref<ThreeDProductionRecord[]>([]);
  const recordRequestKey = ref(createRandomUuid());
  const stockRequestKey = ref(createRandomUuid());
  const loading = ref(false);
  const saving = ref(false);
  const errorMessage = ref("");
  const successMessage = ref("");
  const productSearch = ref("");
  const dateFrom = ref("");
  const dateTo = ref("");
  const dashboardRange = ref({ from: "", to: "" });
  let refreshTimer: number | undefined;
  let liveRunVersion = "";
  let liveRefreshPending = false;
  let disposed = false;
  let liveSnapshotVersion = 0;
  let dashboardRequestVersion = 0;
  let dashboardInFlight = 0;
  let foregroundRequests = 0;
  const live = useThreeDLive((snapshot) => {
    if (disposed || !dashboard.value) return;
    liveSnapshotVersion++;
    dashboard.value.printers = snapshot.printers;
    dashboard.value.network_health = snapshot.network_health;
    if (snapshot.run_version !== liveRunVersion) liveRefreshPending = true;
    liveRunVersion = snapshot.run_version;
  });

  const canOperate = computed(() =>
    authStore.can("three_d_printing:operate", FACTORY_ID, "three-d-printing"),
  );
  const canUploadImage = computed(() =>
    authStore.can(
      "three_d_printing:image_upload",
      FACTORY_ID,
      "three-d-printing",
    ),
  );
  const canExport = computed(() =>
    authStore.can("three_d_printing:export", FACTORY_ID, "three-d-printing"),
  );
  const canControl = computed(() =>
    authStore.can(
      "three_d_printing:printer_control",
      FACTORY_ID,
      "three-d-printing",
    ),
  );
  const canReadAudit = computed(() =>
    authStore.can(
      "three_d_printing:audit_read",
      FACTORY_ID,
      "three-d-printing",
    ),
  );

  function todayText() {
    return formatBusinessDate(new Date().toISOString());
  }

  const recordCostSnapshot = ref<Record<string, unknown> | undefined>();
  const pendingRecordImage = ref<File | null>(null);
  const recordImageUrl = ref("");
  const recordProductImageUrl = ref("");
  const recordImageRetry = ref<{ id: string; revision: number; file: File; key: string } | null>(null);
  const recordForm = reactive({
    reason: "",
    allow_negative_stock: false,
    history_only_correction: false,
    id: "",
    revision: 1,
    business_date: todayText(),
    machine_no: 1,
    status: "running" as "running" | "done" | "idle" | "fault",
    product_id: "",
    product_name: "",
    material_name: "",
    weight_g: 0,
    quantity: 1,
    duration_hours: 0,
    design_fee: 0,
    quoted_price: 0,
    customer: "",
    remark: "",
  });

  const productForm = reactive({
    id: "",
    revision: 1,
    name: "",
    customer: "",
    material_name: "",
    weight_g: 0,
    duration_hours: 0,
    default_quantity: 1,
    quoted_price: 0,
  });
  const pendingProductImage = ref<File | null>(null);
  const imageInputKey = ref(0);

  const materialForm = reactive({
    name: "",
    material_type: "",
    price_per_kg: 0,
  });

  const stockInForm = reactive({
    business_date: todayText(),
    material_name: "",
    amount_g: 1000,
    vendor: "",
    cost: 0,
    remark: "",
  });

  const scheduleForm = reactive({
    business_date: todayText(),
    product_id: "",
    product_name: "",
    customer: "",
    material_name: "",
    weight_g: 1,
    quantity: 1,
    machine_no: 0,
    priority: "normal" as "high" | "normal" | "low",
    status: "pending" as "pending" | "printing" | "done" | "cancelled",
    remark: "",
  });

  const maintenanceForm = reactive({
    business_date: todayText(),
    machine_no: 0,
    maintenance_type: "日常保养",
    description: "",
    cost: 0,
    vendor: "",
    remark: "",
  });

  const settingsForm = reactive({
    machine_count: 11,
    electricity_per_machine_day: 1.5,
    labor_per_day: 220,
    material_loss_rate: 1.2,
    profit_rate_percent: 40,
    revision: 1,
  });
  const settingsBaseline = ref(JSON.stringify(settingsForm));
  const settingsDirty = computed(() => JSON.stringify(settingsForm) !== settingsBaseline.value);
  const navigationWarning = '当前有未保存输入、打开的编辑窗或请求尚未结束，请先保存或取消本次修改。';
  function resetSettings() {
    if (saving.value || !dashboard.value) return;
    Object.assign(settingsForm, dashboard.value.settings);
    settingsBaseline.value = JSON.stringify(settingsForm);
    if (errorMessage.value === navigationWarning) errorMessage.value = '';
  }
  function canNavigate() {
    // Revocation and session replacement must never trap a user in old data.
    if (ownerScope !== threeDScopeKey(authStore) || !threeDCanRead(authStore)) return true;
    if (saving.value || settingsDirty.value || threeDEditorBlocks()) {
      errorMessage.value = navigationWarning;
      return false;
    }
    if (errorMessage.value === navigationWarning) errorMessage.value = '';
    return true;
  }
  onBeforeUnmount(registerThreeDNavigationGuard(canNavigate));
  onBeforeUnmount(registerFactoryChangeGuard(canNavigate));

  const listPages = reactive<
    Record<
      string,
      {
        page: number;
        total: number;
        q: string;
        quality: string;
        machine_no: number;
        state: string;
        source: string;
        customer: string;
        material: string;
        busy: boolean;
      }
    >
  >(
    Object.fromEntries(
      ["products", "records", "movements", "schedules", "maintenance"].map(
        (k) => [
          k,
          {
            page: 1,
            total: 0,
            q: "",
            quality: "",
            machine_no: 0,
            state: "",
            source: "",
            customer: "",
            material: "",
            busy: false,
          },
        ],
      ),
    ),
  );
  const maintenancePeriod = reactive({ from: '', to: '' });
  const selectedPrinter = ref("");
  const assistantPrinterId = ref('');
  const assistantPrinter = computed(() => dashboard.value?.printers.find(p => p.id === assistantPrinterId.value));
  function selectAssistantPrinter(id: string) {
    if (id === selectedPrinter.value) assistantPrinterId.value = id;
  }
  function invalidateAssistantPrinter(id: string) {
    if (assistantPrinterId.value === id) assistantPrinterId.value = '';
  }
  async function openPrinter(id: string) {
    if (!canNavigate()) return;
    await router.replace({ query: { ...router.currentRoute.value.query, factory: FACTORY_ID, printer: id } });
  }
  async function closePrinter() {
    await router.replace({ query: { ...router.currentRoute.value.query, printer: undefined } });
  }
  onBeforeUnmount(registerAssistantSelection('three-d-printing', () => {
    if (ownerScope !== threeDScopeKey(authStore) || !threeDCanRead(authStore)) return null;
    const id = assistantPrinter.value?.id;
    return { selection_id: id || 'three-d-printers',
      resources: id ? [{ module_id: 'three-d-printing', resource_type: 'printer', resource_id: id }] : [],
      filters: { factory_id: FACTORY_ID } };
  }));
  const recordSearchAllDates = ref(false);
  function showProductRecords(name: string) {
    if (!canNavigate()) return;
    listPages.records!.q = name;
    listPages.records!.page = 1;
    recordSearchAllDates.value = true;
    activeTab.value = "records";
  }
  const queryVersions: Record<string, number> = {};
  const requestedPages: Record<string, number> = {};
  const listErrors = reactive<Record<string, string>>({});
  const refreshError = ref("");
  const accessDenied = ref(false);
  const updatingDashboard = ref(false);
  const activeList = computed(() => activeTab.value === "warehouse" ? "movements" : activeTab.value);
  const collectionError = computed(() => listErrors[activeList.value] || "");
  const updateError = computed(() => refreshError.value || collectionError.value);
  const recordQuery = computed(() => ({
    date: recordSearchAllDates.value ? "" : dateFrom.value,
    query: listPages.records!.q,
    history: recordSearchAllDates.value,
  }));
  const lastRecords = ref<typeof recordQuery.value>();
  const matchingRecords = computed(() => {
    const requested = recordQuery.value, received = lastRecords.value;
    return received && received.date === requested.date && received.query === requested.query &&
      received.history === requested.history && (requested.history || !!requested.query ||
        (dashboardRange.value.from === requested.date && dashboardRange.value.to === requested.date));
  });
  function retryCollection() {
    const list = activeList.value;
    return loadPage(list, requestedPages[list] ?? 1);
  }
  const updating = computed(() => updatingDashboard.value || !!listPages[activeList.value]?.busy);
  function isAccessDenied(error: unknown) {
    return axios.isAxiosError(error) && [401, 403].includes(error.response?.status ?? 0);
  }
  async function loadPage(kind: string, page = 1, quiet = false) {
    const state = listPages[kind]!;
    const recordScope = kind === "records" ? recordQuery.value : undefined;
    const version = (queryVersions[kind] = (queryVersions[kind] ?? 0) + 1);
    requestedPages[kind] = page;
    state.busy = true;
    if (!quiet) errorMessage.value = "";
    try {
      const result = await threeDPrintingApi.collection(kind, {
        page,
        page_size: 50,
        q: state.q,
        quality: state.quality,
        machine_no: state.machine_no,
        state: state.state,
        source: state.source,
        customer: state.customer,
        material: state.material,
        date_from: kind === "maintenance" ? maintenancePeriod.from :
          kind === "records" && recordSearchAllDates.value ? "" : dateFrom.value,
        date_to: kind === "maintenance" ? maintenancePeriod.to :
          kind === "records" && recordSearchAllDates.value ? "" : dateTo.value,
      });
      if (disposed || version !== queryVersions[kind] || !dashboard.value) return;
      listErrors[kind] = "";
      if (page > 1 && result.items.length === 0) {
        await loadPage(kind, Math.max(1, Math.ceil(result.total / 50)), quiet);
        return;
      }
      state.page = page;
      state.total = result.total;
      if (recordScope) lastRecords.value = recordScope;
      Object.assign(dashboard.value, {
        [kind === "movements" ? "inventory_movements" : kind]: result.items,
      });
    } catch (error) {
      if (disposed || version !== queryVersions[kind]) return;
      listErrors[kind] = getApiErrorMessage(error);
      if (activeList.value === kind && !quiet) errorMessage.value = listErrors[kind];
      if (quiet && activeList.value === kind && !isAccessDenied(error)) liveRefreshPending = true;
      if (isAccessDenied(error) && dashboard.value) {
        Object.assign(dashboard.value, { [kind === "movements" ? "inventory_movements" : kind]: [] });
        state.total = 0;
      }
    } finally {
      if (version === queryVersions[kind]) state.busy = false;
    }
  }
  const visibleProducts = computed(() => {
    const query = productSearch.value.trim().toLowerCase();
    if (!query) return dashboard.value?.products ?? [];
    return (dashboard.value?.products ?? []).filter((product) =>
      [product.name, product.customer, product.material_name].some((value) =>
        value.toLowerCase().includes(query),
      ),
    );
  });

  const printerMetrics = computed(() => {
    const printers = dashboard.value?.printers ?? [];
    return {
      total: printers.length,
      connected: printers.filter((printer) => printer.connected).length,
      running: printers.filter((printer) => printer.state === "RUNNING").length,
      paused: printers.filter((printer) => printer.state === "PAUSE").length,
    };
  });

  function stateLabel(state: string) {
    if (isPrinterPreparing(state)) return "准备中";
    return (
      {
        RUNNING: "打印中",
        PAUSE: "已暂停",
        IDLE: "空闲",
        FINISH: "已完成",
        FAILED: "失败",
        ERROR: "异常",
        OFFLINE: "离线",
        STALE: "状态陈旧",
        UNKNOWN: "状态未知",
      }[state] ?? "待确认状态"
    );
  }

  function stateClass(printer: ThreeDPrinter) {
    if (!printer.connected) return "bg-slate-100 text-slate-600";
    if (printer.state === "RUNNING") return "bg-emerald-100 text-emerald-700";
    if (printer.state === "PAUSE") return "bg-amber-100 text-amber-700";
    if (["FAILED", "ERROR"].includes(printer.state))
      return "bg-rose-100 text-rose-700";
    return "bg-sky-100 text-sky-700";
  }

  function money(value: unknown) {
    return value == null || value === "" || !Number.isFinite(Number(value)) ? "—" : `¥${Number(value).toFixed(2)}`;
  }

  function showSuccess(message: string) {
    successMessage.value = message;
    window.setTimeout(() => {
      if (successMessage.value === message) successMessage.value = "";
    }, 3500);
  }

  async function loadDashboard(background = false) {
    const requestVersion = ++dashboardRequestVersion;
    const snapshotVersion = liveSnapshotVersion;
    const previousQueries = { ...queryVersions };
    updatingDashboard.value = !!dashboard.value;
    if (!background) errorMessage.value = "";
    dashboardInFlight++;
    if (!background) { foregroundRequests++; loading.value = true; }
    try {
      const range = { from: dateFrom.value, to: dateTo.value };
      const next = await threeDPrintingApi.dashboard(range.from, range.to);
      if (disposed || requestVersion !== dashboardRequestVersion) return;
      // The HTTP query may have begun before a newer live snapshot arrived.
      if (dashboard.value && snapshotVersion !== liveSnapshotVersion) {
        next.printers = dashboard.value.printers;
        next.network_health = dashboard.value.network_health;
      }
      const tab = activeTab.value;
      const paged = tab === "products" || tab === "records" || tab === "schedules" || tab === "maintenance";
      const hadData = !!dashboard.value;
      const movements = listPages.movements!;
      if (tab === "warehouse" && dashboard.value && (movements.page > 1 || movements.busy))
        next.inventory_movements = dashboard.value.inventory_movements;
      // Compact dashboard rows are not the filtered page the operator is reading.
      if (paged && dashboard.value) Object.assign(next, { [tab]: dashboard.value[tab] });
      if (tab !== "records" || !hadData) lastRecords.value = undefined;
      dashboardRange.value = range;
      dashboard.value = next;
      accessDenied.value = false;
      refreshError.value = "";
      if (!settingsDirty.value && !saving.value) {
        Object.assign(settingsForm, next.settings);
        settingsBaseline.value = JSON.stringify(settingsForm);
      }
      if (tab !== "products" || !hadData)
        listPages.products!.total = Number(next.summary.productCount ?? next.products.length);
      if (tab !== "records" || !hadData)
        listPages.records!.total = Number(next.summary.recordCount ?? next.records.length);
      if (paged && (!hadData || previousQueries[tab] === queryVersions[tab])) {
        // A write can finish while a page change is in flight. Refresh its
        // requested page and supersede the old read, keeping displayed rows.
        const list = listPages[tab]!;
        await loadPage(tab, list.busy ? requestedPages[tab] ?? list.page : list.page, background);
      }
    } catch (error) {
      if (disposed || requestVersion !== dashboardRequestVersion) return;
      if (isAccessDenied(error)) {
        accessDenied.value = true;
        for (const key of Object.keys(queryVersions)) {
          queryVersions[key] = (queryVersions[key] ?? 0) + 1;
          listPages[key]!.busy = false;
        }
        dashboard.value = null;
        selectedPrinter.value = "";
        assistantPrinterId.value = "";
      }
      refreshError.value = getApiErrorMessage(error);
      if (!dashboard.value) errorMessage.value = refreshError.value;
      else if (background) liveRefreshPending = true;
    } finally {
      if (requestVersion === dashboardRequestVersion) updatingDashboard.value = false;
      dashboardInFlight--;
      if (!background) { foregroundRequests--; loading.value = foregroundRequests > 0; }
    }
  }

  async function mutate(action: () => Promise<unknown>, success: string) {
    if (saving.value) return false;
    saving.value = true;
    errorMessage.value = "";
    try {
      await action();
      await loadDashboard(true);
      showSuccess(success);
      return true;
    } catch (error) {
      errorMessage.value = getApiErrorMessage(error);
      return false;
    } finally {
      saving.value = false;
    }
  }

  function chooseRecordProduct(selected?: ThreeDProduct) {
    const product =
      selected ??
      dashboard.value?.products.find(
        (item) => item.id === recordForm.product_id,
      );
    if (!product) {
      recordProductImageUrl.value = "";
      return;
    }
    recordProductImageUrl.value = product.image_url || "";
    recordForm.product_name = product.name;
    recordForm.material_name = product.material_name;
    recordForm.weight_g = product.weight_g;
    recordForm.quantity = product.default_quantity;
    recordForm.duration_hours = product.duration_hours;
    recordForm.quoted_price = product.quoted_price;
    recordForm.customer = product.customer;
  }

  function resetRecordForm() {
    recordImageRetry.value = null;
    pendingRecordImage.value = null;
    recordImageUrl.value = "";
    recordProductImageUrl.value = "";
    recordCostSnapshot.value = undefined;
    recordRequestKey.value = createRandomUuid();
    Object.assign(recordForm, {
      reason: "",
      allow_negative_stock: false,
      history_only_correction: false,
      id: "",
      revision: 1,
      business_date: todayText(),
      machine_no: 1,
      status: "running",
      product_id: "",
      product_name: "",
      material_name: "",
      weight_g: 0,
      quantity: 1,
      duration_hours: 0,
      design_fee: 0,
      quoted_price: 0,
      customer: "",
      remark: "",
    });
  }

  function editRecord(record: ThreeDProductionRecord) {
    recordImageRetry.value = null;
    pendingRecordImage.value = null;
    recordImageUrl.value = record.record_image_url || "";
    recordProductImageUrl.value = record.product_image_url || "";
    recordCostSnapshot.value = record.calculated_cost_snapshot || {};
    Object.assign(recordForm, record, {
      reason: "",
      allow_negative_stock: false,
      history_only_correction: false,
    });
    recordRequestKey.value = createRandomUuid();
  }

  async function submitRecord() {
    if (saving.value) return false;
    saving.value = true;
    errorMessage.value = "";
    const payload = {
      factory_id: FACTORY_ID,
      idempotency_key: recordRequestKey.value,
      reason: recordForm.reason,
      allow_negative_stock: recordForm.allow_negative_stock,
      history_only_correction: recordForm.history_only_correction,
      business_date: recordForm.business_date,
      machine_no: recordForm.machine_no,
      status: recordForm.status,
      product_id: recordForm.product_id,
      product_name: recordForm.product_name,
      material_name: recordForm.material_name,
      weight_g: recordForm.weight_g,
      quantity: recordForm.quantity,
      duration_hours: recordForm.duration_hours,
      design_fee: recordForm.design_fee,
      quoted_price: recordForm.quoted_price,
      customer: recordForm.customer,
      remark: recordForm.remark,
    };
    let recordSaved = false;
    try {
      // Resolve an uncertain image response with its original key before another record edit.
      if (recordImageRetry.value) {
        recordSaved = true;
        await uploadPendingRecordImage();
        recordSaved = false;
      }
      const record = await (recordForm.id
          ? threeDPrintingApi.updateRecord(recordForm.id, {
              ...payload,
              revision: recordForm.revision,
            })
          : threeDPrintingApi.createRecord(payload));
      recordSaved = true;
      // Persist the returned identity before uploading so retry cannot create another record.
      recordForm.id = record.id;
      recordForm.revision = record.revision;
      recordCostSnapshot.value = record.calculated_cost_snapshot;
      recordRequestKey.value = createRandomUuid();
      if (pendingRecordImage.value) {
        recordImageRetry.value = { id: record.id, revision: record.revision, file: pendingRecordImage.value, key: createRandomUuid() };
        await uploadPendingRecordImage();
      }
      await loadDashboard(true);
      showSuccess("记录已保存，请核对记录中的扣料状态");
      resetRecordForm();
      return true;
    } catch (error) {
      errorMessage.value = (recordSaved ? "记录已保存，" + (pendingRecordImage.value ? "图片上传失败，可重新保存重试：" : "列表刷新失败：") : "") + getApiErrorMessage(error);
      return false;
    } finally {
      saving.value = false;
    }
  }

  async function uploadPendingRecordImage() {
    const request = recordImageRetry.value!;
    const updated = await threeDPrintingApi.uploadRecordImage(request.id, request.revision, request.file, request.key);
    if (updated.revision !== request.revision + 1) {
      throw new Error("记录已被其他人修改，请关闭窗口并重新打开，避免覆盖他人的修改。");
    }
    recordForm.revision = updated.revision;
    recordImageUrl.value = updated.record_image_url || "";
    pendingRecordImage.value = null;
    recordImageRetry.value = null;
  }

  async function removeRecord(record: ThreeDProductionRecord) {
    if (
      !window.confirm(
        `确认撤销 ${record.business_date} · ${record.machine_no}号机记录？历史审计会保留。`,
      )
    )
      return;
    const reason = window
      .prompt("请输入撤销原因；系统将按原扣料流水返还库存")
      ?.trim();
    if (!reason) return;
    await mutate(
      () =>
        threeDPrintingApi.deleteRecord(
          record.id,
          record.revision,
          reason,
          `delete-${record.id}-${record.revision}`,
        ),
      "生产记录已撤销",
    );
  }

  function resetProductForm() {
    Object.assign(productForm, {
      id: "",
      revision: 1,
      name: "",
      customer: "",
      material_name: "",
      weight_g: 0,
      duration_hours: 0,
      default_quantity: 1,
      quoted_price: 0,
    });
    pendingProductImage.value = null;
    imageInputKey.value += 1;
  }

  function editProduct(product: ThreeDProduct) {
    Object.assign(productForm, product);
    pendingProductImage.value = null;
    imageInputKey.value += 1;
  }

  function selectProductImage(event: Event) {
    const input = event.target as HTMLInputElement;
    pendingProductImage.value = input.files?.[0] ?? null;
  }

  async function submitProduct() {
    if (saving.value) return false;
    saving.value = true;
    errorMessage.value = "";
    try {
      const payload = {
        factory_id: FACTORY_ID,
        name: productForm.name,
        customer: productForm.customer,
        material_name: productForm.material_name,
        weight_g: productForm.weight_g,
        duration_hours: productForm.duration_hours,
        default_quantity: productForm.default_quantity,
        quoted_price: productForm.quoted_price,
      };
      const product = productForm.id
        ? await threeDPrintingApi.updateProduct(productForm.id, {
            ...payload,
            revision: productForm.revision,
          })
        : await threeDPrintingApi.createProduct(payload);
      if (pendingProductImage.value) {
        await threeDPrintingApi.uploadProductImage(
          product.id,
          pendingProductImage.value,
        );
      }
      await loadDashboard(true);
      showSuccess(
        pendingProductImage.value ? "产品及图片已保存" : "产品已保存",
      );
      resetProductForm();
    } catch (error) {
      errorMessage.value = getApiErrorMessage(error);
    } finally {
      saving.value = false;
    }
  }

  async function archiveProduct(product: ThreeDProduct) {
    if (
      !window.confirm(`确认停用产品“${product.name}”？历史生产记录不会删除。`)
    )
      return;
    await mutate(
      () => threeDPrintingApi.archiveProduct(product.id),
      "产品已停用",
    );
  }

  async function submitMaterial() {
    const ok = await mutate(
      () =>
        threeDPrintingApi.createMaterial({
          factory_id: FACTORY_ID,
          ...materialForm,
        }),
      "物料已新增",
    );
    if (ok)
      Object.assign(materialForm, {
        name: "",
        material_type: "",
        price_per_kg: 0,
      });
  }

  async function archiveMaterial(material: ThreeDMaterial) {
    if (!window.confirm(`确认停用物料“${material.name}”？历史流水不会删除。`))
      return;
    await mutate(
      () => threeDPrintingApi.archiveMaterial(material.id),
      "物料已停用",
    );
  }

  async function adjustStock(inventory: ThreeDInventory, target: number, reason: string) {
    if (saving.value || !canOperate.value || !reason.trim() || !Number.isFinite(target) || target < 0) return false;
    const { material_name, revision, min_stock_g } = inventory;
    return mutate(
      () => threeDPrintingApi.adjustInventory(
        material_name, target, min_stock_g, reason.trim(), revision,
        `adjust-${material_name}-${revision}`,
      ),
      "库存已调整并记录流水",
    );
  }

  async function submitStockIn() {
    const ok = await mutate(
      () =>
        threeDPrintingApi.stockIn({
          ...stockInForm,
          idempotency_key: stockRequestKey.value,
        }),
      "入库已登记",
    );
    if (ok) stockRequestKey.value = createRandomUuid();
    if (ok)
      Object.assign(stockInForm, {
        business_date: todayText(),
        material_name: "",
        amount_g: 1000,
        vendor: "",
        cost: 0,
        remark: "",
      });
  }

  function chooseScheduleProduct(selected?: ThreeDProduct) {
    const product =
      selected ??
      dashboard.value?.products.find(
        (item) => item.id === scheduleForm.product_id,
      );
    if (!product) return;
    scheduleForm.product_name = product.name;
    scheduleForm.customer = product.customer;
    scheduleForm.material_name = product.material_name;
    scheduleForm.weight_g = product.weight_g || 1;
    scheduleForm.quantity = product.default_quantity;
  }

  const scheduleEditId = ref("");
  const scheduleEditRevision = ref(1);
  function editSchedule(schedule: ThreeDSchedule) {
    for (const key of Object.keys(scheduleForm))
      Object.assign(scheduleForm, {
        [key]: schedule[key as keyof ThreeDSchedule],
      });
    scheduleEditId.value = schedule.id;
    scheduleEditRevision.value = schedule.revision;
  }
  async function submitSchedule() {
    const ok = await mutate(
      () =>
        scheduleEditId.value
          ? threeDPrintingApi.updateSchedule(scheduleEditId.value, {
              factory_id: FACTORY_ID,
              ...scheduleForm,
              revision: scheduleEditRevision.value,
            })
          : threeDPrintingApi.createSchedule({
              factory_id: FACTORY_ID,
              ...scheduleForm,
            }),
      "生产计划已保存",
    );
    if (ok) {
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
    }
  }

  async function changeScheduleStatus(
    schedule: ThreeDSchedule,
    status: ThreeDSchedule["status"],
  ) {
    await mutate(
      () =>
        threeDPrintingApi.updateScheduleStatus(
          schedule.id,
          status,
          schedule.revision,
        ),
      "计划状态已更新",
    );
  }

  async function removeSchedule(schedule: ThreeDSchedule) {
    if (!window.confirm(`确认删除计划“${schedule.product_name}”？`)) return;
    await mutate(
      () => threeDPrintingApi.deleteSchedule(schedule.id),
      "计划已删除",
    );
  }

  async function submitMaintenance() {
    const ok = await mutate(
      () =>
        threeDPrintingApi.createMaintenance({
          factory_id: FACTORY_ID,
          ...maintenanceForm,
        }),
      "维护记录已新增",
    );
    if (ok)
      Object.assign(maintenanceForm, {
        business_date: todayText(),
        machine_no: 0,
        maintenance_type: "日常保养",
        description: "",
        cost: 0,
        vendor: "",
        remark: "",
      });
  }

  async function removeMaintenance(record: ThreeDMaintenance) {
    if (!window.confirm(`确认删除 ${record.business_date} 的维护记录？`))
      return;
    await mutate(
      () => threeDPrintingApi.deleteMaintenance(record.id),
      "维护记录已删除",
    );
  }

  async function sendCommand(
    printer: ThreeDPrinter,
    action: "pause" | "resume",
  ) {
    const actionName = action === "pause" ? "暂停" : "恢复";
    if (!window.confirm(`确认远程${actionName} ${printer.machine_no}号机？`))
      return;
    const reason = window.prompt(`请输入${actionName}原因（将写入审计记录）`);
    if (!reason?.trim()) return;
    await mutate(
      () => threeDPrintingApi.command(printer, action, reason.trim()),
      `${actionName}指令已进入边缘代理队列`,
    );
  }

  async function saveSettings() {
    if (saving.value) return;
    if (await mutate(
      async () => {
        const saved = await threeDPrintingApi.updateSettings({
          factory_id: FACTORY_ID,
          ...settingsForm,
        });
        // Keep the committed revision even if the following dashboard read fails.
        if (!disposed && dashboard.value) dashboard.value.settings = saved;
      },
      "计费设置已更新",
    )) resetSettings();
  }

  async function restoreRecord(record: ThreeDProductionRecord) {
    const reason = window
      .prompt("恢复后将重新检查库存并扣料，请填写原因")
      ?.trim();
    if (!reason) return;
    if (
      await mutate(
        () =>
          threeDPrintingApi.restoreRecord(
            record.id,
            record.revision,
            reason,
            `restore-${record.id}-${record.revision}`,
          ),
        "记录已恢复，请核对扣料状态",
      )
    )
      await loadAudit();
  }

  async function toggleDayOff() {
    const day = dashboard.value?.day_statuses.find(
      (item) => item.business_date === recordForm.business_date,
    );
    const reason = window
      .prompt(
        day?.is_day_off
          ? "请输入恢复工作日的原因（撤销记录需在审计页逐条恢复）"
          : "将撤销当天全部记录并冲销扣料，请填写原因",
      )
      ?.trim();
    if (!reason) return;
    await mutate(
      () =>
        threeDPrintingApi.setDayOff(
          recordForm.business_date,
          !day?.is_day_off,
          day?.revision ?? 0,
          reason,
          `day-${recordForm.business_date}-${day?.revision ?? 0}`,
        ),
      "日期状态已更新",
    );
  }

  const auditLoading = ref(false);
  const auditError = ref("");
  let auditRead = 0;
  async function loadAudit() {
    if (!canReadAudit.value) return;
    const token = ++auditRead;
    auditLoading.value = true;
    auditError.value = "";
    try {
      const [events, deleted] = await Promise.all([
        threeDPrintingApi.audit(),
        threeDPrintingApi.deletedRecords(),
      ]);
      if (disposed || token !== auditRead) return;
      auditEvents.value = events;
      deletedRecords.value = deleted;
    } catch (error) {
      if (disposed || token !== auditRead) return;
      auditEvents.value = [];
      deletedRecords.value = [];
      auditError.value = getApiErrorMessage(error);
    } finally {
      if (token === auditRead) auditLoading.value = false;
    }
  }

  async function exportWorkbook(from = dateFrom.value, to = dateTo.value) {
    if (saving.value) return false;
    saving.value = true;
    try {
      const blob = await threeDPrintingApi.exportWorkbook(from, to);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `3D打印管理-${todayText()}.xlsx`;
      link.click();
      URL.revokeObjectURL(url);
      showSuccess("导出文件已生成");
    } catch (error) {
      errorMessage.value = getApiErrorMessage(error);
    } finally {
      saving.value = false;
    }
  }

  function loadRecordDay(day: string) {
    // Cancel the previous search before loading a new day. A late history
    // page must not replace that day's first page or inherit its date.
    queryVersions.records = (queryVersions.records ?? 0) + 1;
    listErrors.records = "";
    Object.assign(listPages.records!, { q: "", page: 1, busy: false });
    recordSearchAllDates.value = false;
    dateFrom.value = day;
    dateTo.value = day;
    return loadDashboard();
  }

  // Both direct links and navigation enter through this path, so the first
  // read already has the right date and each paginated list loads only once.
  function loadTab(tab: TabId) {
    if (tab === "overview") {
      const today = todayText();
      dateFrom.value = today.slice(0, 7) + "-01";
      dateTo.value = today;
      return loadDashboard();
    }
    if (tab === "records" && !recordSearchAllDates.value)
      return loadRecordDay(todayText());
    if (!["records", "overview", "reports"].includes(tab)) {
      dateFrom.value = "";
      dateTo.value = "";
    }
    if (tab === "audit") void loadAudit();
    if (!dashboard.value) return loadDashboard();
    if (["products", "records", "schedules", "maintenance"].includes(tab))
      return loadPage(tab);
  }

  let navigationReady = false;
  let initialRouteApplied = false;
  watch(activeTab, tab => {
    if (initialRouteApplied && !disposed) void loadTab(tab);
  }, { flush: "sync" });
  function applyRoute() {
    if (!navigationReady || disposed) return;
    if (router.currentRoute.value.name !== 'three-d-printing-management') {
      selectedPrinter.value = ''; assistantPrinterId.value = ''; return;
    }
    const query = router.currentRoute.value.query;
    const id = typeof query.printer === 'string' && query.printer.length <= 96 ? query.printer : '';
    selectedPrinter.value = query.factory === FACTORY_ID ? id : '';
    const tab = typeof query.tab === 'string' && tabs.value.some(t => t.id === query.tab) ? query.tab as TabId : 'overview';
    currentTab.value = selectedPrinter.value && !['overview', 'records', 'machines'].includes(tab) ? 'machines' : tab;
    if (query.factory !== FACTORY_ID) assistantPrinterId.value = '';
  }
  watch(() => router.currentRoute.value.fullPath, applyRoute);

  onMounted(async () => {
    if (appStore.activeProductionFactory.id !== FACTORY_ID || router.currentRoute.value.query.factory !== FACTORY_ID) {
      appStore.setActiveFactory(FACTORY_ID);
      await router.replace({
        query: { ...router.currentRoute.value.query, factory: FACTORY_ID, printer: undefined },
      });
    }
    if (disposed) return;
    navigationReady = true;
    applyRoute();
    initialRouteApplied = true;
    await loadTab(activeTab.value);
    if (disposed) return;
    live.start();
    refreshTimer = window.setInterval(() => {
      if (!saving.value && !dashboardInFlight && (!live.connected.value || liveRefreshPending)) {
        liveRefreshPending = false;
        void loadDashboard(true);
      }
    }, 8000);
  });

  onBeforeUnmount(() => {
    disposed = true;
    live.stop();
    if (refreshTimer) window.clearInterval(refreshTimer);
  });

  return {
    canNavigate,
    settingsDirty,
    resetSettings,
    assistantPrinterId,
    assistantPrinter,
    selectAssistantPrinter,
    invalidateAssistantPrinter,
    openPrinter,
    closePrinter,
    recordSearchAllDates,
    updating,
    accessDenied,
    updateError,
    showProductRecords,
    editSchedule,
    scheduleEditId,
    listPages,
    maintenancePeriod,
    loadPage,
    selectedPrinter,
    FACTORY_ID,
    tabs,
    router,
    appStore,
    authStore,
    activeTab,
    dashboard,
    printerSnapshots,
    auditEvents,
    deletedRecords,
    recordRequestKey,
    stockRequestKey,
    loading,
    saving,
    errorMessage,
    successMessage,
    productSearch,
    dateFrom,
    dateTo,
    refreshTimer,
    liveRunVersion,
    liveRefreshPending,
    disposed,
    live,
    canOperate,
    canUploadImage,
    canExport,
    canControl,
    canReadAudit,
    recordForm,
    recordCostSnapshot,
    pendingRecordImage,
    recordImageUrl,
    recordProductImageUrl,
    recordImageRetry,
    productForm,
    pendingProductImage,
    imageInputKey,
    materialForm,
    stockInForm,
    scheduleForm,
    maintenanceForm,
    settingsForm,
    visibleProducts,
    printerMetrics,
    todayText,
    stateLabel,
    stateClass,
    money,
    showSuccess,
    loadDashboard,
    loadRecordDay,
    dashboardRange,
    matchingRecords,
    retryCollection,
    collectionError,
    refreshError,
    mutate,
    chooseRecordProduct,
    resetRecordForm,
    editRecord,
    submitRecord,
    removeRecord,
    resetProductForm,
    editProduct,
    selectProductImage,
    submitProduct,
    archiveProduct,
    submitMaterial,
    archiveMaterial,
    adjustStock,
    submitStockIn,
    chooseScheduleProduct,
    submitSchedule,
    changeScheduleStatus,
    removeSchedule,
    submitMaintenance,
    removeMaintenance,
    sendCommand,
    saveSettings,
    restoreRecord,
    toggleDayOff,
    loadAudit,
    auditError,
    auditLoading,
    exportWorkbook,
    Activity,
    Archive,
    Boxes,
    CalendarDays,
    CirclePause,
    CirclePlay,
    Download,
    History,
    ImagePlus,
    PackagePlus,
    Printer,
    RefreshCw,
    Save,
    Settings2,
    ShieldCheck,
    Trash2,
    Wrench,
  };
}
