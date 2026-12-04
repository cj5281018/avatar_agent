import { json } from '@sveltejs/kit'
import type { RequestHandler } from './$types.js'
import { readTraceMetricsWindow } from '$lib/server/db/trace'
import { summarizeTraceMetrics } from '$lib/server/trace/metrics'

export const GET: RequestHandler = async ({ locals, url }) => {
    const headers = { 'cache-control': 'no-store' }
    if (!locals.user) return json({ error: '请先登录' }, { status: 401, headers })

    const requested = Number(url.searchParams.get('days') ?? 7)
    const days = Number.isInteger(requested) && requested > 0 ? Math.min(90, requested) : 7
    const { runs, events } = await readTraceMetricsWindow(locals.user.id, days)
    return json({ days, ...summarizeTraceMetrics(runs, events) }, { headers })
}
