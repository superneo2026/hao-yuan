const NODE_COLORS = {
  light: {
    start: { fill: '#e7f8f0', stroke: '#0e9d6d', color: '#086746' },
    end: { fill: '#fdecec', stroke: '#e5484d', color: '#9b1c20' },
    process: { fill: '#ffffff', stroke: '#5f54e8', color: '#1d2250' },
    decision: { fill: '#fff6df', stroke: '#d97706', color: '#7a4300' },
    io: { fill: '#eaf4ff', stroke: '#2581e8', color: '#164a86' },
    document: { fill: '#f2f7ff', stroke: '#3b82f6', color: '#1e3a8a' },
    multidoc: { fill: '#eef5ff', stroke: '#3b82f6', color: '#1e3a8a' },
    database: { fill: '#eef1ff', stroke: '#6358e8', color: '#2f2890' },
    preparation: { fill: '#f1fbf7', stroke: '#0d9488', color: '#115e59' },
    manual: { fill: '#fff7ed', stroke: '#ea8a24', color: '#7c2d12' },
    manualinput: { fill: '#fff7ed', stroke: '#ea8a24', color: '#7c2d12' },
    delay: { fill: '#f5f3ff', stroke: '#7c3aed', color: '#4c1d95' },
    offpage: { fill: '#f0f9ff', stroke: '#0284c7', color: '#075985' },
    connector: { fill: '#ffffff', stroke: '#5f54e8', color: '#2f2890' },
    note: { fill: '#fffbe4', stroke: '#c9a227', color: '#6b5310' },
    subprocess: { fill: '#f4f6fb', stroke: '#58657d', color: '#293247' }
  },
  dark: {
    start: { fill: '#123527', stroke: '#3ad9a2', color: '#baf5dc' },
    end: { fill: '#3a1c21', stroke: '#ff7b7b', color: '#ffd0d0' },
    process: { fill: '#1b1f2e', stroke: '#8b7dff', color: '#eef2f9' },
    decision: { fill: '#3a2d12', stroke: '#f2b968', color: '#ffe4b5' },
    io: { fill: '#15263f', stroke: '#5daeff', color: '#d6eaff' },
    document: { fill: '#13233d', stroke: '#6cb2ff', color: '#d8ebff' },
    multidoc: { fill: '#13233d', stroke: '#6cb2ff', color: '#d8ebff' },
    database: { fill: '#232046', stroke: '#9b93ff', color: '#e3e0ff' },
    preparation: { fill: '#102c2b', stroke: '#3fd6c5', color: '#c3f5ee' },
    manual: { fill: '#3a2412', stroke: '#f3a45b', color: '#ffe2c4' },
    manualinput: { fill: '#3a2412', stroke: '#f3a45b', color: '#ffe2c4' },
    delay: { fill: '#271a45', stroke: '#b18cff', color: '#eadfff' },
    offpage: { fill: '#11283c', stroke: '#63bdf5', color: '#d2ecff' },
    connector: { fill: '#1b1f2e', stroke: '#8b7dff', color: '#eef2f9' },
    note: { fill: '#30280f', stroke: '#e6c85c', color: '#fff0b8' },
    subprocess: { fill: '#1c2331', stroke: '#9db0cc', color: '#e2e9f5' }
  }
}

function isDark() {
  return document.documentElement.dataset.theme === 'dark'
}

export function nodePalette(type) {
  const mode = isDark() ? 'dark' : 'light'
  return NODE_COLORS[mode][type] || NODE_COLORS[mode].process
}

function customStyle(properties) {
  const style = properties?.style
  if (!style || typeof style !== 'object') return {}
  const out = {}
  for (const key of ['fill', 'stroke', 'strokeWidth', 'strokeDasharray', 'opacity']) {
    if (style[key] !== undefined && style[key] !== null && style[key] !== '') out[key] = style[key]
  }
  return out
}

function customTextStyle(properties, fallback) {
  const style = properties?.textStyle
  const out = {
    color: fallback.color,
    fontSize: 13,
    fontWeight: 500,
    lineHeight: 1.35
  }
  if (style && typeof style === 'object') {
    for (const key of ['color', 'fontSize', 'fontWeight', 'fontFamily', 'lineHeight']) {
      if (style[key] !== undefined && style[key] !== null && style[key] !== '') out[key] = style[key]
    }
  }
  return out
}

function svgStyle(style) {
  const out = {}
  for (const key of ['fill', 'stroke', 'strokeWidth', 'strokeDasharray', 'opacity']) {
    if (style[key] !== undefined) out[key] = style[key]
  }
  return out
}

function anchorList(model) {
  const { x, y, width, height } = model
  return [
    { x, y: y - height / 2, id: `${model.id}_top` },
    { x: x + width / 2, y, id: `${model.id}_right` },
    { x, y: y + height / 2, id: `${model.id}_bottom` },
    { x: x - width / 2, y, id: `${model.id}_left` }
  ]
}

function docPath(left, top, width, height, wave) {
  const right = left + width
  const bottom = top + height - wave
  return `M ${left} ${top} L ${right} ${top} L ${right} ${bottom} C ${right - width * 0.25} ${bottom + wave * 0.8}, ${left + width * 0.25} ${bottom + wave * 0.8}, ${left} ${bottom} Z`
}

export function registerFlowNodes(lf) {
  lf.register('start', ({ RectNode, RectNodeModel }) => {
    class StartModel extends RectNodeModel {
      setAttributes() {
        super.setAttributes()
        if (!this.properties.width) this.width = 112
        if (!this.properties.height) this.height = 44
        this.radius = this.height / 2
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('start'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('start')), fontWeight: 600 }
      }
      getDefaultAnchor() {
        const { x, y, width, height } = this
        return [
          { x, y: y - height / 2, id: `${this.id}_top` },
          { x: x + width / 2, y, id: `${this.id}_right` },
          { x, y: y + height / 2, id: `${this.id}_bottom` },
          { x: x - width / 2, y, id: `${this.id}_left` }
        ]
      }
    }
    class StartView extends RectNode {}
    return { view: StartView, model: StartModel }
  })

  lf.register('end', ({ RectNode, RectNodeModel }) => {
    class EndModel extends RectNodeModel {
      setAttributes() {
        super.setAttributes()
        if (!this.properties.width) this.width = 112
        if (!this.properties.height) this.height = 44
        this.radius = this.height / 2
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('end'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('end')), fontWeight: 600 }
      }
      getDefaultAnchor() {
        const { x, y, width, height } = this
        return [
          { x, y: y - height / 2, id: `${this.id}_top` },
          { x: x + width / 2, y, id: `${this.id}_right` },
          { x, y: y + height / 2, id: `${this.id}_bottom` },
          { x: x - width / 2, y, id: `${this.id}_left` }
        ]
      }
    }
    class EndView extends RectNode {}
    return { view: EndView, model: EndModel }
  })

  lf.register('process', ({ RectNode, RectNodeModel }) => {
    class ProcessModel extends RectNodeModel {
      setAttributes() {
        super.setAttributes()
        if (!this.properties.width) this.width = 160
        if (!this.properties.height) this.height = 52
        const custom = this.properties?.radius ?? this.properties?.style?.radius
        this.radius = custom != null ? Number(custom) : 10
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('process'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('process')) }
      }
    }
    class ProcessView extends RectNode {}
    return { view: ProcessView, model: ProcessModel }
  })

  lf.register('decision', ({ DiamondNode, DiamondNodeModel }) => {
    class DecisionModel extends DiamondNodeModel {
      setAttributes() {
        super.setAttributes()
        const w = Number(this.properties.width) || 152
        const h = Number(this.properties.height) || 86
        this.rx = Number(this.properties.rx) || Math.round(w / 2)
        this.ry = Number(this.properties.ry) || Math.round(h / 2)
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('decision'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('decision')), fontSize: 12.5 }
      }
    }
    class DecisionView extends DiamondNode {}
    return { view: DecisionView, model: DecisionModel }
  })

  lf.register('io', ({ PolygonNode, PolygonNodeModel }) => {
    class IoModel extends PolygonNodeModel {
      setAttributes() {
        super.setAttributes()
        const w = Number(this.properties.width) || 160
        const h = Number(this.properties.height) || 52
        this.points = [
          [Math.round(w * 0.14), 0],
          [w, 0],
          [Math.round(w * 0.86), h],
          [0, h]
        ]
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('io'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('io')) }
      }
      getDefaultAnchor() {
        const { x, y, width, height } = this
        return [
          { x, y: y - height / 2, id: `${this.id}_top` },
          { x: x + width / 2, y, id: `${this.id}_right` },
          { x, y: y + height / 2, id: `${this.id}_bottom` },
          { x: x - width / 2, y, id: `${this.id}_left` }
        ]
      }
    }
    class IoView extends PolygonNode {}
    return { view: IoView, model: IoModel }
  })

  lf.register('database', ({ RectNode, RectNodeModel, h }) => {
    class DatabaseModel extends RectNodeModel {
      setAttributes() {
        super.setAttributes()
        if (!this.properties.width) this.width = 140
        if (!this.properties.height) this.height = 64
        this.radius = 0
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('database'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('database')) }
      }
    }
    class DatabaseView extends RectNode {
      getShape() {
        const model = this.props.model
        const style = model.getNodeStyle()
        const { x, y, width, height } = model
        const ry = Math.min(10, height / 6)
        const left = x - width / 2
        const right = x + width / 2
        const top = y - height / 2
        const bottom = y + height / 2
        const d = `M ${left} ${top + ry} C ${left} ${top - ry * 0.7}, ${right} ${top - ry * 0.7}, ${right} ${top + ry} L ${right} ${bottom - ry} C ${right} ${bottom + ry * 0.7}, ${left} ${bottom + ry * 0.7}, ${left} ${bottom - ry} Z`
        const stroke = style.stroke || '#6358e8'
        const strokeWidth = Number(style.strokeWidth) || 1.6
        return h('g', {}, [
          h('path', { d, ...svgStyle(style) }),
          h('ellipse', { cx: x, cy: top + ry, rx: width / 2, ry: ry * 0.72, fill: 'none', stroke, strokeWidth })
        ])
      }
    }
    return { view: DatabaseView, model: DatabaseModel }
  })

  lf.register('note', ({ RectNode, RectNodeModel }) => {
    class NoteModel extends RectNodeModel {
      setAttributes() {
        super.setAttributes()
        if (!this.properties.width) this.width = 156
        if (!this.properties.height) this.height = 64
        const custom = this.properties?.radius ?? this.properties?.style?.radius
        this.radius = custom != null ? Number(custom) : 8
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.4, strokeDasharray: '5,4', ...base, ...nodePalette('note'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('note')), fontSize: 12.5 }
      }
    }
    class NoteView extends RectNode {}
    return { view: NoteView, model: NoteModel }
  })

  lf.register('subprocess', ({ RectNode, RectNodeModel, h }) => {
    class SubprocessModel extends RectNodeModel {
      setAttributes() {
        super.setAttributes()
        if (!this.properties.width) this.width = 160
        if (!this.properties.height) this.height = 56
        const custom = this.properties?.radius ?? this.properties?.style?.radius
        this.radius = custom != null ? Number(custom) : 6
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('subprocess'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('subprocess')) }
      }
    }
    class SubprocessView extends RectNode {
      getShape() {
        const model = this.props.model
        const style = model.getNodeStyle()
        const { x, y, width, height } = model
        const left = x - width / 2
        const top = y - height / 2
        const stroke = style.stroke || '#58657d'
        const strokeWidth = Number(style.strokeWidth) || 1.6
        return h('g', {}, [
          h('rect', { x: left, y: top, width, height, rx: 6, ry: 6, ...svgStyle(style) }),
          h('line', { x1: left + 10, y1: top + 1, x2: left + 10, y2: top + height - 1, stroke, strokeWidth }),
          h('line', { x1: x + width / 2 - 10, y1: top + 1, x2: x + width / 2 - 10, y2: top + height - 1, stroke, strokeWidth })
        ])
      }
    }
    return { view: SubprocessView, model: SubprocessModel }
  })

  lf.register('document', ({ RectNode, RectNodeModel, h }) => {
    class DocumentModel extends RectNodeModel {
      setAttributes() {
        super.setAttributes()
        if (!this.properties.width) this.width = 156
        if (!this.properties.height) this.height = 60
        this.radius = 4
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('document'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('document')) }
      }
      getDefaultAnchor() {
        return anchorList(this)
      }
    }
    class DocumentView extends RectNode {
      getShape() {
        const model = this.props.model
        const style = model.getNodeStyle()
        const { x, y, width, height } = model
        const left = x - width / 2
        const top = y - height / 2
        const wave = Math.min(12, height * 0.18)
        const d = docPath(left, top, width, height, wave)
        return h('g', {}, [
          h('path', { d, ...svgStyle(style) }),
          h('path', { d: `M ${left} ${top + height - wave} C ${left + width * 0.25} ${top + height - wave * 0.2}, ${left + width * 0.75} ${top + height - wave * 1.8}, ${left + width} ${top + height - wave}`, fill: 'none', stroke: style.stroke || '#3b82f6', strokeWidth: Number(style.strokeWidth) || 1.4, opacity: 0.55 })
        ])
      }
    }
    return { view: DocumentView, model: DocumentModel }
  })

  lf.register('multidoc', ({ RectNode, RectNodeModel, h }) => {
    class MultiDocModel extends RectNodeModel {
      setAttributes() {
        super.setAttributes()
        if (!this.properties.width) this.width = 156
        if (!this.properties.height) this.height = 66
        this.radius = 4
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('multidoc'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('multidoc')) }
      }
      getDefaultAnchor() {
        return anchorList(this)
      }
    }
    class MultiDocView extends RectNode {
      getShape() {
        const model = this.props.model
        const style = model.getNodeStyle()
        const { x, y, width, height } = model
        const left = x - width / 2
        const top = y - height / 2
        const wave = Math.min(10, height * 0.15)
        const inset = 9
        return h('g', {}, [
          h('path', { d: docPath(left + inset * 1.6, top, width - inset, height - inset, wave), fill: style.fill || '#eef5ff', stroke: style.stroke || '#3b82f6', strokeWidth: 1.3, opacity: 0.65 }),
          h('path', { d: docPath(left + inset * 0.8, top + inset * 0.5, width - inset, height - inset, wave), fill: style.fill || '#eef5ff', stroke: style.stroke || '#3b82f6', strokeWidth: 1.4, opacity: 0.82 }),
          h('path', { d: docPath(left, top + inset, width - inset, height - inset, wave), ...svgStyle(style) })
        ])
      }
    }
    return { view: MultiDocView, model: MultiDocModel }
  })

  lf.register('preparation', ({ PolygonNode, PolygonNodeModel }) => {
    class PreparationModel extends PolygonNodeModel {
      setAttributes() {
        super.setAttributes()
        const w = Number(this.properties.width) || 156
        const h = Number(this.properties.height) || 58
        this.points = [
          [Math.round(w * 0.18), 0],
          [Math.round(w * 0.82), 0],
          [w, Math.round(h / 2)],
          [Math.round(w * 0.82), h],
          [Math.round(w * 0.18), h],
          [0, Math.round(h / 2)]
        ]
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('preparation'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('preparation')) }
      }
      getDefaultAnchor() {
        return anchorList(this)
      }
    }
    class PreparationView extends PolygonNode {}
    return { view: PreparationView, model: PreparationModel }
  })

  lf.register('manual', ({ PolygonNode, PolygonNodeModel }) => {
    class ManualModel extends PolygonNodeModel {
      setAttributes() {
        super.setAttributes()
        const w = Number(this.properties.width) || 156
        const h = Number(this.properties.height) || 54
        this.points = [
          [Math.round(w * 0.12), 0],
          [Math.round(w * 0.88), 0],
          [w, h],
          [0, h]
        ]
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('manual'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('manual')) }
      }
      getDefaultAnchor() {
        return anchorList(this)
      }
    }
    class ManualView extends PolygonNode {}
    return { view: ManualView, model: ManualModel }
  })

  lf.register('manualinput', ({ PolygonNode, PolygonNodeModel }) => {
    class ManualInputModel extends PolygonNodeModel {
      setAttributes() {
        super.setAttributes()
        const w = Number(this.properties.width) || 156
        const h = Number(this.properties.height) || 54
        this.points = [
          [0, Math.round(h * 0.3)],
          [w, 0],
          [w, h],
          [0, h]
        ]
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('manualinput'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('manualinput')) }
      }
      getDefaultAnchor() {
        return anchorList(this)
      }
    }
    class ManualInputView extends PolygonNode {}
    return { view: ManualInputView, model: ManualInputModel }
  })

  lf.register('delay', ({ RectNode, RectNodeModel, h }) => {
    class DelayModel extends RectNodeModel {
      setAttributes() {
        super.setAttributes()
        if (!this.properties.width) this.width = 156
        if (!this.properties.height) this.height = 54
        this.radius = 0
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('delay'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('delay')) }
      }
      getDefaultAnchor() {
        return anchorList(this)
      }
    }
    class DelayView extends RectNode {
      getShape() {
        const model = this.props.model
        const style = model.getNodeStyle()
        const { x, y, width, height } = model
        const left = x - width / 2
        const top = y - height / 2
        const bottom = y + height / 2
        const cx = left + width * 0.45
        const r = height / 2
        const d = `M ${left} ${top} L ${cx} ${top} A ${r} ${r} 0 0 1 ${cx} ${bottom} L ${left} ${bottom} Z`
        return h('path', { d, ...svgStyle(style) })
      }
    }
    return { view: DelayView, model: DelayModel }
  })

  lf.register('offpage', ({ PolygonNode, PolygonNodeModel }) => {
    class OffpageModel extends PolygonNodeModel {
      setAttributes() {
        super.setAttributes()
        const w = Number(this.properties.width) || 120
        const h = Number(this.properties.height) || 62
        this.points = [
          [0, 0],
          [w, 0],
          [w, Math.round(h * 0.68)],
          [Math.round(w / 2), h],
          [0, Math.round(h * 0.68)]
        ]
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('offpage'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('offpage')) }
      }
      getDefaultAnchor() {
        return anchorList(this)
      }
    }
    class OffpageView extends PolygonNode {}
    return { view: OffpageView, model: OffpageModel }
  })

  lf.register('connector', ({ RectNode, RectNodeModel }) => {
    class ConnectorModel extends RectNodeModel {
      setAttributes() {
        super.setAttributes()
        const size = Number(this.properties.width) || 56
        this.width = size
        this.height = Number(this.properties.height) || size
        this.radius = Math.min(this.width, this.height) / 2
      }
      getNodeStyle() {
        const base = super.getNodeStyle()
        return { strokeWidth: 1.6, ...base, ...nodePalette('connector'), ...customStyle(this.properties) }
      }
      getTextStyle() {
        return { ...super.getTextStyle(), ...customTextStyle(this.properties, nodePalette('connector')) }
      }
      getDefaultAnchor() {
        return anchorList(this)
      }
    }
    class ConnectorView extends RectNode {}
    return { view: ConnectorView, model: ConnectorModel }
  })
}

export function graphTheme(mode = 'light') {
  const dark = mode === 'dark'
  return {
    baseNode: { fill: dark ? '#1b1f2e' : '#ffffff', stroke: dark ? '#8b7dff' : '#5f54e8', strokeWidth: 1.6 },
    baseEdge: { stroke: dark ? '#a9b3c6' : '#5c667a', strokeWidth: 1.8, radius: 14 },
    nodeText: {
      color: dark ? '#eef2f9' : '#1d2250',
      fontSize: 13,
      fontWeight: 500,
      lineHeight: 1.35,
      overflowMode: 'default'
    },
    edgeText: {
      fontSize: 12,
      color: dark ? '#dfe5f0' : '#3c465c',
      background: { fill: dark ? '#1e2433' : '#ffffff' },
      overflowMode: 'default',
      textWidth: 120
    },
    anchor: {
      r: 4,
      fill: dark ? '#1b1f2e' : '#ffffff',
      stroke: dark ? '#8b7dff' : '#5f54e8',
      strokeWidth: 1.6,
      fillOpacity: 1
    },
    anchorLine: { stroke: dark ? '#8b7dff' : '#5f54e8', strokeWidth: 1.6, strokeDasharray: '4,3' },
    outline: {
      fill: 'transparent',
      stroke: dark ? '#8b7dff' : '#5f54e8',
      strokeWidth: 2,
      strokeDasharray: '5,4',
      radius: 10
    },
    edgeOutline: {
      fill: 'transparent',
      stroke: dark ? '#8b7dff' : '#5f54e8',
      strokeWidth: 2,
      strokeDasharray: '5,4',
      radius: 10,
      hover: { stroke: dark ? '#a99fff' : '#4b40d8' }
    },
    snapline: { stroke: dark ? '#4d5b75' : '#b7c1d4', strokeWidth: 1, strokeDasharray: '4,4' },
    grid: { line: { stroke: dark ? '#232b3d' : '#e6ebf5', strokeWidth: 1 } }
  }
}
