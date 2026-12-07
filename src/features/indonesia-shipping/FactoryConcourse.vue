<script setup lang="ts">
import { ArrowUpRight, Layers3, MapPin } from '@lucide/vue'
import { factoryContexts, type FactoryContextId } from '@/data/enterpriseMock'
import PassageChart from './PassageChart.vue'
defineEmits<{ choose: [factory: FactoryContextId] }>()
const stations = factoryContexts.filter((item) => item.id !== 'group')
const code: Record<FactoryContextId, string> = {
  group: '',
  'huakang-a': 'HK-A',
  'huakang-b': 'HK-B',
  'huakang-c': 'HK-C',
  'huakang-d': 'HK-D',
  huadeng: 'HD',
  huaxing: 'HX',
}
</script>
<template>
  <section class="concourse">
    <div class="directory">
      <div class="port-intro">
        <div>
          <p class="eyebrow">
            <i />
            INDONESIA SHIPPING
          </p>
          <h2>
            请选择厂区
            <span>厂区账套</span>
          </h2>
          <p class="intro-note">从河源进入所属厂区的独立走货账套。</p>
        </div>
        <figure>
          <PassageChart />
          <figcaption>
            河源
            <span />
            印尼港 · 航线示意
          </figcaption>
        </figure>
      </div>
      <header class="stations-title">
        <h3>
          <MapPin :size="16" />
          河源厂区
        </h3>
        <span>
          FACTORY DIRECTORY
          <b>/ {{ String(stations.length).padStart(2, '0') }}</b>
        </span>
      </header>
      <div class="station-grid">
        <button
          v-for="(station, i) in stations"
          :key="station.id"
          type="button"
          class="station"
          :style="{ '--delay': i * 40 + 'ms' }"
          :aria-label="'进入' + station.name + '独立账套'"
          @click="$emit('choose', station.id)"
        >
          <span class="station-meta">
            <b>{{ code[station.id] }}</b>
            <ArrowUpRight :size="16" />
          </span>
          <strong>{{ station.name }}</strong>
          <span class="ledger">
            <Layers3 :size="13" />
            独立走货账套
          </span>
        </button>
      </div>
      <footer>
        <span class="rule" />
        各厂区的走货资料独立保存，进入时核对当前账号权限。
      </footer>
    </div>
  </section>
</template>
<style scoped>
.concourse {
  flex: 1;
  min-height: 0;
  overflow: auto;
  background:
    radial-gradient(ellipse at 83% 13%, #12474575, transparent 49%),
    linear-gradient(121deg, #091f25, #0a292f 65%, #081d24);
  color: #e9f6f4;
  padding: clamp(22px, 5vh, 64px) clamp(18px, 5vw, 80px);
}
.directory {
  max-width: 1136px;
  margin: 0 auto;
}
.port-intro {
  display: grid;
  grid-template-columns: 1fr minmax(220px, 0.8fr);
  align-items: center;
  gap: 24px;
  border-bottom: 1px solid #91d0bd36;
  padding-bottom: 26px;
}
.eyebrow,
.stations-title > span,
figcaption,
.station-meta b {
  font-family: ui-monospace, Consolas, monospace;
  letter-spacing: 0.13em;
}
.eyebrow {
  font-size: 11px;
  color: #95ded0;
  display: flex;
  align-items: center;
  gap: 10px;
}
.eyebrow i,
.rule {
  display: inline-block;
  width: 24px;
  height: 2px;
  background: #5bceb7;
}
.port-intro h2 {
  font-size: clamp(31px, 3.6vw, 56px);
  line-height: 1.15;
  margin: 18px 0 12px;
  letter-spacing: -0.035em;
  font-weight: 680;
}
.port-intro h2 span {
  display: block;
  margin-top: 9px;
  font-size: 14px;
  letter-spacing: 0.3em;
  color: #88b8ac;
}
.intro-note,
.ledger,
footer {
  color: #aecec8;
}
.intro-note {
  font-size: 14px;
}
figure {
  margin: 0;
}
figcaption {
  display: flex;
  gap: 10px;
  align-items: center;
  justify-content: flex-end;
  color: #a0bfb9;
  font-size: 10px;
}
figcaption span {
  width: 28px;
  height: 1px;
  background: #58988d;
}
.stations-title,
.stations-title h3,
.station-meta,
.ledger,
footer {
  display: flex;
  align-items: center;
}
.stations-title {
  justify-content: space-between;
  margin: 24px 0 16px;
  gap: 8px;
}
.stations-title h3 {
  font-size: 15px;
  gap: 8px;
}
.stations-title > span {
  font-size: 10px;
  color: #98bab3;
}
.stations-title b {
  color: #efbe79;
}
.station-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}
.station {
  position: relative;
  display: grid;
  text-align: left;
  gap: 11px;
  min-width: 0;
  padding: 18px 22px 17px;
  border: 1px solid #47696a;
  border-radius: 6px;
  background: linear-gradient(125deg, #173d42, #102d34 79%);
  box-shadow: inset 0 1px #cee8dd12;
  cursor: pointer;
  color: #ecf7f4;
  transition:
    transform 0.18s,
    border-color 0.18s,
    box-shadow 0.18s;
  animation: station-in 0.34s backwards;
  animation-delay: var(--delay);
}
.station-meta {
  justify-content: space-between;
  color: #7fa9a3;
}
.station-meta b {
  font-size: 11px;
  color: #a6e0d4;
  background: #28504f;
  border: 1px solid #466e67;
  border-radius: 3px;
  padding: 2px 6px;
}
.station strong {
  font-size: 24px;
  font-weight: 650;
  line-height: 1.15;
}
.ledger {
  font-size: 12px;
  gap: 6px;
}
.station:after {
  content: '';
  position: absolute;
  right: 16px;
  bottom: 19px;
  width: 25px;
  height: 9px;
  background: repeating-linear-gradient(90deg, #60857c77 0 1px, transparent 1px 4px);
}
.station:hover,
.station:focus-visible {
  transform: translateY(-2px);
  border-color: #73cbbb;
  box-shadow: 0 5px 16px #07171980;
}
.station:focus-visible {
  outline: 2px solid #91f2dc;
  outline-offset: 2px;
}
footer {
  margin-top: 21px;
  gap: 9px;
  font-size: 12px;
}
.rule {
  height: 1px;
  flex: none;
}
@keyframes station-in {
  from {
    opacity: 0;
    transform: translateY(7px);
  }
}
@media (max-width: 760px) {
  .port-intro {
    grid-template-columns: 1fr 0.7fr;
    gap: 8px;
  }
  .station-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 540px) {
  .port-intro {
    grid-template-columns: 1fr;
  }
  .port-intro figure {
    display: none;
  }
  .concourse {
    padding: 24px 14px;
  }
  .station {
    padding: 13px;
    gap: 9px;
  }
  .station strong {
    font-size: 21px;
  }
  .station:after {
    display: none;
  }
  .station-grid {
    gap: 9px;
  }
  .stations-title {
    margin: 18px 0 12px;
  }
  .eyebrow {
    letter-spacing: 0.07em;
  }
}
@media (prefers-reduced-motion: reduce) {
  .station {
    animation: none;
    transition: none;
  }
  .station:hover {
    transform: none;
  }
}
</style>
