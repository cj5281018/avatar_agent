export type MetricsRun = { runId: string; status: string }
export type MetricsEvent = {
    runId: string
    spanId: string
    type: string
    payload: Record<string, unknown>
}

function number(value: unknown): number | undefined {
    return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : undefined
}

/** Nearest-rank percentile. Missing observations do not count as zero. */
function distribution(samples: number[]) {
    samples.sort((a, b) => a - b)
    const rank = (percentile: number) => samples[Math.ceil(samples.length * percentile) - 1] ?? null
    return { count: samples.length, p50: rank(0.5), p95: rank(0.95) }
}

export function summarizeTraceMetrics(runs: MetricsRun[], events: MetricsEvent[]) {
    const relevant = new Set(runs.map((run) => run.runId))
    const finished = new Map<string, Record<string, unknown>>()
    const model = new Map<string, { input: number; output: number; duration: number }>()
    const tools = new Map<string, { result?: MetricsEvent; start?: MetricsEvent }>()
    const reasons = new Map<string, number>()
    const durations: Record<string, number[]> = { retrieval: [], skill: [], discovery: [], action: [] }

    for (const event of events) {
        if (!relevant.has(event.runId)) continue
        const { payload, type, runId, spanId } = event
        if (type === 'run.finished') {
            finished.set(runId, payload)
        } else if (type === 'model.completed' || type === 'model.failed') {
            const totals = model.get(runId) ?? { input: 0, output: 0, duration: 0 }
            totals.input += number(payload.inputTokens) ?? 0
            totals.output += number(payload.outputTokens) ?? 0
            totals.duration += number(payload.durationMs) ?? 0
            model.set(runId, totals)
        } else if (type === 'tool.started' || type === 'tool.completed' || type === 'tool.failed') {
            const key = JSON.stringify([runId, spanId])
            const tool = tools.get(key) ?? {}
            if (type === 'tool.started') tool.start = event
            else tool.result = event
            tools.set(key, tool)
        }
    }

    let successfulTools = 0
    let draftCount = 0
    for (const { start, result } of tools.values()) {
        if (!result) continue
        const { payload } = result
        const kind = payload.toolKind ?? start?.payload.kind ?? payload.kind
        const duration = number(payload.durationMs)
        const phase = typeof kind === 'string' && Object.hasOwn(durations, kind) ? kind : 'action'
        if (duration !== undefined) durations[phase].push(duration)
        if (result.type === 'tool.completed' && payload.status === 'ok') {
            successfulTools++
            if (typeof payload.operationId === 'string' && payload.operationId) draftCount++
        }
        if (result.type === 'tool.failed' && typeof payload.reasonCode === 'string') {
            reasons.set(payload.reasonCode, (reasons.get(payload.reasonCode) ?? 0) + 1)
        }
    }

    const turnDurations: number[] = []
    const firstText: number[] = []
    const modelDurations: number[] = []
    let totalInputTokens = 0
    let totalOutputTokens = 0
    let modelDurationMs = 0
    for (const { runId } of runs) {
        const summary = finished.get(runId) ?? {}
        const fallback = model.get(runId)
        const elapsed = number(summary.durationMs)
        const first = number(summary.firstTextMs)
        const duration = number(summary.modelDurationMs) ?? fallback?.duration
        if (elapsed !== undefined) turnDurations.push(elapsed)
        if (first !== undefined) firstText.push(first)
        if (duration !== undefined) modelDurations.push(duration)
        totalInputTokens += number(summary.totalInputTokens) ?? fallback?.input ?? 0
        totalOutputTokens += number(summary.totalOutputTokens) ?? fallback?.output ?? 0
        modelDurationMs += duration ?? 0
    }

    return {
        totalRuns: runs.length,
        completionRate: runs.length ? runs.filter((run) => run.status === 'completed').length / runs.length : 0,
        failedRuns: runs.filter((run) => run.status === 'failed').length,
        toolCalls: tools.size,
        toolSuccessRate: tools.size ? successfulTools / tools.size : 0,
        draftCount,
        totalInputTokens,
        totalOutputTokens,
        modelDurationMs,
        durationMs: distribution(turnDurations),
        firstTextMs: distribution(firstText),
        modelDuration: distribution(modelDurations),
        toolDurationMsByKind: Object.fromEntries(
            Object.entries(durations).map(([kind, values]) => [kind, distribution(values)]),
        ),
        toolFailuresByReason: Object.fromEntries(reasons),
    }
}
