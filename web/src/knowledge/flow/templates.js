import { FLOW_VERSION, createFlowEdge, createFlowNode } from './schema.js'

function build(nodes, links) {
  const list = nodes.map(([key, type, x, y, text, attrs]) =>
    createFlowNode(type, x, y, { id: `n_${key}`, text, ...(attrs || {}) })
  )
  const map = new Map(list.map((node, index) => [nodes[index][0], node.id]))
  const edges = links.map(([from, to, text, type], index) =>
    createFlowEdge(map.get(from), map.get(to), { id: `e_${index + 1}`, text: text || '', type: type || 'polyline' })
  )
  return { version: FLOW_VERSION, nodes: list, edges }
}

const PURPLE = { style: { fill: '#eeeaff', stroke: '#5f54e8', color: '#2f2890' }, textStyle: { color: '#2f2890' } }
const BLUE = { style: { fill: '#eaf4ff', stroke: '#2581e8', color: '#164a86' }, textStyle: { color: '#164a86' } }
const YELLOW = { style: { fill: '#fff6df', stroke: '#d97706', color: '#7a4300' }, textStyle: { color: '#7a4300' } }
const GREEN = { style: { fill: '#e7f8f0', stroke: '#0e9d6d', color: '#086746' }, textStyle: { color: '#086746' } }
const RED = { style: { fill: '#fdecec', stroke: '#e5484d', color: '#9b1c20' }, textStyle: { color: '#9b1c20' } }
const GRAY = { style: { fill: '#f3f5f9', stroke: '#8b95a8', color: '#3d475c' }, textStyle: { color: '#3d475c' } }

export const FLOW_TEMPLATE_CATEGORIES = [
  { id: 'all', label: '推荐' },
  { id: 'flow', label: '流程图' },
  { id: 'rd', label: '研发制图' },
  { id: 'arch', label: '架构与协作' },
  { id: 'business', label: '业务流程' }
]

export const FLOW_TEMPLATES = [
  {
    id: 'basic',
    label: '基础流程',
    description: '开始 → 处理 → 结束',
    category: ['flow', 'business'],
    graph: () =>
      build(
        [
          ['start', 'start', 260, 54, '开始'],
          ['process', 'process', 260, 160, '处理步骤'],
          ['end', 'end', 260, 278, '结束']
        ],
        [
          ['start', 'process'],
          ['process', 'end']
        ]
      )
  },
  {
    id: 'approval',
    label: '审批流程',
    description: '提交申请 → 审批判断 → 通过 / 驳回',
    category: ['flow', 'business'],
    graph: () =>
      build(
        [
          ['start', 'start', 260, 50, '提交申请'],
          ['review', 'decision', 260, 162, '审批是否通过？'],
          ['pass', 'process', 100, 300, '执行并归档', GREEN],
          ['reject', 'process', 430, 300, '退回修改', RED],
          ['end', 'end', 100, 416, '结束']
        ],
        [
          ['start', 'review'],
          ['review', 'pass', '通过'],
          ['review', 'reject', '驳回'],
          ['reject', 'start', '重新提交'],
          ['pass', 'end']
        ]
      )
  },
  {
    id: 'order',
    label: '订单流程',
    description: '下单 → 支付 → 发货 → 收货',
    category: ['flow', 'business'],
    graph: () =>
      build(
        [
          ['start', 'start', 260, 46, '用户下单'],
          ['pay', 'decision', 260, 150, '是否支付成功？'],
          ['fail', 'process', 450, 280, '关闭订单', RED],
          ['ship', 'process', 110, 280, '仓库发货', BLUE],
          ['receive', 'process', 110, 382, '用户收货'],
          ['end', 'end', 110, 486, '完成']
        ],
        [
          ['start', 'pay'],
          ['pay', 'fail', '否'],
          ['pay', 'ship', '是'],
          ['ship', 'receive'],
          ['receive', 'end']
        ]
      )
  },
  {
    id: 'incident',
    label: '故障处理',
    description: '告警 → 排查 → 修复 → 复盘',
    category: ['flow', 'rd'],
    graph: () =>
      build(
        [
          ['alert', 'start', 260, 46, '监控告警'],
          ['triage', 'process', 260, 150, '定位故障范围'],
          ['fix', 'process', 260, 254, '执行修复'],
          ['check', 'decision', 260, 370, '是否恢复？'],
          ['rollback', 'process', 455, 300, '回滚版本', YELLOW],
          ['review', 'note', 90, 500, '复盘并补充监控'],
          ['end', 'end', 260, 512, '结束']
        ],
        [
          ['alert', 'triage'],
          ['triage', 'fix'],
          ['fix', 'check'],
          ['check', 'rollback', '否'],
          ['rollback', 'fix', '重试'],
          ['check', 'review', '是'],
          ['review', 'end']
        ]
      )
  },
  {
    id: 'api',
    label: '接口流程',
    description: '请求 → 鉴权 → 业务处理 → 返回',
    category: ['flow', 'rd'],
    graph: () =>
      build(
        [
          ['start', 'start', 260, 46, '接收请求'],
          ['auth', 'decision', 260, 150, '鉴权通过？'],
          ['deny', 'process', 455, 150, '返回 401', RED],
          ['service', 'process', 260, 276, '业务处理', BLUE],
          ['db', 'database', 260, 384, '读写数据库'],
          ['end', 'end', 260, 490, '返回结果']
        ],
        [
          ['start', 'auth'],
          ['auth', 'deny', '否'],
          ['auth', 'service', '是'],
          ['service', 'db'],
          ['db', 'end']
        ]
      )
  },
  {
    id: 'architecture',
    label: '系统架构图',
    description: '接入层 / 应用层 / 领域层 / 基建层',
    category: ['arch', 'rd'],
    graph: () =>
      build(
        [
          ['proxy', 'process', 360, 48, '接入层 · 反向代理', { width: 560, height: 44, ...BLUE }],
          ['gateway', 'process', 360, 116, '接入层 · 通用网关（鉴权 / 路由 / 限流）', { width: 560, height: 48, ...BLUE }],
          ['app1', 'process', 150, 212, '应用层 · Application 1', { width: 200, height: 48, ...YELLOW }],
          ['app2', 'process', 370, 212, '应用层 · Application 2', { width: 200, height: 48, ...YELLOW }],
          ['app3', 'process', 580, 212, '应用层 · Application 3', { width: 160, height: 48, ...YELLOW }],
          ['svc1', 'process', 150, 312, '领域层 · Service 1', { width: 200, height: 48, ...PURPLE }],
          ['svc2', 'process', 370, 312, '领域层 · Service 2', { width: 200, height: 48, ...PURPLE }],
          ['svc3', 'process', 580, 312, '领域层 · Service 3', { width: 160, height: 48, ...PURPLE }],
          ['infra1', 'process', 150, 414, '基建层 · 中台服务', { width: 200, height: 50, ...BLUE }],
          ['infra2', 'database', 430, 414, 'MySQL / Redis / MQ', { width: 300, height: 64, ...GRAY }]
        ],
        [
          ['proxy', 'gateway'],
          ['gateway', 'app1'],
          ['gateway', 'app2'],
          ['gateway', 'app3'],
          ['app1', 'svc1'],
          ['app2', 'svc2'],
          ['app3', 'svc3'],
          ['svc1', 'infra1'],
          ['svc2', 'infra1'],
          ['svc3', 'infra2'],
          ['svc1', 'infra2']
        ]
      )
  },
  {
    id: 'swimlane',
    label: '泳道流程',
    description: '产品 / 研发 / 测试 跨角色协作',
    category: ['arch', 'business'],
    graph: () =>
      build(
        [
          ['h1', 'note', 140, 44, '产品', { width: 150, height: 40, ...GRAY }],
          ['h2', 'note', 360, 44, '研发', { width: 150, height: 40, ...BLUE }],
          ['h3', 'note', 580, 44, '测试', { width: 150, height: 40, ...GREEN }],
          ['n1', 'start', 140, 140, '提出需求'],
          ['n2', 'process', 360, 140, '方案设计', BLUE],
          ['n3', 'process', 360, 250, '开发实现', BLUE],
          ['n4', 'process', 580, 250, '编写用例', GREEN],
          ['n5', 'decision', 360, 370, '提测通过？'],
          ['n6', 'process', 580, 480, '回归测试', GREEN],
          ['n7', 'end', 140, 480, '发布上线']
        ],
        [
          ['n1', 'n2'],
          ['n2', 'n3'],
          ['n3', 'n5'],
          ['n3', 'n4'],
          ['n5', 'n6', '否'],
          ['n5', 'n7', '是'],
          ['n6', 'n3', '缺陷']
        ]
      )
  },
  {
    id: 'sequence',
    label: '时序图',
    description: '用户 → 服务 → 数据库 的调用时序',
    category: ['rd'],
    graph: () =>
      build(
        [
          ['u', 'note', 120, 48, '用户', { width: 120, height: 42, ...GRAY }],
          ['s', 'note', 330, 48, '后端服务', { width: 140, height: 42, ...BLUE }],
          ['d', 'note', 550, 48, '数据库', { width: 120, height: 42, ...PURPLE }],
          ['u1', 'process', 120, 150, '① 发起请求'],
          ['s1', 'process', 330, 222, '② 校验参数', BLUE],
          ['d1', 'database', 550, 294, '③ 查询数据'],
          ['s2', 'process', 330, 376, '④ 组装响应', BLUE],
          ['u2', 'process', 120, 456, '⑤ 展示结果', GREEN]
        ],
        [
          ['u1', 's1'],
          ['s1', 'd1'],
          ['d1', 's2'],
          ['s2', 'u2']
        ]
      )
  },
  {
    id: 'state',
    label: '状态机图',
    description: '草稿 → 审核中 → 已发布 / 已驳回',
    category: ['rd'],
    graph: () =>
      build(
        [
          ['start', 'start', 80, 90, '创建'],
          ['draft', 'process', 250, 90, '草稿'],
          ['review', 'process', 440, 90, '审核中', YELLOW],
          ['published', 'end', 650, 90, '已发布', GREEN],
          ['rejected', 'process', 440, 250, '已驳回', RED],
          ['archived', 'process', 650, 250, '已归档', GRAY]
        ],
        [
          ['start', 'draft'],
          ['draft', 'review', '提交'],
          ['review', 'published', '通过'],
          ['review', 'rejected', '驳回'],
          ['rejected', 'draft', '修改'],
          ['published', 'archived', '下线']
        ]
      )
  },
  {
    id: 'er',
    label: 'ER 图',
    description: '用户 / 订单 / 商品 实体关系',
    category: ['rd'],
    graph: () =>
      build(
        [
          ['user', 'document', 140, 120, '用户\nid · name · phone', { width: 190, height: 76, ...BLUE }],
          ['order', 'document', 420, 120, '订单\nid · user_id · amount · status', { width: 210, height: 76, ...YELLOW }],
          ['item', 'document', 690, 120, '订单明细\nid · order_id · sku_id', { width: 190, height: 76, ...PURPLE }],
          ['sku', 'document', 690, 300, '商品\nid · title · price', { width: 190, height: 76, ...GREEN }]
        ],
        [
          ['user', 'order', '1 : N'],
          ['order', 'item', '1 : N'],
          ['sku', 'item', '1 : N']
        ]
      )
  },
  {
    id: 'dataflow',
    label: '数据流图',
    description: '采集 → 清洗 → 分析 → 存储 → 展示',
    category: ['rd', 'arch'],
    graph: () =>
      build(
        [
          ['collect', 'io', 100, 90, '数据采集'],
          ['clean', 'process', 300, 90, '清洗转换', BLUE],
          ['analyze', 'decision', 510, 90, '规则分析'],
          ['store', 'database', 510, 230, '数据仓库'],
          ['bi', 'process', 300, 350, '报表展示', GREEN],
          ['warn', 'note', 720, 230, '异常告警']
        ],
        [
          ['collect', 'clean'],
          ['clean', 'analyze'],
          ['analyze', 'store', '正常'],
          ['analyze', 'warn', '异常'],
          ['store', 'bi']
        ]
      )
  }
]

export function flowTemplateGraph(id) {
  const template = FLOW_TEMPLATES.find((item) => item.id === id) || FLOW_TEMPLATES[0]
  return template.graph()
}
