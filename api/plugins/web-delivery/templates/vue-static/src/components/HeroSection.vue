<script setup>
defineProps({
  eyebrow: { type: String, default: '' },
  title: { type: String, default: '' },
  subtitle: { type: String, default: '' },
  primaryLabel: { type: String, default: '立即开始' },
  primaryHref: { type: String, default: '#start' }
})
</script>

<template>
  <section class="hero">
    <div class="hero-copy">
      <span v-if="eyebrow" class="eyebrow">{{ eyebrow }}</span>
      <h1>{{ title }}</h1>
      <p>{{ subtitle }}</p>
      <div class="hero-actions">
        <a class="primary" :href="primaryHref">{{ primaryLabel }}</a>
      </div>
    </div>
    <div class="hero-visual" aria-hidden="true">
      <slot name="visual" />
    </div>
  </section>
</template>

<style scoped>
.hero { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, .95fr); gap: 40px; align-items: center; padding: clamp(40px, 7vw, 96px) 0; }
.hero-copy { max-width: 920px; min-width: 0; }
h1 { margin: 12px 0 16px; font-size: clamp(2.1rem, 4.6vw, 3.8rem); line-height: 1.14; letter-spacing: -.02em; text-wrap: balance; overflow-wrap: anywhere; }
p { margin: 0 0 24px; color: #475569; font-size: clamp(1rem, 1.5vw, 1.15rem); max-width: 64ch; }
.hero-actions { display: flex; flex-wrap: wrap; gap: 12px; }
.primary { display: inline-flex; align-items: center; min-height: 44px; padding: 0 22px; border-radius: 12px; background: linear-gradient(135deg, #2563eb, #7c3aed); color: #fff; text-decoration: none; font-weight: 700; }
@media (max-width: 900px) { .hero { grid-template-columns: minmax(0, 1fr); gap: 28px; } }
</style>
