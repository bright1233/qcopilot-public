import type { ReportTask, ReportTemplate } from '@/types'

export const mockReportTemplates: ReportTemplate[] = [
  {
    id: 'template-001',
    name: '区域地质调查报告模板',
    type: '区域调查',
    chapters: 12,
    updatedAt: '2026-08-10',
    creator: 'admin',
    status: '已发布',
    color: '#4f8df7',
  },
  {
    id: 'template-002',
    name: '矿产资源量报告模板',
    type: '资源评估',
    chapters: 9,
    updatedAt: '2026-08-08',
    creator: 'zhangwei',
    status: '已发布',
    color: '#42d392',
  },
  {
    id: 'template-003',
    name: '地质灾害评估报告模板',
    type: '工程地质',
    chapters: 8,
    updatedAt: '2026-08-05',
    creator: 'liuyang',
    status: '草稿',
    color: '#f3a847',
  },
]

export const mockReportTasks: ReportTask[] = [
  {
    id: 'RPT-20260813-001',
    name: '胶东半岛区域地质调查报告（2026年）',
    template: '区域地质调查报告模板',
    status: '进行中',
    progress: 68,
    createdAt: '2026-08-13 09:15:32',
    project: '胶东金矿找矿预测项目',
  },
  {
    id: 'RPT-20260810-004',
    name: '胶东金矿找矿预测阶段报告',
    template: '矿产资源量报告模板',
    status: '已完成',
    progress: 100,
    createdAt: '2026-08-10 16:22:10',
    project: '胶东金矿找矿预测项目',
  },
]
