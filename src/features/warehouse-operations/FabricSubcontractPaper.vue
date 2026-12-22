<script setup lang="ts">
import type { SubOrder } from '@/api/fabricSubcontract'
import { fabricQuantity } from './fabricDisplay'
defineProps<{ orders: SubOrder[]; prices: boolean; amounts: boolean; signatures: boolean }>()
</script>

<template>
  <article v-if="orders.length">
    <header>
      <span>华康 C · 布料仓</span>
      <h1>委外订购单</h1>
      <b>加工厂　{{ orders[0]!.processor.name }}　{{ orders[0]!.processor.code }}</b>
    </header>
    <section v-for="order in orders" :key="order.id">
      <h2>{{ order.process }}　{{ order.id }}</h2>
      <p v-if="order.fkb_no">FKB 全号　{{ order.fkb_no }}</p>
      <p>{{ order.requirements ? '工程单' : '来源' }}　{{ order.source_no || '—' }}　　下单 {{ order.business_date }}　　交期 {{ order.due_date }}</p>
      <table>
        <thead>
          <tr><th>货号 / 产物编号</th><th>名称 / 规格</th><th>应回数量</th>
            <th v-if="prices">含税价 / 最低消费</th><th v-if="amounts">预计金额</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="line in order.outputs" :key="line.id">
            <td>{{ line.article_no || '—' }}<br />{{ line.item_code }}</td>
            <td>{{ line.item_name }}<template v-if="line.specification"><br />{{ line.specification }}</template></td>
            <td>{{ fabricQuantity(line.planned) }} {{ line.unit }}
              <template v-if="line.pricing?.billing_quantity && line.pricing.unit === '匹'"><br />计价 {{ line.pricing.billing_quantity }} 匹</template>
            </td>
            <td v-if="prices">
              <template v-if="line.pricing">{{ line.pricing.unit_price }} 元/{{ line.pricing.unit }}<br />最低 {{ line.pricing.minimum }} 元</template>
              <template v-else>{{ order.fee_version ? '待核价' : '未登记' }}</template>
            </td>
            <td v-if="amounts">{{ line.estimated_amount != null ? line.estimated_amount+' 元' : order.fee_version ? '待核价' : '未登记' }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="order.requirements?.length || order.inputs.length">
        {{ order.requirements ? '工程用料' : '登记用料' }}　{{ (order.requirements ?? order.inputs).map(r => r.item_code+' '+r.item_name+' '+fabricQuantity(r.planned)+' '+r.unit).join('、') }}
      </p>
    </section>
    <footer v-if="signatures"><span>业务签名</span><span>经理签名</span></footer>
  </article>
</template>
