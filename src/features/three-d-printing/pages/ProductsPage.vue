<script setup lang="ts">
import QuoteEditor from "../components/QuoteEditor.vue";
import { computed, ref, watch } from "vue";
import LegacyDialog from "../components/LegacyDialog.vue";
import { reactive } from "vue";
const brokenImages = reactive(new Set<string>());
import PageControls from "../components/PageControls.vue";
import TdpButton from "../components/TdpButton.vue";
import RecordImagePreview from '../components/RecordImagePreview.vue';
import { Plus, Search, LayoutGrid, List, ImageOff, Image } from "@lucide/vue";
import { useWorkspaceContext } from "../context";
const {
  listPages,
  collectionError,
  loadPage,
  showProductRecords,
  dashboard,
  saving,
  errorMessage,
  canOperate,
  canUploadImage,
  productForm,
  pendingProductImage,
  imageInputKey,
  money,
  resetProductForm,
  editProduct,
  submitProduct,
  archiveProduct,
  Save,
} = useWorkspaceContext();
const showForm = ref(false);
const gallery = ref(true), preview = ref(''), viewing = ref(false);
const imageError = ref("");
const imagePreview = ref("");
const existingImage = computed(
  () =>
    dashboard.value?.products.find((p) => p.id === productForm.id)?.image_url ||
    "",
);
watch(pendingProductImage, (file, _previous, onCleanup) => {
  imagePreview.value = file ? URL.createObjectURL(file) : "";
  const url = imagePreview.value;
  onCleanup(() => {
    if (url) URL.revokeObjectURL(url);
  });
});
watch(showForm, (open) => {
  if (open) imageError.value = "";
});
function afterFormClose() {
  if (showForm.value) return;
  imageError.value = "";
  pendingProductImage.value = null;
}
watch(imageInputKey, () => {
  imageError.value = "";
});
function chooseImage(file: File | null) {
  if (!file || !canUploadImage.value || saving.value) return;
  imageError.value = "";
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
    imageError.value = "请选择 JPEG、PNG 或 WebP 图片。";
    return;
  }
  if (file.size > 5 * 1024 * 1024) {
    imageError.value = "图片超过 5MB，请缩小后再粘贴或上传。";
    return;
  }
  pendingProductImage.value = file;
  imageInputKey.value += 1;
}
function pasteImage(event: ClipboardEvent) {
  if (!canUploadImage.value || saving.value) return;
  const file = Array.from(event.clipboardData?.items ?? [])
    .find((item) => item.kind === "file" && item.type.startsWith("image/"))
    ?.getAsFile();
  if (!file) return;
  event.preventDefault();
  chooseImage(file);
}
function selectImage(event: Event) {
  chooseImage((event.target as HTMLInputElement).files?.[0] ?? null);
}
function clearImage() {
  pendingProductImage.value = null;
  imageError.value = "";
  imageInputKey.value += 1;
}
function openAdd() {
  resetProductForm();
  showForm.value = true;
}
watch(
  () => productForm.id,
  (value) => {
    if (value) showForm.value = true;
  },
);
async function saveForm() {
  await submitProduct();
  if (!errorMessage.value) showForm.value = false;
}
</script>
<template>
  <template v-if="dashboard">
    <section class="product-library">
      <form
        class="collection-filters flex flex-wrap gap-3 rounded-xl border bg-white p-3"
        @submit.prevent="loadPage('products')"
      >
        <input
          v-model="listPages.products!.q"
          placeholder="搜索名称 / 客户 / 材料" aria-label="搜索产品" maxlength="100"
          class="rounded border p-2"
        /><select aria-label="产品资料质量" v-model="listPages.products!.quality" class="rounded border">
          <option value="">全部质量</option>
          <option value="missing_image">缺图</option>
          <option value="duplicate">重复名称</option>
          <option value="incomplete">资料不完整</option></select
        ><TdpButton tone="soft" type="submit" :busy="listPages.products!.busy"><template #icon><Search :size="16" /></template>查询</TdpButton>
        <TdpButton v-if="canOperate" tone="primary" @click="openAdd"><template #icon><Plus :size="16" /></template>添加产品</TdpButton>
      </form>
      <PageControls
        v-if="!collectionError"
        :page="listPages.products!.page"
        :total="listPages.products!.total"
        :busy="listPages.products!.busy"
        @change="loadPage('products', $event)"
      />
      <LegacyDialog v-model:error="errorMessage"
        :open="showForm"
        :title="productForm.id ? '编辑产品' : '添加产品'"
        @close="!saving && (showForm = false)"
        @after-close="afterFormClose"
        @paste="pasteImage"
      >
        <form
          v-if="canOperate"
          class="panel-card p-5"
          @submit.prevent="saveForm"
        >
          <div class="section-heading">
            <div>
              <h2>{{ productForm.id ? "编辑产品" : "新增产品" }}</h2>
              <p>填写产品资料；复制图片后可直接在此窗口按 Ctrl+V 粘贴。</p>
            </div>
            <TdpButton
              v-if="productForm.id"
              tone="secondary"
              type="button"
              @click="resetProductForm"
            >
              取消编辑
            </TdpButton>
          </div>
          <div class="form-grid">
            <label
              >产品名称<input
                v-model="productForm.name"
                required
                maxlength="255"
            /></label>
            <label
              >客户<input v-model="productForm.customer" maxlength="255"
            /></label>
            <label
              >材料<select v-model="productForm.material_name">
                <option value="">未指定</option>
                <option
                  v-for="item in dashboard.materials"
                  :key="item.id"
                  :value="item.name"
                >
                  {{ item.name }}
                </option>
              </select></label
            >
            <label
              >单件重量(g)<input
                v-model.number="productForm.weight_g"
                min="0"
                step="0.01"
                type="number"
            /></label>
            <label
              >单件时间(h)<input
                v-model.number="productForm.duration_hours"
                min="0"
                step="0.01"
                type="number"
            /></label>
            <label
              >默认数量<input
                v-model.number="productForm.default_quantity"
                min="1"
                type="number"
            /></label>
            <QuoteEditor
              v-model="productForm.quoted_price"
              :existing="!!productForm.id"
              :settings="dashboard?.settings"
              :materials="dashboard?.materials || []"
              :input="{
                material: productForm.material_name,
                weight: productForm.weight_g,
                hours: productForm.duration_hours,
                quantity: productForm.default_quantity,
                designFee: 0,
              }"
            />
            <div
              v-if="canUploadImage"
              class="product-image-editor md:col-span-2"
              tabindex="0"
              role="group"
              aria-label="产品图片粘贴区"
            >
              <strong>产品图片</strong>
              <p>复制截图或图片，在此按 Ctrl+V 粘贴，也可以选择本地图片。</p>
              <img
                v-if="imagePreview || existingImage"
                :src="imagePreview || existingImage"
                alt="产品图片预览"
                class="product-image-preview"
              />
              <p v-if="pendingProductImage" role="status">
                图片已选择，保存产品后上传。
              </p>
              <p v-else-if="existingImage">当前产品图片；粘贴新图片可替换。</p>
              <label
                >选择本地图片<input
                  :key="imageInputKey"
                  accept="image/jpeg,image/png,image/webp"
                  type="file"
                  :disabled="saving"
                  @change="selectImage"
              /></label>
              <small>JPEG / PNG / WebP，最大 5MB；每个产品一张图片。</small>
              <p v-if="imageError" role="alert" class="image-error">
                {{ imageError }}
              </p>
              <TdpButton
                v-if="pendingProductImage"
                type="button"
                tone="secondary"
                :disabled="saving"
                @click="clearImage"
              >
                取消本次图片
              </TdpButton>
            </div>
          </div>
          <TdpButton class="mt-4" tone="primary" type="submit" :busy="saving"><template #icon><Save class="size-4" /></template>{{ saving ? "正在保存产品和图片…" : "保存产品" }}</TdpButton>
        </form>
      </LegacyDialog>
      <div v-if="!collectionError" class="library-heading">
        <h2>产品目录 <span>{{ listPages.products!.total }} 个产品</span></h2>
        <div role="group" class="tdp-switch" aria-label="产品视图">
          <button type="button" :aria-pressed="gallery" @click="gallery = true"><LayoutGrid :size="15"/>图库</button>
          <button type="button" :aria-pressed="!gallery" @click="gallery = false"><List :size="15"/>列表</button>
        </div>
      </div>
      <div v-if="!collectionError" class="product-layout" :class="{ 'product-list': !gallery }">
        <article v-for="product in dashboard.products" :key="product.id" class="panel-card catalog-item">
          <button v-if="product.image_url && !brokenImages.has(product.image_url)" type="button" class="product-photo"
            :aria-label="'放大查看 · ' + product.name" @click="preview = product.image_url; viewing = true">
            <img :src="product.image_url" :alt="product.name" @error="brokenImages.add(product.image_url)" loading="lazy" />
          </button>
          <div v-else class="product-photo no-image">
            <component :is="product.image_url ? ImageOff : Image" :size="24" aria-hidden="true"/>
            {{ product.image_url ? '读取失败' : '未配图' }}
          </div>
          <div class="catalog-title">
            <h3>{{ product.name }}</h3>
            <p>{{ product.customer || '未登记客户' }} · {{ product.legacy_id || '新增' }}</p>
          </div>
          <div class="catalog-specs">
            <b>{{ product.material_name || '材料未登记' }}</b>
            <span>{{ product.weight_g ?? '—' }} g / 件 · {{ product.duration_hours ?? '—' }} h / 件 · {{ product.default_quantity ?? '—' }} 件</span>
          </div>
          <div class="catalog-price">默认报价 <strong>{{ money(product.quoted_price) }}</strong></div>
          <div class="row-actions">
            <button type="button" @click="showProductRecords(product.name)">打印记录</button>
            <button v-if="canOperate" type="button" @click="showForm = true; editProduct(product)">编辑</button>
            <button v-if="canOperate" type="button" class="danger" :disabled="saving" @click="archiveProduct(product)">删除</button>
          </div>
        </article>
        <p v-if="!dashboard.products.length" class="tdp-empty panel-card" role="status">
          {{ listPages.products!.busy ? '正在读取产品…' : errorMessage ? '查询失败，请重试。' : canOperate ? '暂无匹配产品，可更换条件或添加产品。' : '暂无匹配产品' }}
        </p>
      </div>
      <RecordImagePreview :src="preview" :open="viewing" @close="viewing = false" @after-close="preview = ''" />
    </section>
  </template>
</template>
<style scoped>
.product-image-editor {
  display: grid;
  gap: 10px;
  padding: 16px;
  border: 1px dashed var(--border);
  border-radius: 12px;
  background: var(--muted);
}
.product-image-editor:focus {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
.product-image-editor p,
.product-image-editor small {
  margin: 0;
  color: var(--muted-foreground);
}
.product-image-preview {
  width: 100%;
  max-width: 320px;
  height: 180px;
  object-fit: contain;
  border-radius: 8px;
  background: var(--card);
}
.product-image-editor .image-error {
  color: var(--destructive);
}
.product-image-editor button {
  justify-self: start;
}
</style>
<style scoped>
.library-heading { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; margin: 18px 0 13px; }
.library-heading h2 { font-size: 17px; font-weight: 650; }
.library-heading h2 span { margin-left: 8px; font-size: 13px; color: var(--tdp-muted); font-weight: 500; }
.product-layout { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(248px,100%),1fr)); gap: 16px; }
.product-layout.product-list { grid-template-columns: minmax(0,1fr); gap: 8px; }
.catalog-item { display: grid; grid-template-columns: minmax(0,1fr); gap: 10px; align-content: start; padding: 12px; font-size: 13px; color: var(--tdp-muted); overflow-wrap: anywhere; }
.product-photo { display: grid; place-content: center; justify-items: center; gap: 6px; background: radial-gradient(ellipse at 45% 10%,#f9fbfc,#e7edf0); border-radius: 12px; overflow: hidden; height: 148px; }
.product-photo img { display: block; width: 100%; height: 148px; object-fit: contain; transition: transform .24s var(--tdp-ease-enter); }
button.product-photo:hover img { transform: scale(1.05); }
.catalog-title, .catalog-specs, .catalog-price { padding-inline: 5px; }
.catalog-title h3 { font-size: 16px; color: var(--tdp-text); font-weight: 660; }
.catalog-title p { margin-top: 3px; font-size: 12px; }
.catalog-specs { display: grid; gap: 4px; font-size: 12px; }
.catalog-specs b { color: #344e5a; font-size: 13px; font-weight: 600; }
.catalog-price { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 4px; }
.catalog-price strong { color: var(--primary); font-size: 19px; }
.product-layout .row-actions { border-top: 1px solid var(--border); padding-top: 6px; justify-content: space-between; }
.product-list .catalog-item { grid-template-columns: 74px minmax(0,1fr); align-items: center; padding: 10px 14px; }
.product-list .product-photo, .product-list .product-photo img { height: 64px; }
.product-list .catalog-specs { grid-column: 1/-1; }
.product-list .row-actions { grid-column: 1/-1; }
@media (min-width: 1050px) {
  .product-list .catalog-item { grid-template-columns: 78px 1fr 1.25fr .7fr auto; }
  .product-list .catalog-specs,.product-list .row-actions { grid-column: auto; border: 0; padding-top: 0; }
  .product-list .catalog-price { flex-direction: column; align-items: flex-start; }
}
@media (max-width: 1049px) {
  .product-list .catalog-price { grid-column: 1/-1; }
}
</style>
