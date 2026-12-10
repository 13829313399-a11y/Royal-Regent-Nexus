<script setup lang="ts">
// Double R outlines from public/brand/huadeng_group_dynamic_logo.svg, original coordinate system.
defineProps<{ scene: 'dashboard' | 'production' | 'qc' }>()
const logo =
  'M 658 163 L 658 192 L 677 202 L 702 220 L 736 253 L 759 284 L 770 303 L 781 328 L 951 328 L 976 334 L 989 340 L 1001 348 L 1022 369 L 1034 389 L 1040 406 L 1043 421 L 1044 439 L 1041 462 L 1035 482 L 1024 505 L 1010 525 L 992 543 L 974 556 L 959 563 L 943 567 L 762 567 L 742 599 L 713 634 L 713 637 L 997 922 L 1291 922 L 1291 920 L 1075 707 L 1076 702 L 1104 684 L 1142 651 L 1173 615 L 1191 588 L 1206 559 L 1217 532 L 1227 496 L 1233 455 L 1233 409 L 1227 369 L 1220 343 L 1208 312 L 1191 281 L 1173 256 L 1141 223 L 1107 198 L 1063 177 L 1022 166 L 996 163 Z M 195 164 L 195 327 L 503 327 L 521 330 L 536 335 L 551 343 L 562 351 L 577 366 L 585 377 L 594 395 L 601 424 L 601 445 L 598 463 L 588 491 L 578 509 L 565 526 L 549 542 L 536 552 L 515 563 L 501 567 L 203 567 L 199 568 L 199 570 L 283 651 L 552 921 L 839 921 L 839 919 L 624 708 L 625 702 L 658 682 L 682 663 L 712 635 L 734 609 L 759 571 L 771 547 L 782 520 L 792 486 L 798 443 L 798 412 L 795 384 L 790 359 L 780 327 L 766 297 L 753 276 L 737 255 L 706 224 L 685 208 L 662 194 L 619 176 L 577 166 L 559 164 Z'
const ribbons = Array.from({ length: 41 }, (_, i) => {
  const t = i / 40
  return `M -12 ${179 + 115 * t} C 180 ${280 - 133 * t} 262 ${-110 + 520 * t} 457 ${126 + 46 * t} S 650 ${60 - 275 * t} 810 ${-10 + 200 * t}`
})
</script>
<template>
  <svg class="av-art" viewBox="0 0 760 260" fill="none" aria-hidden="true" focusable="false">
    <defs>
      <radialGradient id="av-halo">
        <stop stop-color="var(--light)" stop-opacity=".8" />
        <stop offset=".44" stop-color="var(--tone)" stop-opacity=".55" />
        <stop offset="1" stop-color="var(--tone)" stop-opacity="0" />
      </radialGradient>
      <linearGradient id="av-wave" x2="1" y2=".22">
        <stop stop-color="var(--tone)" stop-opacity="0" />
        <stop offset=".29" stop-color="var(--light)" />
        <stop offset=".47" stop-color="var(--tone)" />
        <stop offset=".64" stop-color="#ffffdc" />
        <stop offset=".79" stop-color="var(--light)" />
        <stop offset="1" stop-color="var(--tone)" />
      </linearGradient>
      <linearGradient id="av-face" x1=".12" y1="0" x2=".86" y2="1">
        <stop stop-color="#edfff9" />
        <stop offset=".14" stop-color="var(--light)" />
        <stop offset=".42" stop-color="var(--tone)" />
        <stop offset=".51" stop-color="var(--mid)" />
        <stop offset=".54" stop-color="var(--tone)" />
        <stop offset=".8" stop-color="var(--light)" />
        <stop offset="1" stop-color="#fff9c7" />
      </linearGradient>
      <linearGradient id="av-glass" x1=".06" y1=".3" x2=".99" y2=".68">
        <stop stop-color="var(--light)" stop-opacity=".68" />
        <stop offset=".17" stop-color="var(--mid)" stop-opacity=".9" />
        <stop offset=".44" stop-color="var(--ink)" stop-opacity=".88" />
        <stop offset=".57" stop-color="var(--tone)" stop-opacity=".56" />
        <stop offset=".81" stop-color="var(--mid)" stop-opacity=".6" />
        <stop offset="1" stop-color="#fff" stop-opacity=".78" />
      </linearGradient>
      <linearGradient id="av-edge">
        <stop stop-color="var(--mid)" />
        <stop offset=".2" stop-color="var(--light)" />
        <stop offset=".25" stop-color="var(--ink)" />
        <stop offset=".52" stop-color="var(--light)" />
        <stop offset=".56" stop-color="var(--mid)" />
        <stop offset=".92" stop-color="var(--tone)" />
        <stop offset="1" stop-color="#fff" />
      </linearGradient>
      <linearGradient id="av-glint">
        <stop stop-color="white" stop-opacity="0" />
        <stop offset=".5" stop-color="white" stop-opacity=".9" />
        <stop offset="1" stop-color="white" stop-opacity="0" />
      </linearGradient>
      <pattern id="av-grid" width="34" height="34" patternUnits="userSpaceOnUse">
        <path d="M34 0H0V34" stroke="var(--light)" opacity=".10" />
        <path d="M0 3V0H3" stroke="#fff" opacity=".36" />
      </pattern>
      <filter id="av-blur" x="-45%" y="-100%" width="190%" height="300%">
        <feGaussianBlur stdDeviation="8" />
      </filter>
      <path id="av-rr" :d="logo" fill-rule="evenodd" />
      <clipPath id="av-mask"><use href="#av-rr" /></clipPath>
      <path id="av-plate" d="M-123 0 -7 -49Q0 -52 7 -49L123 0Q129 3 123 6L7 55Q0 58 -7 55L-123 6Q-129 3 -123 0Z" />
    </defs>
    <path fill="url(#av-grid)" d="M118 0h642v260H118z" />
    <ellipse cx="520" cy="132" rx="314" ry="209" fill="url(#av-halo)" opacity=".74" />
    <g class="av-drift">
      <path :d="ribbons[5]" stroke="url(#av-wave)" stroke-width="16" filter="url(#av-blur)" opacity=".62" />
      <path :d="ribbons[32]" stroke="url(#av-wave)" stroke-width="17" filter="url(#av-blur)" opacity=".46" />
      <path
        v-for="(line, i) in ribbons"
        :key="i"
        :d="line"
        stroke="url(#av-wave)"
        :opacity="i === 2 || i === 38 ? 0.9 : 0.22 + i / 160"
        :stroke-width="i === 2 ? 1.6 : 0.63"
      />
    </g>
    <g transform="translate(489 128)">
      <g v-if="scene === 'dashboard'">
        <g transform="rotate(-23)" stroke="url(#av-wave)">
          <ellipse rx="228" ry="85" opacity=".6" stroke-width=".8" />
          <ellipse rx="238" ry="93" stroke-dasharray="1 6" opacity=".68" />
          <ellipse rx="178" ry="108" opacity=".42" stroke-width=".6" />
          <circle cx="228" r="3" fill="#fff" />
          <circle cx="-178" r="2.5" fill="#ffe4a8" />
        </g>
        <g transform="scale(.166) translate(-736 -551)" stroke-linejoin="round">
          <use
            href="#av-rr"
            transform="translate(22 67)"
            fill="var(--ink)"
            stroke="var(--ink)"
            stroke-width="35"
            opacity=".5"
          />
          <use
            v-for="i in 12"
            :key="i"
            href="#av-rr"
            :transform="'translate(' + (13 - i) * 3 + ' ' + (13 - i) * 4 + ')'"
            fill="url(#av-edge)"
            stroke="url(#av-edge)"
            stroke-width="4"
          />
          <use href="#av-rr" fill="url(#av-face)" stroke="#ccfff0" stroke-width="9" />
          <g clip-path="url(#av-mask)">
            <path d="M60 695 1200 85 815 70 0 420Z" fill="#fff" opacity=".18" />
            <path d="M1280 320 700 980 1470 900Z" fill="#034744" opacity=".2" />
            <path class="av-shine" d="M-320 100h310l-540 960h-310z" fill="url(#av-glint)" />
          </g>
        </g>
      </g>
      <g v-else-if="scene === 'production'" transform="rotate(-7)">
        <g stroke="var(--light)" opacity=".62" stroke-dasharray="3 6">
          <path d="M0 -150v300M-123 -82V88M123 -82V88" />
          <use href="#av-plate" y="-92" />
          <use href="#av-plate" y="90" />
        </g>
        <g class="av-stack">
          <g v-for="i in 4" :key="i" :transform="'translate(0 ' + (102 - i * 42) + ')'">
            <path
              d="M-126 3v12l120 52q6 3 12 0l120-52V3"
              fill="url(#av-edge)"
              stroke="var(--light)"
              stroke-width=".8"
            />
            <use href="#av-plate" fill="var(--ink)" opacity=".78" />
            <use
              href="#av-plate"
              :fill="i === 2 ? 'url(#av-face)' : 'url(#av-glass)'"
              stroke="#fff6dd"
              stroke-width="1.6"
            />
            <use href="#av-plate" transform="scale(.86)" stroke="var(--light)" opacity=".8" />
            <g v-if="i === 4" transform="scale(1 .42) rotate(45)" stroke="var(--light)">
              <rect x="-49" y="-49" width="98" height="98" rx="16" />
              <circle r="33" stroke-width="3" />
              <circle r="22" stroke-dasharray="3 4" stroke-width="6" />
              <path d="M-66 0H66M0 -66V66" />
            </g>
          </g>
        </g>
      </g>
      <g v-else>
        <g transform="rotate(-21) scale(1 .86)" stroke="url(#av-edge)">
          <circle r="135" stroke-dasharray="1 7" stroke-width="5" />
          <circle r="125" />
          <circle
            v-for="i in 12"
            :key="i"
            :cx="(13 - i) * 1.6"
            :cy="(13 - i) * 2.2"
            r="102"
            fill="var(--ink)"
            stroke-width="2"
          />
          <circle r="102" fill="url(#av-glass)" stroke-width="4" />
          <circle r="90" stroke="#e4ffff" />
          <circle class="av-dial" r="83" stroke="var(--light)" stroke-width="8" stroke-dasharray="1 4" />
          <circle r="71" fill="url(#av-halo)" stroke-width="2" />
          <circle r="61" fill="var(--ink)" opacity=".78" />
        </g>
        <path
          d="M-34 -14v-10q0-7 7-7h12m30 0h12q7 0 7 7v10m0 28v10q0 7-7 7H15m-30 0h-12q-7 0-7-7V14M-14 0l10 10 21-22"
          stroke="#ecffff"
          stroke-width="4"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
        <path class="av-scan" d="M-159 0H159" stroke="url(#av-glint)" stroke-width="2" />
      </g>
    </g>
    <g
      v-for="(star, i) in [
        [261, 62],
        [627, 192],
        [358, 221],
        [567, 37],
        [696, 90],
        [193, 147],
      ]"
      :key="i"
      :transform="'translate(' + star.join(' ') + ')'"
    >
      <circle r="17" fill="url(#av-halo)" />
      <path d="M-10 0H10M0 -6V6" stroke="white" opacity=".7" />
      <circle r="1.8" fill="white" />
    </g>
  </svg>
</template>
