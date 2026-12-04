import test from 'node:test'
import assert from 'node:assert/strict'
import { summarizeTraceMetrics } from './metrics.ts'
import type { MetricsEvent } from './metrics.ts'

const event = (runId: string, spanId: string, type: string, payload: Record<string, unknown>): MetricsEvent =>
    ({ runId, spanId, type, payload })

test('empty inputs return zero counters and no latency observations', () => {
    const result = summarizeTraceMetrics([], [])
    assert.equal(result.totalRuns, 0)
    assert.equal(result.completionRate, 0)
    assert.equal(result.toolSuccessRate, 0)
    assert.equal(result.totalInputTokens, 0)
    assert.deepEqual(result.firstTextMs, { count: 0, p50: null, p95: null })
})

test('nearest-rank percentiles ignore missing TTFT', () => {
    const runs = Array.from({ length: 20 }, (_, i) => ({ runId: String(i), status: 'completed' }))
    const events = runs.map(({ runId }, i) => event(runId, runId, 'run.finished', {
        durationMs: (i + 1) * 100, firstTextMs: i === 0 ? null : i,
    }))
    const metrics = summarizeTraceMetrics(runs, events)
    assert.deepEqual(metrics.durationMs, { count: 20, p50: 1000, p95: 1900 })
    assert.deepEqual(metrics.firstTextMs, { count: 19, p50: 10, p95: 19 })
})

test('tool metrics count spans once, classify phases and expose stable failure codes', () => {
    const result = summarizeTraceMetrics([{ runId: 'a', status: 'completed' }, { runId: 'b', status: 'failed' }], [
        event('a', '1', 'tool.started', { kind: 'action' }),
        event('a', '1', 'tool.completed', { kind: 'ui_card', status: 'ok', operationId: 'note_a', durationMs: 5 }),
        event('a', '2', 'tool.completed', { toolKind: 'skill', status: 'ok', durationMs: 8 }),
        event('b', '1', 'tool.failed', { kind: 'discovery', reasonCode: 'unknown_department', durationMs: 3 }),
        event('b', '2', 'tool.started', { kind: 'retrieval' }),
        event('other', '1', 'tool.completed', { status: 'ok', operationId: 'foreign' }),
    ])
    assert.equal(result.toolCalls, 4)
    assert.equal(result.toolSuccessRate, 0.5)
    assert.equal(result.draftCount, 1)
    assert.equal(result.completionRate, 0.5)
    assert.equal(result.failedRuns, 1)
    assert.deepEqual(result.toolFailuresByReason, { unknown_department: 1 })
    assert.equal(result.toolDurationMsByKind.action.p50, 5)
    assert.equal(result.toolDurationMsByKind.skill.p50, 8)
    assert.equal(result.toolDurationMsByKind.discovery.p50, 3)
})

test('run totals take precedence over old model-span fallback', () => {
    const result = summarizeTraceMetrics([{ runId: 'a', status: 'completed' }, { runId: 'b', status: 'failed' }], [
        event('a', 'model-a', 'model.completed', { inputTokens: 100, outputTokens: 4, durationMs: 90 }),
        event('a', 'a', 'run.finished', { totalInputTokens: 101, totalOutputTokens: 6, modelDurationMs: 95 }),
        event('b', 'model-b', 'model.failed', { inputTokens: 50, outputTokens: 1, durationMs: 27 }),
    ])
    assert.equal(result.totalInputTokens, 151)
    assert.equal(result.totalOutputTokens, 7)
    assert.equal(result.modelDurationMs, 122)
    assert.deepEqual(result.modelDuration, { count: 2, p50: 27, p95: 95 })
})
