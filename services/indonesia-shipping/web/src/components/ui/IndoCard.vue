<template>
  <section class="indo-card">
    <header v-if="$slots.header" class="card-header"><slot name="header" /></header>
    <slot />
    <footer v-if="$slots.footer" class="card-footer"><slot name="footer" /></footer>
  </section>
</template>
