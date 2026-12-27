import type { Project } from '@/types'

export const mockProjects: Project[] = [
  {
    id: 'project_001',
    name: '胶东金矿找矿预测项目',
    type: '找矿预测',
    description: '整合地质、地球化学、地球物理与遥感数据，开展胶东地区金矿成矿预测。',
    status: '进行中',
    updatedAt: '2026-08-13 16:28',
    memberCount: 8,
    color: '#2f80ed',
  },
  {
    id: 'project_002',
    name: '小秦岭金矿预测项目',
    type: '区域调查',
    description: '面向小秦岭区域的矿产资源潜力评价与靶区优选。',
    status: '进行中',
    updatedAt: '2026-08-12 10:15',
    memberCount: 5,
    color: '#34c38f',
  },
  {
    id: 'project_003',
    name: '西秦岭区域矿产调查',
    type: '资源调查',
    description: '西秦岭区域多源空间数据管理与矿产资源综合调查。',
    status: '已完成',
    updatedAt: '2026-08-08 14:42',
    memberCount: 12,
    color: '#9b51e0',
  },
  {
    id: 'project_004',
    name: '某矿山边坡稳定性分析',
    type: '工程分析',
    description: '基于地形、岩性与监测数据的矿山边坡稳定性分析示范项目。',
    status: '草稿',
    updatedAt: '2026-08-04 09:20',
    memberCount: 3,
    color: '#f2994a',
  },
]
