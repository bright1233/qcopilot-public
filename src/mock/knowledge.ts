import type { KnowledgeBase, KnowledgeDocument, KnowledgePipelineStep, RetrievalResult } from '@/types'

export const mockKnowledgeBases: KnowledgeBase[] = [
  {
    id: 'kb_7f8e2b9a',
    name: '胶东金矿地质资料知识库',
    description: '胶东地区金矿成矿规律、勘查报告、研究论文等知识集合',
    documents: 128,
    chunks: 18746,
    embeddingModel: 'text-embedding-3-large',
    updatedAt: '2026-08-12 10:24:31',
    status: '已发布',
    storage: '12.45 GB',
  },
  {
    id: 'kb_2e91c431',
    name: '区域地质背景库',
    description: '山东及周边区域地质背景与基础地质资料',
    documents: 86,
    chunks: 10241,
    embeddingModel: 'text-embedding-3-large',
    updatedAt: '2026-08-10 15:18:02',
    status: '已发布',
    storage: '8.20 GB',
  },
  {
    id: 'kb_52d8a002',
    name: '找矿方法与案例库',
    description: '地质找矿方法、典型矿床案例和勘查技术规范',
    documents: 54,
    chunks: 7620,
    embeddingModel: 'text-embedding-3-large',
    updatedAt: '2026-08-08 09:42:16',
    status: '构建中',
    storage: '5.62 GB',
  },
]

export const mockKnowledgeDocuments: KnowledgeDocument[] = [
  { id: 'doc-001', name: '胶东地区金矿成矿规律研究.pdf', type: 'PDF', status: '已索引', pages: '312', uploadedAt: '2026-08-12 09:12:33' },
  {
    id: 'doc-002',
    name: '招远金矿床地质特征及成因分析.docx',
    type: 'DOCX',
    status: '已索引',
    pages: '86',
    uploadedAt: '2026-08-11 16:45:21',
  },
  {
    id: 'doc-003',
    name: '山东省区域地质调查报告（胶东地区）.pdf',
    type: 'PDF',
    status: '已索引',
    pages: '542',
    uploadedAt: '2026-08-11 10:31:12',
  },
  { id: 'doc-004', name: '焦家金矿详查报告.pdf', type: 'PDF', status: '已索引', pages: '201', uploadedAt: '2026-08-10 14:22:05' },
  { id: 'doc-005', name: '胶东金矿地球化学数据集.xlsx', type: 'XLSX', status: '处理中', pages: '—', uploadedAt: '2026-08-12 10:22:14' },
  { id: 'doc-006', name: '三山岛金矿勘探报告.pdf', type: 'PDF', status: '解析失败', pages: '—', uploadedAt: '2026-08-09 18:19:42' },
]

export const mockPipelineSteps: KnowledgePipelineStep[] = [
  { id: 'parse', label: '文档解析', description: '解析 PDF、DOCX、XLSX 文档', status: 'completed', count: '128', success: 128, failure: 0 },
  { id: 'clean', label: '文本清洗', description: '移除噪声并标准化文本', status: 'completed', count: '128', success: 128, failure: 0 },
  {
    id: 'structure',
    label: '结构识别',
    description: '识别标题、页码与表格结构',
    status: 'completed',
    count: '128',
    success: 128,
    failure: 0,
  },
  {
    id: 'chunk',
    label: 'Chunk',
    description: '按标题与滑动窗口进行分块',
    status: 'completed',
    count: '18,746',
    success: 18746,
    failure: 0,
  },
  {
    id: 'metadata',
    label: '地矿元数据提取',
    description: '提取矿种、区域、构造与年代',
    status: 'running',
    count: '18,746',
    success: 17480,
    failure: 36,
  },
  { id: 'embedding', label: 'Embedding', description: '生成向量表示', status: 'pending', count: '—', success: 0, failure: 0 },
  { id: 'index', label: '索引', description: '写入向量与关键词索引', status: 'pending', count: '—', success: 0, failure: 0 },
]

export const mockRetrievalResults: RetrievalResult[] = [
  {
    id: 'retrieval-001',
    title: '胶东地区金矿成矿规律研究',
    snippet: '胶东金矿床主要受区域性断裂和次级构造控制，构造交汇与岩体接触带是重要的成矿有利部位。',
    score: 0.94,
    page: 'P.12-18',
    metadata: { 区域: '胶东', 矿种: '金', 类型: '研究报告' },
  },
  {
    id: 'retrieval-002',
    title: '山东省区域地质调查报告（胶东地区）',
    snippet: '胶东地区广泛发育玲珑花岗岩和郭家岭花岗闪长岩，岩浆热液活动为金矿化提供重要物质与热动力条件。',
    score: 0.88,
    page: 'P.45-52',
    metadata: { 区域: '山东', 地质时代: '中生代', 类型: '地质报告' },
  },
  {
    id: 'retrieval-003',
    title: '胶东金矿地球化学数据集',
    snippet: 'Au、Ag、As、Sb 等元素组合异常在已知矿床外围具有明显指示意义，可用于靶区优选。',
    score: 0.82,
    page: 'P.33-40',
    metadata: { 区域: '胶东', 矿种: '金', 类型: '数据集' },
  },
]
