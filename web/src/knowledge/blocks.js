const today = () => new Date().toISOString().slice(0, 10)
const plusDays = (days) => {
  const date = new Date()
  date.setDate(date.getDate() + days)
  return date.toISOString().slice(0, 10)
}

function bitable(view) {
  const records = [
    { id: 'r1', title: '需求评审', status: '进行中', owner: '', start: today(), end: plusDays(3), tag: '产品', note: '' },
    { id: 'r2', title: '接口联调', status: '未开始', owner: '', start: plusDays(3), end: plusDays(7), tag: '研发', note: '' }
  ]
  if (view !== 'gantt') records.forEach((record) => { record.start = ''; record.end = '' })
  return { view, records }
}

export const INSERT_GROUPS = [
  {
    title: '基础',
    items: [
      { id: 'h1', label: '一级标题', icon: 'h1', type: 'h1', keywords: 'h1 heading title 标题 一级' },
      { id: 'h2', label: '二级标题', icon: 'h2', type: 'h2', keywords: 'h2 heading title 标题 二级' },
      { id: 'h3', label: '三级标题', icon: 'h3', type: 'h3', keywords: 'h3 heading title 标题 三级' },
      { id: 'ordered', label: '有序列表', icon: 'ordered', type: 'ordered', keywords: 'ordered list ol 列表 有序 编号' },
      { id: 'bullet', label: '无序列表', icon: 'bullet', type: 'bullet', keywords: 'bullet list ul 列表 无序' },
      { id: 'todo', label: '任务', icon: 'todo', type: 'todo', keywords: 'task todo check 任务 待办' },
      { id: 'code', label: '代码块', icon: 'code', type: 'code', keywords: 'code 代码' },
      { id: 'quote', label: '引用', icon: 'quote', type: 'quote', keywords: 'quote 引用' },
      { id: 'callout', label: '高亮块', icon: 'callout', type: 'callout', keywords: 'callout highlight 高亮 提示' },
      { id: 'sync', label: '同步块', icon: 'sync', type: 'sync', keywords: 'sync 同步' },
      { id: 'link', label: '链接', icon: 'link', action: 'link', keywords: 'link url 链接 网址' }
    ]
  },
  {
    title: '常用',
    items: [
      { id: 'todo-common', label: '任务', icon: 'todo', type: 'todo', keywords: 'task todo 任务 待办' },
      { id: 'image', label: '图片', icon: 'image', action: 'upload-image', keywords: 'image picture photo 图片 照片' },
      { id: 'file', label: '视频或文件', icon: 'file', action: 'upload-file', keywords: 'file video attach 附件 文件 视频' },
      { id: 'table', label: '表格', icon: 'table', type: 'table', keywords: 'table 表格' },
      { id: 'columns', label: '分栏', icon: 'columns', type: 'columns', keywords: 'columns layout 分栏' },
      { id: 'callout-common', label: '高亮块', icon: 'callout', type: 'callout', keywords: 'callout 高亮' },
      { id: 'sync-common', label: '同步块', icon: 'sync', type: 'sync', keywords: 'sync 同步' },
      { id: 'button', label: '按钮', icon: 'button', type: 'button', keywords: 'button 按钮' },
      { id: 'formula', label: '公式', icon: 'formula', type: 'formula', keywords: 'formula latex math 公式 数学' },
      { id: 'template', label: '模板', icon: 'template', action: 'template', keywords: 'template 模板' },
      { id: 'subpages', label: '子文档', icon: 'subpage', type: 'subpages', keywords: 'subpage child 子文档 子页面' },
      { id: 'flow', label: '流程图', icon: 'flow', type: 'flow', keywords: 'flow chart diagram 流程图' },
      { id: 'mindmap', label: '思维导图', icon: 'mindmap', type: 'mindmap', keywords: 'mindmap mind map brain 思维导图 脑图 导图' },
      { id: 'toc', label: '目录', icon: 'toc', type: 'toc', keywords: 'toc outline 目录 大纲' }
    ]
  },
  {
    title: '多维表格',
    items: [
      { id: 'bitable-table', label: '表格', icon: 'table', type: 'bitable', attrs: () => ({ data: bitable('table') }), keywords: 'bitable 多维表格 表格' },
      { id: 'bitable-board', label: '看板', icon: 'board', type: 'bitable', attrs: () => ({ data: bitable('board') }), keywords: 'bitable board kanban 多维表格 看板' },
      { id: 'bitable-gantt', label: '甘特图', icon: 'gantt', type: 'bitable', attrs: () => ({ data: bitable('gantt') }), keywords: 'bitable gantt timeline 多维表格 甘特图' },
      { id: 'bitable-gallery', label: '画册', icon: 'gallery', type: 'bitable', attrs: () => ({ data: bitable('gallery') }), keywords: 'bitable gallery 多维表格 画册' }
    ]
  }
]

export function resolveInsertItem(item) {
  if (!item || item.action) return item
  return { type: item.type, attrs: item.attrs ? item.attrs() : undefined }
}

export function filterInsertGroups(query) {
  const needle = String(query || '').trim().toLowerCase()
  let index = 0
  const groups = []
  for (const group of INSERT_GROUPS) {
    const items = group.items
      .filter((item) => {
        if (!needle) return true
        return item.label.toLowerCase().includes(needle) || item.id.toLowerCase().includes(needle) || (item.keywords || '').toLowerCase().includes(needle)
      })
      .map((item) => ({ ...item, flatIndex: index++ }))
    if (items.length) groups.push({ title: group.title, items })
  }
  return groups
}

export const TURN_INTO_ITEMS = [
  { id: 'p', label: '正文', icon: 'text' },
  { id: 'h1', label: '一级标题', icon: 'h1' },
  { id: 'h2', label: '二级标题', icon: 'h2' },
  { id: 'h3', label: '三级标题', icon: 'h3' },
  { id: 'h4', label: '四级标题', icon: 'h4', group: '其他标题' },
  { id: 'h5', label: '五级标题', icon: 'h5', group: '其他标题' },
  { id: 'h6', label: '六级标题', icon: 'h6', group: '其他标题' },
  { id: 'ordered', label: '有序列表', icon: 'ordered' },
  { id: 'bullet', label: '无序列表', icon: 'bullet' },
  { id: 'todo', label: '任务', icon: 'todo' },
  { id: 'code', label: '代码块', icon: 'code' },
  { id: 'quote', label: '引用', icon: 'quote' },
  { id: 'callout', label: '高亮块', icon: 'callout' },
  { id: 'sync', label: '同步块', icon: 'sync' }
]

export const TURN_LABELS = {
  p: '正文',
  h1: 'H1',
  h2: 'H2',
  h3: 'H3',
  h4: 'H4',
  h5: 'H5',
  h6: 'H6',
  bullet: '列表',
  ordered: '列表',
  todo: '任务',
  quote: '引用',
  code: '代码',
  callout: '高亮',
  sync: '同步'
}

export const TEXT_COLORS = [
  { value: '#1f2329', label: '默认' },
  { value: '#646a73', label: '灰色' },
  { value: '#f54a45', label: '红色' },
  { value: '#ff8800', label: '橙色' },
  { value: '#ffc60a', label: '黄色' },
  { value: '#2ea121', label: '绿色' },
  { value: '#245bdb', label: '蓝色' },
  { value: '#7f3bf5', label: '紫色' }
]

export const BACKGROUND_COLORS = [
  { value: '', label: '无背景' },
  { value: '#fde2e2', label: '浅红' },
  { value: '#fff3c4', label: '浅黄' },
  { value: '#d9f5d0', label: '浅绿' },
  { value: '#d6e4ff', label: '浅蓝' },
  { value: '#e8deff', label: '浅紫' },
  { value: '#dee0e3', label: '灰色' },
  { value: '#f54a45', label: '红色' },
  { value: '#ff8800', label: '橙色' },
  { value: '#ffc60a', label: '黄色' },
  { value: '#2ea121', label: '绿色' },
  { value: '#245bdb', label: '蓝色' },
  { value: '#7f3bf5', label: '紫色' }
]
