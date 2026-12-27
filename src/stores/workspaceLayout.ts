import { defineStore } from 'pinia'

export type WorkspacePanelId = 'resources' | 'workflow' | 'copilot'
export type WorkspacePanelMode = 'normal' | 'minimized' | 'maximized' | 'closed'
export type WorkspaceDockZone = 'float' | 'left' | 'right' | 'top' | 'bottom'

export interface WorkspaceDockIntent {
  zone: Exclude<WorkspaceDockZone, 'float'>
  kind: 'edge' | 'split' | 'tab'
  targetId?: WorkspacePanelId
  label: string
}

export interface WorkspacePanelState {
  id: WorkspacePanelId
  x: number
  y: number
  width: number
  height: number
  zIndex: number
  mode: WorkspacePanelMode
  docked: boolean
  dockZone: WorkspaceDockZone
}

type DockSizeZone = Exclude<WorkspaceDockZone, 'float'>
type ActiveDockPanels = Record<DockSizeZone, WorkspacePanelId | null>
type DockSizes = Record<DockSizeZone, number>

const defaults: Record<WorkspacePanelId, WorkspacePanelState> = {
  resources: { id: 'resources', x: 12, y: 12, width: 280, height: 720, zIndex: 10, mode: 'normal', docked: true, dockZone: 'left' },
  workflow: { id: 'workflow', x: 80, y: 24, width: 720, height: 620, zIndex: 12, mode: 'closed', docked: false, dockZone: 'float' },
  copilot: { id: 'copilot', x: 1450, y: 12, width: 380, height: 720, zIndex: 11, mode: 'normal', docked: true, dockZone: 'right' },
}

const defaultActiveDockPanels: ActiveDockPanels = { left: 'resources', right: 'copilot', top: null, bottom: null }
const defaultDockSizes: DockSizes = { left: 280, right: 380, top: 240, bottom: 240 }
const storageKey = (userId: string, projectId: string): string =>
  `qcopilot.workspace.layout.v4:${userId || 'anonymous'}:${projectId || 'none'}`
const legacyStorageKey = (userId: string, projectId: string): string =>
  `qcopilot.workspace.layout.v2:${userId || 'anonymous'}:${projectId || 'none'}`
const dockZones: DockSizeZone[] = ['left', 'right', 'top', 'bottom']

const isDockZone = (value: unknown): value is WorkspaceDockZone => value === 'float' || dockZones.includes(value as DockSizeZone)
const isMode = (value: unknown): value is WorkspacePanelMode =>
  value === 'normal' || value === 'minimized' || value === 'maximized' || value === 'closed'

export const useWorkspaceLayoutStore = defineStore('workspaceLayout', {
  state: () => ({
    projectId: '',
    userId: '',
    panels: structuredClone(defaults) as Record<WorkspacePanelId, WorkspacePanelState>,
    activePanelId: 'copilot' as WorkspacePanelId,
    activeDockPanels: structuredClone(defaultActiveDockPanels) as ActiveDockPanels,
    dockSizes: structuredClone(defaultDockSizes) as DockSizes,
    workflowFocusPreviousRightSize: null as number | null,
  }),
  getters: {
    dockedPanels: (state): Record<DockSizeZone, WorkspacePanelId[]> =>
      Object.fromEntries(
        dockZones.map((zone) => [
          zone,
          (Object.values(state.panels) as WorkspacePanelState[])
            .filter(
              (panel) =>
                panel.docked &&
                panel.dockZone === zone &&
                panel.mode !== 'closed' &&
                panel.mode !== 'minimized' &&
                panel.mode !== 'maximized',
            )
            .sort((a, b) => a.zIndex - b.zIndex)
            .map((panel) => panel.id),
        ]),
      ) as Record<DockSizeZone, WorkspacePanelId[]>,
    floatingPanels: (state): WorkspacePanelId[] =>
      (Object.values(state.panels) as WorkspacePanelState[])
        .filter((panel) => (!panel.docked || panel.mode === 'maximized') && panel.mode !== 'closed' && panel.mode !== 'minimized')
        .sort((a, b) => a.zIndex - b.zIndex)
        .map((panel) => panel.id),
  },
  actions: {
    load(projectId: string, userId = ''): void {
      this.projectId = projectId
      this.userId = userId
      this.workflowFocusPreviousRightSize = null
      this.panels = structuredClone(defaults)
      this.activeDockPanels = structuredClone(defaultActiveDockPanels)
      this.dockSizes = structuredClone(defaultDockSizes)
      let saved: Record<string, unknown> = {}
      let migrated = false
      try {
        const currentRaw = localStorage.getItem(storageKey(userId, projectId))
        const legacyRaw = localStorage.getItem(legacyStorageKey(userId, projectId))
        const raw = currentRaw ?? legacyRaw
        saved = raw ? (JSON.parse(raw) as Record<string, unknown>) : {}
        migrated = Boolean(!currentRaw && legacyRaw)
        if (currentRaw && saved.version !== 4) {
          saved = {}
          migrated = true
        }
        if (legacyRaw && !currentRaw) saved = {}
      } catch {
        // A broken preference must never prevent the project workspace from loading.
      }
      const savedPanels = (saved.panels && typeof saved.panels === 'object' ? saved.panels : saved) as Record<
        string,
        Partial<WorkspacePanelState>
      >
      for (const id of Object.keys(defaults) as WorkspacePanelId[]) {
        const savedPanel = savedPanels[id] ?? {}
        this.panels[id] = {
          ...defaults[id],
          ...savedPanel,
          id,
          mode: isMode(savedPanel.mode) ? savedPanel.mode : defaults[id].mode,
          docked: typeof savedPanel.docked === 'boolean' ? savedPanel.docked : defaults[id].docked,
          dockZone: isDockZone(savedPanel.dockZone) ? savedPanel.dockZone : defaults[id].dockZone,
        }
      }
      if (saved.activeDockPanels && typeof saved.activeDockPanels === 'object') {
        for (const zone of dockZones) {
          const value = (saved.activeDockPanels as Partial<ActiveDockPanels>)[zone]
          if (value === null || value === undefined || Object.keys(defaults).includes(value))
            this.activeDockPanels[zone] = value as WorkspacePanelId | null
        }
      }
      if (saved.dockSizes && typeof saved.dockSizes === 'object') {
        for (const zone of dockZones) {
          const value = Number((saved.dockSizes as Partial<DockSizes>)[zone])
          if (Number.isFinite(value)) this.dockSizes[zone] = value
        }
      }
      this.normalize(window.innerWidth, window.innerHeight)
      if (migrated) this.persist()
    },
    normalize(viewportWidth: number, viewportHeight: number): void {
      for (const panel of Object.values(this.panels)) {
        panel.width = Math.max(240, Math.min(panel.width, Math.max(240, viewportWidth - 24)))
        panel.height = Math.max(220, Math.min(panel.height, Math.max(220, viewportHeight - 24)))
        if (panel.id === 'workflow') {
          panel.width = Math.max(420, Math.min(panel.width, Math.max(420, Math.round(viewportWidth * 0.78))))
          panel.height = Math.max(360, Math.min(panel.height, Math.max(360, Math.round(viewportHeight * 0.84))))
        }
        if (!panel.docked || panel.mode === 'maximized') {
          panel.x = Math.max(4, Math.min(panel.x, Math.max(4, viewportWidth - panel.width - 4)))
          panel.y = Math.max(4, Math.min(panel.y, Math.max(4, viewportHeight - panel.height - 4)))
        }
      }
      this.dockSizes.left = Math.max(240, Math.min(this.dockSizes.left, Math.max(240, viewportWidth - 680)))
      this.dockSizes.right = Math.max(320, Math.min(this.dockSizes.right, Math.max(320, viewportWidth - 680)))
      this.dockSizes.top = Math.max(180, Math.min(this.dockSizes.top, Math.max(180, viewportHeight - 300)))
      this.dockSizes.bottom = Math.max(180, Math.min(this.dockSizes.bottom, Math.max(180, viewportHeight - 300)))
    },
    setPanel(panel: Partial<WorkspacePanelState> & { id: WorkspacePanelId }): void {
      this.panels[panel.id] = { ...this.panels[panel.id], ...panel }
      this.bringToFront(panel.id)
      this.persist()
    },
    open(panelId: WorkspacePanelId): void {
      if (
        panelId === 'workflow' &&
        this.workflowFocusPreviousRightSize === null &&
        this.panels.copilot.docked &&
        this.panels.copilot.dockZone === 'right' &&
        this.dockSizes.right > 340
      ) {
        this.workflowFocusPreviousRightSize = this.dockSizes.right
        this.dockSizes.right = 340
      }
      this.panels[panelId].mode = 'normal'
      this.activePanelId = panelId
      this.bringToFront(panelId)
      this.persist()
    },
    close(panelId: WorkspacePanelId): void {
      this.panels[panelId].mode = 'closed'
      if (panelId === 'workflow') this.restoreWorkflowFocusWidth()
      this.persist()
    },
    minimize(panelId: WorkspacePanelId): void {
      this.panels[panelId].mode = 'minimized'
      if (panelId === 'workflow') this.restoreWorkflowFocusWidth()
      this.persist()
    },
    maximize(panelId: WorkspacePanelId): void {
      this.panels[panelId].mode = this.panels[panelId].mode === 'maximized' ? 'normal' : 'maximized'
      this.activePanelId = panelId
      this.bringToFront(panelId)
      this.persist()
    },
    dock(panelId: WorkspacePanelId, zone: DockSizeZone, targetId?: WorkspacePanelId): void {
      const panel = this.panels[panelId]
      panel.docked = true
      panel.dockZone = zone
      panel.mode = 'normal'
      this.activeDockPanels[zone] = panelId
      this.activePanelId = panelId
      this.bringToFront(panelId)
      if (targetId && targetId !== panelId) this.activeDockPanels[zone] = panelId
      this.persist()
    },
    undock(panelId: WorkspacePanelId, rect?: Partial<Pick<WorkspacePanelState, 'x' | 'y' | 'width' | 'height'>>): void {
      const panel = this.panels[panelId]
      if (rect) Object.assign(panel, rect)
      panel.docked = false
      panel.dockZone = 'float'
      panel.mode = 'normal'
      this.activePanelId = panelId
      this.bringToFront(panelId)
      this.normalize(window.innerWidth, window.innerHeight)
      this.persist()
    },
    setActiveDockPanel(zone: DockSizeZone, panelId: WorkspacePanelId): void {
      this.activeDockPanels[zone] = panelId
      this.activePanelId = panelId
      this.persist()
    },
    setDockSize(zone: DockSizeZone, size: number): void {
      if (zone === 'right' && this.workflowFocusPreviousRightSize !== null) this.workflowFocusPreviousRightSize = null
      this.dockSizes[zone] = Math.max(zone === 'left' ? 240 : zone === 'right' ? 320 : 180, size)
      this.persist()
    },
    restoreWorkflowFocusWidth(): void {
      if (this.workflowFocusPreviousRightSize === null) return
      this.dockSizes.right = this.workflowFocusPreviousRightSize
      this.workflowFocusPreviousRightSize = null
      this.normalize(window.innerWidth, window.innerHeight)
      this.persist()
    },
    bringToFront(panelId: WorkspacePanelId): void {
      const max = Math.max(...Object.values(this.panels).map((panel) => panel.zIndex))
      this.panels[panelId].zIndex = max + 1
      this.activePanelId = panelId
    },
    reset(): void {
      this.panels = structuredClone(defaults)
      this.activeDockPanels = structuredClone(defaultActiveDockPanels)
      this.dockSizes = structuredClone(defaultDockSizes)
      this.workflowFocusPreviousRightSize = null
      this.normalize(window.innerWidth, window.innerHeight)
      this.persist()
    },
    persist(): void {
      try {
        localStorage.setItem(
          storageKey(this.userId, this.projectId),
          JSON.stringify({ version: 4, panels: this.panels, activeDockPanels: this.activeDockPanels, dockSizes: this.dockSizes }),
        )
      } catch {
        // Layout persistence is optional.
      }
    },
  },
})
