import type { Workflow, WorkflowExecution, WorkflowNodeData } from '@/types'

export const mockWorkflows: Workflow[] = [
  {
    id: 'workflow_001',
    name: '断层缓冲与化探异常叠加分析',
    description: '提取断层 2km 范围内 Au > 100ppb 的区域并输出结果图层。',
    category: '空间分析',
    nodes: 7,
    updatedAt: '2026-08-13 10:24',
    creator: 'admin',
    status: '已发布',
    isTemplate: false,
    scenarioTags: ['通用空间分析', '找矿预测'],
  },
  {
    id: 'workflow_002',
    name: '胶东成矿预测综合评价',
    description: '融合地质、化探、地球物理与已知矿床开展成矿预测。',
    category: 'AI 分析',
    nodes: 12,
    updatedAt: '2026-08-12 16:02',
    creator: 'zhangwei',
    status: '已发布',
    isTemplate: true,
    scenarioTags: ['找矿预测', '综合评价'],
  },
  {
    id: 'workflow_003',
    name: '遥感蚀变信息提取',
    description: '从 Sentinel-2 影像中提取羟基蚀变与铁染异常。',
    category: '遥感分析',
    nodes: 5,
    updatedAt: '2026-08-11 09:32',
    creator: 'wangjun',
    status: '草稿',
    isTemplate: false,
    scenarioTags: ['遥感分析', '区域调查'],
  },
  {
    id: 'workflow_004',
    name: '矿区地形坡度统计',
    description: '基于 DEM 计算坡度并按行政区输出统计表。',
    category: '地形分析',
    nodes: 6,
    updatedAt: '2026-08-09 14:20',
    creator: 'liuyang',
    status: '运行中',
    isTemplate: false,
    scenarioTags: ['地形分析', '地质灾害风险评估'],
  },
]

export const mockExecutions: WorkflowExecution[] = [
  { id: 'exec-001', workflowId: 'workflow_001', status: '运行中', startedAt: '2026-08-13 10:28:13', duration: '02:16' },
  { id: 'exec-002', workflowId: 'workflow_002', status: '成功', startedAt: '2026-08-12 16:05:02', duration: '08:42' },
  { id: 'exec-003', workflowId: 'workflow_001', status: '成功', startedAt: '2026-08-11 11:20:42', duration: '05:18' },
]

export const mockWorkflowNodes: WorkflowNodeData[] = [
  {
    tool: 'project-layer',
    label: '断层线（F1/F2）',
    category: '数据输入',
    description: '读取当前项目中的断层图层。',
    params: { layer: 'fault-f1' },
  },
  {
    tool: 'project-layer',
    label: 'Au 地球化学点',
    category: '数据输入',
    description: '读取 Au 地球化学点数据。',
    params: { layer: 'geochemistry' },
  },
  {
    tool: 'buffer',
    label: '缓冲区分析（2 km）',
    category: '空间分析',
    description: '对断层线生成 2km 缓冲区。',
    params: { distance: 2000, unit: 'm' },
  },
  {
    tool: 'filter',
    label: '属性筛选（Au > 100 ppb）',
    category: '属性分析',
    description: '筛选 Au 含量大于 100ppb 的点。',
    params: { expression: 'Au > 100' },
  },
  {
    tool: 'intersection',
    label: '空间叠加（点在缓冲区内）',
    category: '空间分析',
    description: '筛选缓冲区内的化探点。',
    params: { mode: 'intersection' },
  },
  { tool: 'output', label: '结果图层与统计报表', category: '输出', description: '输出结果图层和统计 CSV。', params: { format: 'GeoJSON' } },
]
