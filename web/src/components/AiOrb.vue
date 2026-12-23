<script setup>
import { computed } from 'vue'

const props = defineProps({
  status: { type: String, default: 'idle' },
  size: { type: [Number, String], default: 40 },
  label: { type: String, default: 'H' },
  rings: { type: Boolean, default: true }
})

const tone = computed(() => {
  if (['waiting_input', 'waiting', 'stale'].includes(props.status)) return 'waiting'
  if (['error', 'cancelled'].includes(props.status)) return 'error'
  if (['done'].includes(props.status)) return 'done'
  if (['running', 'queued', 'thinking'].includes(props.status)) return 'busy'
  return 'idle'
})
const px = computed(() => (typeof props.size === 'number' ? `${props.size}px` : props.size))
const style = computed(() => ({ '--orb-size': px.value }))
</script>

<template>
  <span class="ai-orb" :class="[tone, { 'no-rings': !rings }]" :style="style" aria-hidden="true">
    <span class="orb-aura" />
    <span class="orb-core">
      <span class="orb-sheen" />
      <span class="orb-mark">{{ label }}</span>
    </span>
    <span v-if="rings" class="orb-ring ring-a" />
    <span v-if="rings" class="orb-ring ring-b" />
    <span v-if="tone === 'busy'" class="orb-satellite s1" />
    <span v-if="tone === 'busy'" class="orb-satellite s2" />
  </span>
</template>

<style scoped>
.ai-orb {
  --orb-tone: var(--agent, var(--brand));
  --orb-tone-2: var(--agent-2, var(--brand-2));
  position: relative;
  width: var(--orb-size);
  height: var(--orb-size);
  flex: 0 0 var(--orb-size);
  display: inline-grid;
  place-items: center;
  isolation: isolate;
}
.ai-orb.waiting { --orb-tone: var(--warn); --orb-tone-2: #ffd18d; }
.ai-orb.error { --orb-tone: var(--bad); --orb-tone-2: #ffb2bd; }
.ai-orb.done { --orb-tone: var(--agent, var(--brand)); --orb-tone-2: var(--agent-2, var(--brand-2)); }
.orb-aura {
  position: absolute;
  inset: -24%;
  border-radius: 50%;
  background: radial-gradient(circle, color-mix(in srgb, var(--orb-tone) 42%, transparent), transparent 68%);
  filter: blur(calc(var(--orb-size) * .09));
  opacity: .7;
  transition: opacity .3s var(--ease), background .3s var(--ease);
  z-index: -1;
}
.orb-core {
  position: absolute;
  inset: 19%;
  border-radius: 26%;
  display: grid;
  place-items: center;
  overflow: hidden;
  transform: rotate(45deg);
  background:
    radial-gradient(circle at 30% 22%, color-mix(in srgb, #fff 52%, var(--orb-tone-2)), transparent 38%),
    radial-gradient(circle at 70% 84%, color-mix(in srgb, var(--orb-tone-2) 58%, transparent), transparent 46%),
    linear-gradient(145deg, var(--orb-tone), color-mix(in srgb, var(--orb-tone) 58%, #052a26));
  border: 1px solid color-mix(in srgb, #fff 24%, transparent);
  box-shadow:
    inset 0 1px 0 color-mix(in srgb, #fff 46%, transparent),
    inset 0 -10px 20px color-mix(in srgb, #001b17 34%, transparent),
    0 10px 28px color-mix(in srgb, var(--orb-tone) 38%, transparent);
  transition: border-radius .3s var(--ease), background .3s var(--ease);
}
.orb-sheen {
  position: absolute;
  inset: -20% -60%;
  background: linear-gradient(115deg, transparent 34%, rgba(255, 255, 255, .38) 50%, transparent 66%);
  transform: translateX(-70%);
  animation: orb-sheen 5.2s var(--ease) infinite;
  opacity: .65;
  pointer-events: none;
}
.orb-mark {
  position: relative;
  z-index: 1;
  color: #fff;
  font-size: calc(var(--orb-size) * .34);
  font-weight: 820;
  letter-spacing: -.05em;
  text-shadow: 0 1px 6px color-mix(in srgb, #00201b 42%, transparent);
  line-height: 1;
  transform: rotate(-45deg);
}
.orb-ring {
  position: absolute;
  border-radius: 50%;
  pointer-events: none;
  transition: border-color .3s var(--ease), opacity .3s var(--ease);
}
.ring-a {
  inset: -1%;
  border: 1px solid color-mix(in srgb, var(--orb-tone) 34%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, #fff 8%, transparent);
  animation: orb-orbit 12s linear infinite;
}
.ring-b {
  inset: -10%;
  border: 1px dashed color-mix(in srgb, var(--orb-tone) 24%, transparent);
  opacity: .7;
  animation: orb-orbit-reverse 18s linear infinite;
}
.orb-satellite {
  position: absolute;
  width: calc(var(--orb-size) * .075);
  height: calc(var(--orb-size) * .075);
  min-width: 3px;
  min-height: 3px;
  border-radius: 50%;
  background: color-mix(in srgb, var(--orb-tone-2) 86%, #fff);
  box-shadow: 0 0 8px color-mix(in srgb, var(--orb-tone) 80%, transparent);
  animation: orb-sat 3.6s ease-in-out infinite;
}
.s1 { top: 3%; right: 8%; }
.s2 { bottom: 8%; left: 2%; animation-delay: -1.6s; }
.ai-orb.busy .orb-aura { opacity: 1; animation: orb-breathe 2.2s ease-in-out infinite; }
.ai-orb.busy .ring-a { border-color: color-mix(in srgb, var(--orb-tone) 58%, transparent); }
.ai-orb.waiting .orb-aura { opacity: 1; animation: orb-breathe 1.35s ease-in-out infinite; }
.ai-orb.error .orb-aura { opacity: .95; animation: orb-breathe 1s ease-in-out infinite; }
.ai-orb.done .orb-aura { animation: orb-flash 1.4s var(--ease); }
@keyframes orb-sheen {
  0%, 16% { transform: translateX(-70%); }
  42%, 100% { transform: translateX(70%); }
}
@keyframes orb-orbit { to { transform: rotate(360deg); } }
@keyframes orb-orbit-reverse { to { transform: rotate(-360deg); } }
@keyframes orb-breathe {
  0%, 100% { transform: scale(.92); opacity: .55; }
  50% { transform: scale(1.12); opacity: 1; }
}
@keyframes orb-flash {
  0% { transform: scale(.7); opacity: 1; }
  100% { transform: scale(1.35); opacity: .35; }
}
@keyframes orb-sat {
  0%, 100% { transform: translateY(0) scale(.85); opacity: .55; }
  50% { transform: translateY(-3px) scale(1.15); opacity: 1; }
}
@media (prefers-reduced-motion: reduce) {
  .orb-sheen, .ring-a, .ring-b, .orb-satellite, .orb-aura { animation: none !important; }
}
</style>
