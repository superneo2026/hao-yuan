import { EditorView } from '@codemirror/view'
import { oneDark } from '@codemirror/theme-one-dark'

const FONT = '"JetBrains Mono", "Cascadia Code", "SFMono-Regular", Consolas, "Liberation Mono", monospace'

const light = EditorView.theme(
  {
    '&': { backgroundColor: '#fbfcff', color: '#26324a', height: '100%' },
    '.cm-content': { caretColor: '#5f54e8', fontFamily: FONT },
    '.cm-scroller': { fontFamily: FONT, lineHeight: '1.55' },
    '.cm-gutters': {
      backgroundColor: '#f6f8fc',
      color: '#98a2b5',
      border: 'none',
      borderRight: '1px solid #e3e8f2'
    },
    '.cm-activeLine': { backgroundColor: 'rgba(95, 84, 232, 0.055)' },
    '.cm-activeLineGutter': { backgroundColor: 'rgba(95, 84, 232, 0.07)', color: '#5f54e8' },
    '.cm-selectionBackground, &.cm-focused .cm-selectionBackground, .cm-content ::selection': {
      backgroundColor: 'rgba(95, 84, 232, 0.18)'
    },
    '.cm-cursor, .cm-dropCursor': { borderLeftColor: '#5f54e8' },
    '.cm-matchingBracket': { backgroundColor: 'rgba(95, 84, 232, 0.14)', outline: 'none' },
    '.cm-searchMatch': { backgroundColor: 'rgba(242, 185, 104, 0.35)' },
    '.cm-searchMatch.cm-searchMatch-selected': { backgroundColor: 'rgba(242, 185, 104, 0.55)' },
    '.cm-panels': { backgroundColor: '#f5f7fc', color: '#26324a' },
    '.cm-panels-top': { borderBottom: '1px solid #e3e8f2' },
    '.cm-panels-bottom': { borderTop: '1px solid #e3e8f2' },
    '.cm-tooltip': {
      border: '1px solid #e3e8f2',
      backgroundColor: '#ffffff',
      borderRadius: '8px',
      boxShadow: '0 12px 32px rgba(28, 39, 67, 0.12)'
    },
    '.cm-foldPlaceholder': { backgroundColor: '#eef2f9', border: 'none', color: '#6b768c' }
  },
  { dark: false }
)

const dark = EditorView.theme(
  {
    '&': { backgroundColor: '#0a0e16', color: '#d6dce8', height: '100%' },
    '.cm-content': { caretColor: '#8b7dff', fontFamily: FONT },
    '.cm-scroller': { fontFamily: FONT, lineHeight: '1.55' },
    '.cm-gutters': {
      backgroundColor: '#0d1119',
      color: '#616b7f',
      border: 'none',
      borderRight: '1px solid #1b2130'
    },
    '.cm-activeLine': { backgroundColor: 'rgba(139, 125, 255, 0.07)' },
    '.cm-activeLineGutter': { backgroundColor: 'rgba(139, 125, 255, 0.10)', color: '#8b7dff' },
    '.cm-selectionBackground, &.cm-focused .cm-selectionBackground, .cm-content ::selection': {
      backgroundColor: 'rgba(139, 125, 255, 0.28)'
    },
    '.cm-cursor, .cm-dropCursor': { borderLeftColor: '#8b7dff' },
    '.cm-matchingBracket': { backgroundColor: 'rgba(139, 125, 255, 0.18)', outline: 'none' },
    '.cm-panels': { backgroundColor: '#11141d', color: '#d6dce8' },
    '.cm-panels-top': { borderBottom: '1px solid #242b3a' },
    '.cm-panels-bottom': { borderTop: '1px solid #242b3a' },
    '.cm-tooltip': {
      border: '1px solid #333c51',
      backgroundColor: '#11141d',
      borderRadius: '8px',
      boxShadow: '0 16px 44px rgba(0, 0, 0, 0.32)'
    },
    '.cm-foldPlaceholder': { backgroundColor: '#161a25', border: 'none', color: '#8b95a9' }
  },
  { dark: true }
)

export function editorThemeExtensions(theme) {
  return theme === 'dark' ? [oneDark, dark] : [light]
}
