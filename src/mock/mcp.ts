import type { McpCallRecord, McpPermission, McpServer } from '@/types'

export const mockMcpServers: McpServer[] = [
  {
    id: 'qgis-mcp-server',
    name: 'QGIS MCP Server',
    icon: 'Q',
    connectionType: 'Streamable HTTP',
    address: 'http://mcp-server-1.example.com/mcp',
    status: '在线',
    tools: 24,
    resources: 8,
    updatedAt: '2026-08-13 10:24:18',
    description: '提供 QGIS 核心 GIS 能力的 MCP 服务，包括图层管理、空间分析、几何处理等能力。',
    toolsList: [
      { id: 'get-layers', name: 'get_layers', description: '获取当前项目中的所有图层列表', type: '查询', enabled: true, risk: '低' },
      {
        id: 'get-layer-info',
        name: 'get_layer_info',
        description: '获取指定图层的详细信息（字段、坐标系、范围等）',
        type: '查询',
        enabled: true,
        risk: '低',
      },
      { id: 'buffer', name: 'buffer', description: '对输入要素执行缓冲区分析', type: '分析', enabled: true, risk: '中' },
      { id: 'clip', name: 'clip', description: '使用裁剪图层裁剪输入要素', type: '分析', enabled: true, risk: '中' },
      { id: 'intersection', name: 'intersection', description: '计算两个图层的空间相交结果', type: '分析', enabled: true, risk: '中' },
      { id: 'delete-layer', name: 'delete_layer', description: '删除当前项目中的指定图层', type: '写入', enabled: false, risk: '高' },
    ],
  },
  {
    id: 'postgres-mcp',
    name: 'PostgreSQL MCP',
    icon: 'P',
    connectionType: 'SSE',
    address: 'http://mcp-server-2.example.com/mcp',
    status: '在线',
    tools: 18,
    resources: 12,
    updatedAt: '2026-08-12 17:48:02',
    description: '提供地矿数据仓库查询、统计和数据字典能力。',
    toolsList: [],
  },
  {
    id: 'file-mcp',
    name: 'File System MCP',
    icon: 'F',
    connectionType: 'stdio',
    address: 'local://qcopilot-files',
    status: '在线',
    tools: 9,
    resources: 5,
    updatedAt: '2026-08-11 09:18:22',
    description: '提供项目文件读写、预览和导出能力。',
    toolsList: [],
  },
  {
    id: 'geology-mcp',
    name: 'Geology Tools MCP',
    icon: 'G',
    connectionType: 'Streamable HTTP',
    address: 'http://mcp-server-3.example.com/mcp',
    status: '在线',
    tools: 32,
    resources: 10,
    updatedAt: '2026-08-10 15:33:08',
    description: '地质专业分析工具集，包括矿床预测与地球化学处理。',
    toolsList: [],
  },
]

export const mockMcpPermissions: McpPermission[] = [
  { id: 'perm-001', subject: '地质分析师', subjectType: '角色', scope: 'QGIS MCP 全部工具', actions: ['查询', '分析'], enabled: true },
  { id: 'perm-002', subject: 'admin', subjectType: '用户', scope: '全部 MCP Server', actions: ['查询', '分析', '写入'], enabled: true },
  { id: 'perm-003', subject: '普通用户', subjectType: '角色', scope: 'QGIS MCP 查询工具', actions: ['查询'], enabled: true },
]

export const mockMcpCalls: McpCallRecord[] = [
  { id: 'call-001', tool: 'get_layers', caller: 'admin', status: '成功', calledAt: '2026-08-13 10:26:12', duration: '0.42s' },
  { id: 'call-002', tool: 'buffer', caller: 'admin', status: '运行中', calledAt: '2026-08-13 10:25:48', duration: '12.4s' },
  { id: 'call-003', tool: 'intersection', caller: 'zhangwei', status: '成功', calledAt: '2026-08-12 16:22:08', duration: '3.18s' },
  { id: 'call-004', tool: 'delete_layer', caller: 'liuyang', status: '失败', calledAt: '2026-08-12 14:08:42', duration: '0.08s' },
]
