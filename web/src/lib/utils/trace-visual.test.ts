import test from 'node:test'
import assert from 'node:assert/strict'
import { groupRunsBySession, computeWaterfallBars, extractRunSummary, formatTraceDuration, formatTraceTokens } from './trace-visual.ts'

const stamp = (ms: number) => new Date(ms).toISOString()

test('uses the run start as the common origin for overlapping steps', () => {
    const [model, retrieval] = computeWaterfallBars([
        { spanId: 'm', kind: 'model', startedAt: stamp(1100), durationMs: 400 },
        { spanId: 'r', kind: 'retrieval', startedAt: stamp(1300), endedAt: stamp(1550) },
    ], 1000, stamp(1000))
    assert.deepEqual([model.left, model.width, model.label], [10, 40, '模型'])
    assert.deepEqual([retrieval.left, retrieval.width, retrieval.label], [30, 25, '检索'])
})

test('handles zero duration, missing timestamps and clipped spans', () => {
    const items = [
        { spanId: 'a', kind: 'action', startedAt: stamp(0), durationMs: 2000 },
        { spanId: 'b', kind: 'tool', phase: 'skill' as const, startedAt: stamp(2200), status: 'error' },
        { spanId: 'c', kind: 'discovery', startedAt: 'invalid', durationMs: 0 },
        { spanId: 'd', kind: 'retrieval', endedAt: stamp(1250), durationMs: 100 },
    ]
    const [cover, outside, missing, inferred] = computeWaterfallBars(items, 1000, stamp(1000))
    assert.deepEqual([cover.left, cover.width], [0, 100])
    assert.deepEqual([outside.left, outside.width, outside.label, outside.phase], [98.5, 1.5, 'Skill', 'error'])
    assert.deepEqual([missing.left, missing.width, missing.label], [0, 1.5, '发现'])
    assert.deepEqual([inferred.left, inferred.width], [15, 10])
    assert.equal(computeWaterfallBars([items[2]], 0)[0].width, 1.5)
    assert.deepEqual(computeWaterfallBars([], 0), [])
})

test('formats milliseconds, seconds, tokens and missing values', () => {
    assert.equal(formatTraceDuration(250), '250 ms')
    assert.equal(formatTraceDuration(1000), '1.0 s')
    assert.equal(formatTraceDuration(2540), '2.5 s')
    assert.equal(formatTraceDuration(NaN), '—')
    assert.equal(formatTraceTokens(0), '0')
    assert.equal(formatTraceTokens(12600), '12,600')
    assert.equal(formatTraceTokens(null), '—')
})

test('extracts only measured values from the last terminal summary', () => {
    assert.deepEqual(extractRunSummary([
        { type: 'model.completed', payload: { firstTextMs: 25 } },
        { type: 'run.finished', payload: { firstTextMs: 50 } },
        { type: 'run.finished', payload: {
            durationMs: 1000, firstTextMs: 100, totalInputTokens: 120, totalOutputTokens: 0, modelDurationMs: 500,
        } },
    ]), {
        durationMs: 1000, firstTextMs: 100, totalInputTokens: 120, totalOutputTokens: 0, modelDurationMs: 500,
    })
    assert.equal(extractRunSummary([]).firstTextMs, null)
})


test('groups by session and sorts sessions and runs by recent activity', () => {
    const runs = [
        { chatId: 'a', chatTitle: '会话 A', startedAt: stamp(100) },
        { chatId: 'b', chatTitle: ' ', startedAt: stamp(200) },
        { chatId: 'a', chatTitle: null, startedAt: stamp(500) },
    ]
    const [first, second] = groupRunsBySession(runs)
    assert.equal(first.chatId, 'a')
    assert.equal(first.title, '会话 A')
    assert.deepEqual(first.runs.map(run => run.startedAt), [stamp(500), stamp(100)])
    assert.equal(second.title, '未命名会话')
    assert.deepEqual(groupRunsBySession([]), [])
})
