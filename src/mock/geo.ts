import type { MockFeatureCollection } from '@/types'

export const boundaryGeoJson: MockFeatureCollection = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      properties: { name: '胶东半岛' },
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [117.8, 35.75],
            [122.8, 35.75],
            [122.8, 39.35],
            [117.8, 39.35],
            [117.8, 35.75],
          ],
        ],
      },
    },
  ],
}

export const faultsGeoJson: MockFeatureCollection = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      properties: { name: 'F1 断裂带' },
      geometry: {
        type: 'LineString',
        coordinates: [
          [118.2, 36.0],
          [119.1, 37.1],
          [120.0, 38.4],
        ],
      },
    },
    {
      type: 'Feature',
      properties: { name: 'F2 断裂带' },
      geometry: {
        type: 'LineString',
        coordinates: [
          [119.0, 35.85],
          [120.2, 37.0],
          [122.3, 38.8],
        ],
      },
    },
    {
      type: 'Feature',
      properties: { name: '北部断裂' },
      geometry: {
        type: 'LineString',
        coordinates: [
          [118.0, 38.6],
          [119.8, 37.9],
          [122.4, 37.5],
        ],
      },
    },
  ],
}

export const depositsGeoJson: MockFeatureCollection = {
  type: 'FeatureCollection',
  features: [
    { type: 'Feature', properties: { name: '招远金矿', grade: 4.2 }, geometry: { type: 'Point', coordinates: [120.38, 37.36] } },
    { type: 'Feature', properties: { name: '玲珑金矿', grade: 3.8 }, geometry: { type: 'Point', coordinates: [120.1, 37.22] } },
    { type: 'Feature', properties: { name: '三山岛金矿', grade: 2.6 }, geometry: { type: 'Point', coordinates: [120.72, 37.55] } },
    { type: 'Feature', properties: { name: '焦家金矿', grade: 3.3 }, geometry: { type: 'Point', coordinates: [120.45, 37.18] } },
    { type: 'Feature', properties: { name: '夏甸金矿', grade: 2.9 }, geometry: { type: 'Point', coordinates: [120.9, 37.03] } },
    { type: 'Feature', properties: { name: '大尹格庄金矿', grade: 2.2 }, geometry: { type: 'Point', coordinates: [120.6, 37.1] } },
  ],
}

export const predictionGeoJson: MockFeatureCollection = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      properties: { name: '高概率区 A', probability: 0.92 },
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [119.5, 36.4],
            [120.25, 36.45],
            [120.45, 37.05],
            [119.75, 37.2],
            [119.5, 36.4],
          ],
        ],
      },
    },
    {
      type: 'Feature',
      properties: { name: '高概率区 B', probability: 0.78 },
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [120.2, 37.15],
            [121.0, 37.3],
            [121.25, 37.9],
            [120.35, 38.0],
            [120.2, 37.15],
          ],
        ],
      },
    },
    {
      type: 'Feature',
      properties: { name: '中概率区 C', probability: 0.61 },
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [118.7, 37.25],
            [119.4, 37.35],
            [119.55, 38.1],
            [118.8, 38.0],
            [118.7, 37.25],
          ],
        ],
      },
    },
  ],
}
