<script setup lang="ts">
import { useId } from 'vue'
import './workshop.css'
defineProps<{ kind: string }>()
// In-document SVG paints need a distinct id for the card and for its flying copy.
const uid = 'paint-' + useId().replace(/[^a-z0-9_-]/gi, '') + '-'
const paint = (name: string) => 'url(#' + uid + name + ')'
</script>
<template>
  <svg class="mo-work" :data-tool="kind" viewBox="0 0 160 160" fill="none" aria-hidden="true">
    <defs>
      <linearGradient :id="uid + 'steel'" x2="1" y2=".18">
        <stop stop-color="#293648" />
        <stop offset=".09" stop-color="#eefaff" />
        <stop offset=".2" stop-color="#a4b6ce" />
        <stop offset=".35" stop-color="#414f65" />
        <stop offset=".53" stop-color="#18283e" />
        <stop offset=".68" stop-color="#829db5" />
        <stop offset=".8" stop-color="#faffff" />
        <stop offset=".91" stop-color="#72869b" />
        <stop offset="1" stop-color="#2b3d56" />
      </linearGradient>
      <linearGradient :id="uid + 'edge'" x2=".18" y2="1">
        <stop stop-color="#cbe0f1" />
        <stop offset=".22" stop-color="#f5fcff" />
        <stop offset=".4" stop-color="#778da4" />
        <stop offset=".61" stop-color="#26374f" />
        <stop offset=".82" stop-color="#8da2bb" />
        <stop offset="1" stop-color="#172739" />
      </linearGradient>
      <linearGradient :id="uid + 'gold'" x2=".95" y2=".45">
        <stop stop-color="#994309" />
        <stop offset=".12" stop-color="#ffd279" />
        <stop offset=".26" stop-color="#fff1ac" />
        <stop offset=".38" stop-color="#f19c24" />
        <stop offset=".62" stop-color="#b95b09" />
        <stop offset=".79" stop-color="#ffcb4f" />
        <stop offset=".9" stop-color="#fff0a0" />
        <stop offset="1" stop-color="#c86b12" />
      </linearGradient>
      <linearGradient :id="uid + 'paper'" x2=".8" y2="1">
        <stop stop-color="#fffffa" />
        <stop offset=".45" stop-color="#ffffff" />
        <stop offset=".9" stop-color="#e5eef3" />
        <stop offset="1" stop-color="#c1cfd9" />
      </linearGradient>
      <linearGradient :id="uid + 'jade'" x2="1" y2=".95">
        <stop stop-color="#8dffe3" />
        <stop offset=".22" stop-color="#0ab4a5" />
        <stop offset=".5" stop-color="#008677" />
        <stop offset=".84" stop-color="#005457" />
        <stop offset="1" stop-color="#13c5b2" />
      </linearGradient>
      <linearGradient :id="uid + 'ink'" x2=".5" y2="1">
        <stop stop-color="#68849d" />
        <stop offset=".34" stop-color="#334962" />
        <stop offset=".8" stop-color="#122236" />
        <stop offset="1" stop-color="#324053" />
      </linearGradient>
      <linearGradient :id="uid + 'violet'" x2="0" y2="1">
        <stop stop-color="#39206a" />
        <stop offset=".15" stop-color="#ae96fd" />
        <stop offset=".32" stop-color="#e0d7ff" />
        <stop offset=".55" stop-color="#8965d7" />
        <stop offset=".89" stop-color="#51318d" />
        <stop offset="1" stop-color="#30195a" />
      </linearGradient>
      <radialGradient :id="uid + 'glass'" cx=".34" cy=".28" r=".8">
        <stop stop-color="#469bdd" />
        <stop offset=".27" stop-color="#1257ac" />
        <stop offset=".53" stop-color="#041e50" />
        <stop offset=".71" stop-color="#123789" />
        <stop offset=".84" stop-color="#04b9df" />
        <stop offset=".94" stop-color="#489ddc" />
        <stop offset="1" stop-color="#061841" />
      </radialGradient>
      <g :id="uid + 'bolt'">
        <circle r="5" :fill="paint('steel')" stroke="#172939" />
        <circle r="3.3" fill="#293b53" />
        <path d="M-1.8 1.7l3.6-3.4" stroke="#eaf3fb" stroke-width="1.2" />
      </g>
    </defs>
    <!-- Two die halves slide on tie bars. The amber insert lifts clear of the cavity. -->
    <g v-if="kind === 'injection-scheduling'" class="tool-press">
      <g transform="translate(0 5) skewY(-6)">
        <g class="die-rails">
          <rect
            v-for="y in [50, 111]"
            :key="y"
            x="31"
            :y="y"
            width="99"
            height="11"
            rx="4"
            :fill="paint('edge')"
            stroke="#3e5169"
            stroke-width=".7"
          />
        </g>
        <g class="die-left">
          <path
            d="M22 43l32-17 21 5v90l-32 19-21-7z"
            :fill="paint('steel')"
            stroke="#253448"
            stroke-width="2"
          />
          <path d="M22 43l32-17 21 5-32 18z" :fill="paint('edge')" stroke="#c7d3df" />
          <path d="M43 49l32-18v90l-32 19z" :fill="paint('ink')" stroke="#96a6b9" />
          <path d="M48 53l22-13v77l-22 13z" :fill="paint('gold')" />
          <path d="M51 57l16-9v63l-16 9z" fill="#462e21" />
          <path d="M23 51l18 5m-18 66l18 6" stroke="#ffae31" stroke-width="4" />
          <use v-for="y in [66, 112]" :key="y" :href="'#' + uid + 'bolt'" x="32" :y="y" />
        </g>
        <g class="die-insert">
          <g
            v-for="z in [4, 0]"
            :key="z"
            :transform="'translate(0 ' + z + ')'"
            :fill="z ? '#a24a0c' : paint('gold')"
          >
            <circle cx="81" cy="82" r="20" />
            <rect
              v-for="i in 12"
              :key="i"
              x="77.5"
              y="57"
              width="7"
              height="10"
              rx="1"
              :transform="'rotate(' + i * 30 + ' 81 82)'"
            />
          </g>
          <circle cx="81" cy="82" r="15" stroke="#ffea9d" stroke-width="1.7" fill="#df7916" />
          <path
            v-for="i in 6"
            :key="i"
            d="M81 70v6"
            :transform="'rotate(' + i * 60 + ' 81 82)'"
            stroke="#a54c09"
            stroke-width="3.5"
            stroke-linecap="round"
          />
          <circle cx="81" cy="82" r="5.5" fill="#8e430c" stroke="#ffe28b" stroke-width="2.5" />
        </g>
        <g class="die-right">
          <path
            d="M67 52l32-18 39 11v88l-32 17-39-11z"
            :fill="paint('steel')"
            stroke="#192d42"
            stroke-width="2"
          />
          <path d="M67 52l32-18 39 11-32 18z" :fill="paint('edge')" stroke="#d3dde5" />
          <path d="M106 63l32-18v88l-32 17z" :fill="paint('ink')" stroke="#7c96b2" />
          <path d="M65 51l12 3v87l-12-3z" :fill="paint('gold')" stroke="#ffce63" />
          <path d="M65 51l33-18 12 3-33 18z" fill="#ffbd38" />
          <path d="M109 77l26-15v46l-26 15z" fill="#122337" stroke="#8094ac" />
          <path d="M114 85l15-9m-15 17l15-9m-15 17l15-9m-15 17l15-9" stroke="#f3a62b" stroke-width="3" />
          <use v-for="y in [69, 131]" :key="y" :href="'#' + uid + 'bolt'" x="92" :y="y" />
          <use :href="'#' + uid + 'bolt'" x="122" y="126" />
        </g>
      </g>
    </g>
    <!-- A sprung metal clip releases the illustrated job sheet. -->
    <g v-else-if="kind === 'molding-sample-production-task'" class="tool-board">
      <rect x="27" y="22" width="103" height="127" rx="13" fill="#004e48" />
      <rect
        x="30"
        y="17"
        width="103"
        height="127"
        rx="13"
        :fill="paint('jade')"
        stroke="#30b69c"
        stroke-width="1.5"
      />
      <rect x="33" y="20" width="97" height="121" rx="10" stroke="#d0fff6" stroke-opacity=".58" />
      <rect x="41" y="32" width="81" height="98" rx="4" fill="#073d4044" />
      <rect x="42" y="29" width="80" height="97" rx="4" :fill="paint('paper')" />
      <g v-for="(y, i) in [51, 74, 97]" :key="y" :transform="'translate(52 ' + y + ')'">
        <rect width="13" height="13" rx="3" fill="#d7eee9" stroke="#159686" />
        <path
          class="job-tick"
          :style="{ '--order': i }"
          d="M2 6l4 4L13 1"
          stroke="#008d75"
          stroke-width="3.5"
          stroke-linecap="round"
          stroke-linejoin="round"
          pathLength="1"
        />
        <path d="M23 4h34m-34 7h23" stroke="#7594aa" stroke-width="3.2" stroke-linecap="round" />
      </g>
      <g class="job-sheet">
        <rect x="42" y="28" width="81" height="101" rx="4" fill="#14363d" opacity=".24" />
        <rect x="41" y="25" width="81" height="101" rx="4" :fill="paint('paper')" stroke="#d2dce0" />
        <path d="M54 51h37" stroke="#009887" stroke-width="7" stroke-linecap="round" />
        <path d="M54 65h50m-50 10h43" stroke="#58809a" stroke-width="4.8" stroke-linecap="round" />
        <path d="M53 88h56v26H53z" stroke="#bacad0" />
        <path d="M53 96h56m-56 9h56M75 88v26m17-26v26" stroke="#bacad0" />
      </g>
      <g class="job-clip">
        <path d="M58 36V20q0-5 5-5h8a10 10 0 0120 0h9q5 0 5 5v16z" :fill="paint('gold')" stroke="#a16a26" />
        <circle cx="81" cy="15" r="4.3" fill="#004d4a" stroke="#fff2be" />
        <rect x="56" y="31" width="51" height="8" rx="3" :fill="paint('edge')" />
      </g>
      <g class="job-nut" fill-rule="evenodd">
        <path d="M117 86l27 15v31l-27 15-27-15v-31zm0 17a13 13 0 100 26 13 13 0 000-26" fill="#88430e" />
        <path
          d="M120 81l27 15v31l-27 15-27-15V96zm0 17a13 13 0 100 26 13 13 0 000-26"
          :fill="paint('gold')"
          stroke="#ffcf77"
          stroke-width="1.5"
        />
        <circle cx="120" cy="111" r="14" stroke="#884513" stroke-width="4" />
        <circle cx="120" cy="111" r="17" stroke="#fff1a1" stroke-width="1.5" />
      </g>
    </g>
    <!-- The inspection lens tracks across the ticket and reveals a check in the glass. -->
    <g v-else-if="kind === 'inspection-operations'" class="tool-optic">
      <g class="qc-tag">
        <rect x="6" y="40" width="108" height="82" rx="6" fill="#6f849b" />
        <rect x="6" y="37" width="108" height="82" rx="6" :fill="paint('paper')" stroke="#a9b8cd" />
        <path d="M18 53h42" stroke="#1872c6" stroke-width="6" stroke-linecap="round" />
        <path d="M18 64h79M18 71h45" stroke="#9baec6" stroke-width="3" />
        <path
          v-for="(w, i) in [1, 4, 2, 1, 3, 2, 4, 1, 3, 1, 2, 4, 2, 1, 3, 2]"
          :key="i"
          :d="'M' + (19 + i * 5) + ' 82v23'"
          :stroke-width="w"
          stroke="#18344f"
        />
        <rect class="qc-light" x="20" y="78" width="3" height="31" rx="1.5" fill="#10d6be" />
      </g>
      <g class="qc-loupe">
        <g transform="translate(96 98) rotate(-44)">
          <rect x="-10" y="-10" width="20" height="33" rx="4" :fill="paint('steel')" />
          <rect
            x="-14"
            y="10"
            width="28"
            height="57"
            rx="10"
            :fill="paint('ink')"
            stroke="#10233c"
            stroke-width="1.8"
          />
          <rect x="-14" y="13" width="28" height="9" rx="2" :fill="paint('steel')" />
          <rect x="-14" y="23" width="28" height="3" fill="#25c5da" />
          <path
            v-for="i in 7"
            :key="i"
            :d="'M-10 ' + (28 + 4 * i) + 'h20'"
            stroke="#081b30"
            stroke-width="2"
          />
          <path d="M-7 30v27" stroke="#aacde0" stroke-width="2" opacity=".62" />
        </g>
        <circle cx="64" cy="68" r="55" :fill="paint('ink')" />
        <circle cx="64" cy="63" r="54" :fill="paint('steel')" stroke="#465e76" stroke-width="1.6" />
        <circle cx="64" cy="63" r="50" stroke="#fff" stroke-width="1.5" opacity=".9" />
        <circle cx="64" cy="63" r="47" fill="#0d233b" />
        <circle cx="64" cy="63" r="44" stroke="#c0dfec" stroke-dasharray="1 3" stroke-width="3" />
        <circle cx="64" cy="63" r="40" :fill="paint('glass')" stroke="#49b8ff" stroke-width="1.5" />
        <g class="qc-reticle" stroke="#a5f3ff" stroke-width="2.4" stroke-linecap="round">
          <path d="M42 52v-9h10m24 0h10v9M42 74v9h10m24 0h10v-9M53 63h22M64 52v22" />
          <circle cx="64" cy="63" r="4" fill="#70fff3" stroke="none" />
        </g>
        <path
          class="qc-pass"
          d="M44 64l14 13 26-30"
          pathLength="1"
          stroke="#61ffe0"
          stroke-width="8"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
        <path class="qc-glint" d="M33 55q7-31 43-26Q50 36 40 62z" fill="#ebffff" opacity=".73" />
        <path d="M71 94q19-4 23-22" stroke="#a4f6ff" stroke-width="3" stroke-linecap="round" />
      </g>
    </g>
    <g v-else-if="kind === 'spray-production'" class="tool-paint">
      <g
        v-for="(color, i) in ['#1e95be', '#17b299', '#f19c2c']"
        :key="color"
        class="paint-chip"
        :style="{ '--n': i }"
      >
        <rect x="79" y="50" width="34" height="85" rx="5" :fill="paint('paper')" stroke="#a3afbe" />
        <rect x="82" y="53" width="28" height="44" rx="2" :fill="color" />
        <path d="M84 105h22m-22 6h15" stroke="#8d9bab" stroke-width="3" />
        <circle cx="96" cy="125" r="4" :fill="paint('gold')" />
      </g>
      <g class="paint-tin">
        <path d="M28 51v76c0 26 102 26 102 0V51" :fill="paint('steel')" stroke="#263a54" />
        <path d="M28 62v55c0 25 102 25 102 0V62" :fill="paint('jade')" />
        <ellipse cx="79" cy="51" rx="51" ry="19" :fill="paint('edge')" />
        <ellipse cx="79" cy="51" rx="44" ry="14" fill="#14b79c" />
        <path d="M79 81q-28 32 0 35 27-4 0-35" fill="#e4fff8" />
        <g class="paint-lid">
          <ellipse cx="79" cy="51" rx="53" ry="20" :fill="paint('ink')" />
          <ellipse cx="79" cy="46" rx="53" ry="20" :fill="paint('steel')" stroke="#566a80" />
          <ellipse cx="79" cy="46" rx="45" ry="15" :fill="paint('jade')" stroke="#e4f6ff" stroke-width="2" />
        </g>
      </g>
    </g>
    <!-- The carriage exposes a colour proof under the violet lamp. -->
    <g v-else-if="kind === 'uv-printing'" class="tool-uv">
      <path d="M15 61h128v63l-24 15H17z" :fill="paint('ink')" stroke="#233152" stroke-width="2" />
      <path d="M21 84h105v37H21z" fill="#0c172a" />
      <path d="M22 116h104l-12 15H10z" :fill="paint('edge')" />
      <g class="uv-sheet">
        <path d="M36 96h87l-28 48H8z" :fill="paint('paper')" stroke="#aab7c6" />
        <path
          v-for="(color, i) in ['#18bad9', '#df468c', '#f8c72d', '#263248']"
          :key="i"
          :d="'M' + (41 + i * 19) + ' 103h15l-19 32h-15z'"
          :fill="color"
        />
      </g>
      <g class="uv-carriage">
        <rect x="29" y="70" width="26" height="28" rx="4" :fill="paint('steel')" />
        <path d="M32 98h20l9 17H19z" fill="#a45cff" opacity=".42" />
        <path d="M29 98h26" stroke="#e8caff" stroke-width="4" />
      </g>
      <g class="uv-hood">
        <path
          d="M11 50l25-22h100l12 18v37l-20 11H11z"
          :fill="paint('violet')"
          stroke="#4d3182"
          stroke-width="2"
        />
        <path d="M13 50h114l18-10-9-12H36z" fill="#c6aaf8" opacity=".7" />
        <path d="M127 50l20-9v41l-20 11z" fill="#41285f" opacity=".78" />
        <rect x="24" y="60" width="42" height="22" rx="4" fill="#1b2341" stroke="#d4caff" />
        <path d="M31 68h26m-26 7h16" stroke="#84f8e8" stroke-width="3" />
        <circle cx="111" cy="73" r="5" fill="#5cf2bc" stroke="#344d62" stroke-width="2" />
      </g>
    </g>
    <g v-else-if="kind === 'cutting'" class="tool-fabric">
      <g class="cloth">
        <path d="M40 58h93v66H40z" fill="#9677df" stroke="#4b2d86" />
        <path
          v-for="i in 5"
          :key="i"
          :d="'M42 ' + (61 + i * 10) + 'h90'"
          stroke="#e3d9ff"
          stroke-opacity=".4"
        />
        <path d="M45 100h86" stroke="#fff" stroke-width="2" stroke-dasharray="4 3" />
      </g>
      <g class="roll">
        <rect x="27" y="30" width="98" height="50" rx="22" :fill="paint('violet')" stroke="#553491" />
        <ellipse cx="44" cy="55" rx="20" ry="25" fill="#cfbaff" stroke="#6043a0" stroke-width="2" />
        <ellipse v-for="i in 4" :key="i" cx="44" cy="55" :rx="4 + i * 3" :ry="5 + i * 4" stroke="#65429d" />
        <ellipse cx="44" cy="55" rx="6" ry="8" fill="#533118" stroke="#ffd380" stroke-width="3" />
        <path d="M91 31q32 10 16 48" stroke="#fbdd9b" stroke-width="9" />
      </g>
      <g class="shears">
        <g v-for="i in [1, -1]" :key="i" :transform="'translate(97 101) scale(1 ' + i + ')'">
          <g class="blade">
            <path d="M-49 14L0-6l25-14 4 5L4 4z" :fill="paint('edge')" stroke="#41526a" stroke-width="1.2" />
            <ellipse cx="35" cy="-18" rx="15" ry="10.5" stroke="#9f5516" stroke-width="8" />
            <ellipse cx="35" cy="-19" rx="15" ry="10.5" :stroke="paint('gold')" stroke-width="6" />
          </g>
        </g>
        <use :href="'#' + uid + 'bolt'" x="97" y="101" />
      </g>
    </g>
  </svg>
</template>
