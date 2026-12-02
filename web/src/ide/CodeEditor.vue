<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Compartment, EditorState, Prec } from '@codemirror/state'
import { EditorView, keymap } from '@codemirror/view'
import { basicSetup } from 'codemirror'
import { loadLanguage } from './languages'
import { editorThemeExtensions } from './editorTheme'

const props = defineProps({
  tab: { type: Object, required: true },
  active: { type: Boolean, default: false },
  theme: { type: String, default: 'light' }
})
const emit = defineEmits(['update', 'save'])

const host = ref(null)
const languageCompartment = new Compartment()
const themeCompartment = new Compartment()
let view = null
let disposed = false

function saveKeymap() {
  return Prec.highest(
    keymap.of([
      {
        key: 'Mod-s',
        preventDefault: true,
        run: () => {
          emit('save', props.tab.path)
          return true
        }
      }
    ])
  )
}

function mount() {
  if (!host.value) return
  view = new EditorView({
    parent: host.value,
    state: EditorState.create({
      doc: props.tab.content || '',
      extensions: [
        basicSetup,
        languageCompartment.of([]),
        themeCompartment.of(editorThemeExtensions(props.theme)),
        saveKeymap(),
        EditorView.updateListener.of((update) => {
          if (update.docChanged && view) {
            emit('update', props.tab.path, update.state.doc.toString())
          }
        }),
        EditorState.readOnly.of(props.tab.editable === false),
        EditorView.editable.of(props.tab.editable !== false)
      ]
    })
  })
  loadLanguage(props.tab.path).then((support) => {
    if (disposed || !view) return
    view.dispatch({ effects: languageCompartment.reconfigure(support) })
  })
  if (props.active) {
    nextTick(() => {
      view?.requestMeasure()
      view?.focus()
    })
  }
}

onMounted(mount)

watch(
  () => props.theme,
  (theme) => {
    if (!view) return
    view.dispatch({ effects: themeCompartment.reconfigure(editorThemeExtensions(theme)) })
  }
)

watch(
  () => props.active,
  (active) => {
    if (!active || !view) return
    nextTick(() => {
      view?.requestMeasure()
      view?.focus()
    })
  }
)

onBeforeUnmount(() => {
  disposed = true
  view?.destroy()
  view = null
})
</script>

<template>
  <div ref="host" class="code-editor" :data-path="tab.path" />
</template>

<style scoped>
.code-editor { height: 100%; min-height: 0; overflow: hidden; }
.code-editor :deep(.cm-editor) { height: 100%; }
.code-editor :deep(.cm-editor.cm-focused) { outline: none; }
.code-editor :deep(.cm-scroller) { overflow: auto; }
.code-editor :deep(.cm-content) { font-size: 12.5px; }
.code-editor :deep(.cm-gutters) { font-size: 11.5px; }
</style>
