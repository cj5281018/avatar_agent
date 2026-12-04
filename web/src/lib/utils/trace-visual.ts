const PHASES = {
    model: { label: '模型', color: 'bg-indigo-400/75 dark:bg-indigo-400/80', badge: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-200' },
    retrieval: { label: '检索', color: 'bg-sky-400/75 dark:bg-sky-400/80', badge: 'bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-200' },
    skill: { label: 'Skill', color: 'bg-violet-400/75 dark:bg-violet-400/80', badge: 'bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-200' },
    discovery: { label: '发现', color: 'bg-amber-400/75 dark:bg-amber-400/80', badge: 'bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200' },
    action: { label: '部门动作', color: 'bg-emerald-400/75 dark:bg-emerald-400/80', badge: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-200' },
    error: { label: '失败', color: 'bg-rose-400/75 dark:bg-rose-400/80', badge: 'bg-rose-100 text-rose-800 dark:bg-rose-500/15 dark:text-rose-200' },
}

export type TracePhase = keyof typeof PHASES

type WaterfallItem = {
    spanId: string
    kind: string
    phase?: TracePhase
    status?: string
    startedAt?: string | null
    endedAt?: string | null
    durationMs?: number | null
}

function number(value: unknown): number | null {
    return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null
}

function timestamp(value?: string | null): number | null {
    if (!value) return null
    const time = Date.parse(value)
    return Number.isFinite(time) ? time : null
}

function phase(value: string): TracePhase {
    return Object.hasOwn(PHASES, value) ? value as TracePhase : 'action'
}

export function computeWaterfallBars(
    items: WaterfallItem[],
    totalDurationMs: number | null | undefined,
    startedAt?: string | null,
) {
    const intervals = items.map((item) => {
        const start = timestamp(item.startedAt)
        const end = timestamp(item.endedAt)
        const duration = number(item.durationMs) ?? (start !== null && end !== null ? Math.max(0, end - start) : 0)
        return { item, start: start ?? (end === null ? null : end - duration), duration }
    })
    const earliest = intervals.reduce((min, entry) => entry.start === null ? min : Math.min(min, entry.start), Infinity)
    const origin = timestamp(startedAt) ?? (Number.isFinite(earliest) ? earliest : 0)
    const observed = intervals.reduce((max, entry) => Math.max(max, (entry.start ?? origin) - origin + entry.duration), 0)
    const total = Math.max(1, number(totalDurationMs) || observed)
    const clamp = (percent: number) => Math.min(100, Math.max(0, percent))
    const minimum = 1.5

    return intervals.map(({ item, start, duration }) => {
        const offset = (start ?? origin) - origin
        const left = Math.min(100 - minimum, clamp(100 * offset / total))
        const right = clamp(100 * (offset + duration) / total)
        const width = Math.min(100 - left, Math.max(minimum, right - left))
        const stage = phase(item.phase ?? item.kind)
        return {
            spanId: item.spanId,
            left,
            width,
            phase: item.status === 'error' ? 'error' as const : stage,
            label: PHASES[stage].label,
            className: PHASES[item.status === 'error' ? 'error' : stage].color,
            badgeClass: PHASES[stage].badge,
        }
    })
}

export function formatTraceDuration(value: number | null | undefined): string {
    const ms = number(value)
    return ms === null ? '—' : ms < 1000 ? Math.round(ms) + ' ms' : (ms / 1000).toFixed(1) + ' s'
}

export function formatTraceTokens(value: number | null | undefined): string {
    const tokens = number(value)
    return tokens === null ? '—' : new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 0 }).format(tokens)
}

type TraceSummaryEvent = { type: string; payload: Record<string, unknown> }

export function extractRunSummary(events: TraceSummaryEvent[]) {
    let end: Record<string, unknown> = {}
    for (const event of events) {
        if (event.type === 'run.finished') end = event.payload
    }
    return {
        durationMs: number(end.durationMs),
        firstTextMs: number(end.firstTextMs),
        totalInputTokens: number(end.totalInputTokens),
        totalOutputTokens: number(end.totalOutputTokens),
        modelDurationMs: number(end.modelDurationMs),
    }
}

export function runStatusBadge(status: string) {
    switch (status) {
        case 'completed': return PHASES.action.badge
        case 'failed': return PHASES.error.badge
        case 'running': return PHASES.model.badge
        case 'stale':
        case 'interrupted': return PHASES.discovery.badge
        default: return 'bg-muted text-muted-foreground'
    }
}


type SessionRun = { chatId: string; chatTitle: string | null; startedAt: string }

export function groupRunsBySession<T extends SessionRun>(runs: readonly T[]) {
    const groups = new Map<string, T[]>()
    const date = (run: T) => Date.parse(run.startedAt) || 0
    for (const run of runs) {
        const group = groups.get(run.chatId)
        if (group) group.push(run)
        else groups.set(run.chatId, [run])
    }
    return Array.from(groups, ([chatId, items]) => {
        items.sort((a, b) => date(b) - date(a))
        return {
            chatId,
            title: items.find((run) => run.chatTitle?.trim())?.chatTitle?.trim() || '未命名会话',
            latest: items[0],
            runs: items,
        }
    }).sort((a, b) => date(b.latest) - date(a.latest))
}
