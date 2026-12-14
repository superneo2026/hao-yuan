export const TEMPLATES = [
  {
    id: 'meeting',
    label: '会议记录',
    desc: '议程、结论与待办一应俱全',
    accent: '#3370ff',
    tint: '#e1eaff',
    icon: 'users',
    content: `# 会议记录

::: callout 💡 blue
会议主题：填写主题
会议时间：填写时间
参会人：填写参会人
:::

## 议程

1. 议题一
2. 议题二

## 讨论要点

- 要点一
- 要点二

## 结论

- 结论一

## 待办事项

- [ ] 事项一 @负责人 截止时间
- [ ] 事项二
`
  },
  {
    id: 'todo',
    label: '待办清单',
    desc: '按优先级推进每一件事',
    accent: '#00b42a',
    tint: '#e3f9e9',
    icon: 'todo',
    content: `# 待办清单

::: callout 📌 green
目标：写下本周最重要的一件事
:::

## 今日重点

- [ ] 最重要的一件事
- [ ] 第二件事
- [ ] 第三件事

## 进行中

- [ ] 任务 A
- [ ] 任务 B

## 已完成

- [x] 已完成任务
`
  },
  {
    id: 'weekly',
    label: '工作周报',
    desc: '本周进展、问题与下周计划',
    accent: '#ff7d00',
    tint: '#fff4d6',
    icon: 'chart',
    content: `# 工作周报

## 本周工作内容

1. 重点工作一
2. 重点工作二

## 关键成果

- 成果一：说明价值与数据
- 成果二

## 遇到的问题

> 描述问题、影响范围与需要的支持。

## 下周计划

- [ ] 计划一
- [ ] 计划二
`
  },
  {
    id: 'project',
    label: '项目规划',
    desc: '目标、里程碑与风险',
    accent: '#722ed1',
    tint: '#efe6ff',
    icon: 'board',
    content: `# 项目规划

## 项目背景

描述项目要解决的问题。

## 项目目标

- 目标一
- 目标二

## 里程碑

| 阶段 | 交付物 | 负责人 | 截止时间 |
| --- | --- | --- | --- |
| 启动 | 项目章程 |  |  |
| 研发 | 首个可用版本 |  |  |
| 上线 | 正式发布 |  |  |

## 风险与应对

- 风险一：应对措施
- 风险二：应对措施
`
  },
  {
    id: 'prd',
    label: '产品需求',
    desc: '结构化的需求说明',
    accent: '#0fc6c2',
    tint: '#dcf7f6',
    icon: 'template',
    content: `# 产品需求文档

## 背景

## 目标

## 用户故事

作为用户，我希望……以便……

## 功能范围

- 功能一
- 功能二

## 验收标准

- [ ] 标准一
- [ ] 标准二
`
  },
  {
    id: 'retro',
    label: '复盘总结',
    desc: '做得好、待改进与行动项',
    accent: '#f53f3f',
    tint: '#fdecee',
    icon: 'history',
    content: `# 复盘总结

## 目标回顾

## 结果对比

| 指标 | 目标 | 实际 |
| --- | --- | --- |
|  |  |  |

## 做得好的

- 

## 待改进的

- 

## 行动项

- [ ] 行动一 @负责人
- [ ] 行动二 @负责人
`
  },
  {
    id: 'reading',
    label: '读书笔记',
    desc: '记录灵感与摘抄',
    accent: '#f5319d',
    tint: '#ffe4f0',
    icon: 'doc',
    content: `# 读书笔记

::: callout 📝 purple
书名：填写书名
作者：填写作者
:::

## 核心观点

- 观点一
- 观点二

## 摘抄

> 在这里粘贴打动你的段落。

## 我的思考

`
  },
  {
    id: 'decision',
    label: '决策记录',
    desc: '背景、方案与取舍',
    accent: '#646a73',
    tint: '#f2f3f5',
    icon: 'info',
    content: `# 决策记录

## 背景

## 备选方案

| 方案 | 优点 | 缺点 |
| --- | --- | --- |
| 方案 A |  |  |
| 方案 B |  |  |

## 最终决策

## 后续影响
`
  },
  {
    id: 'onboarding',
    label: '新人入职',
    desc: '团队入门手册',
    accent: '#3370ff',
    tint: '#e1eaff',
    icon: 'user',
    content: `# 新人入职指引

欢迎加入团队！这份文档帮助你快速上手。

## 第一天

- [ ] 领取账号
- [ ] 加入项目群

## 第一周

- [ ] 熟悉项目结构
- [ ] 阅读核心文档

## 常见问题

> 遇到问题时在这里补充。
`
  },
  {
    id: 'blank',
    label: '空白文档',
    desc: '从零开始撰写',
    accent: '#8f959e',
    tint: '#f2f3f5',
    icon: 'file',
    content: ''
  }
]

export function findTemplate(id) {
  return TEMPLATES.find((item) => item.id === id) || null
}
