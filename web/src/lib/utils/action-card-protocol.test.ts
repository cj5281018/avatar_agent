import test from 'node:test'
import assert from 'node:assert/strict'
import { extractCardOperationId, formatBusinessStatus } from './action-card-protocol.ts'

test('reads a generic card before the legacy operation', () => {
    assert.equal(extractCardOperationId(JSON.stringify({
        type: 'leave_preview', operationId: 'lop_old', uiCard: { operationId: 'note_1-abc' },
    })), 'note_1-abc')
})

test('falls back only to validated legacy previews', () => {
    assert.equal(extractCardOperationId('{"type":"leave_preview","operationId":"lop_42"}'), 'lop_42')
    assert.equal(extractCardOperationId('{"type":"leave_preview","operationId":"lop_42","uiCard":{"operationId":"/bad"}}'), 'lop_42')
    assert.equal(extractCardOperationId('{"operationId":"other_42"}'), undefined)
})

test('rejects malformed payloads and unsafe path segments', () => {
    for (const input of ['null', '[]', 'broken', 'true']) assert.equal(extractCardOperationId(input), undefined)
    for (const operationId of ['/path', '-oops', 'a', 'a b', 'a\n', 'a'.repeat(81)]) {
        assert.equal(extractCardOperationId(JSON.stringify({ uiCard: { operationId } })), undefined)
    }
    const max = 'a'.repeat(80)
    assert.equal(extractCardOperationId(JSON.stringify({ uiCard: { operationId: max } })), max)
})

test('uses Chinese labels and badge colors for known statuses', () => {
    const expected = {
        approved: ['已批准', 'green'], submitted: ['已提交', 'indigo'], pending: ['待处理', 'amber'],
        confirmed: ['已确认', 'indigo'], expired: ['已过期', 'neutral'], rejected: ['已驳回', 'red'],
        cancelled: ['已取消', 'neutral'], prepared: ['已起草', 'amber'],
    }
    for (const [status, [label, tone]] of Object.entries(expected)) {
        const result = formatBusinessStatus(status)
        assert.equal(result.label, label)
        assert.equal(result.tone, tone)
        assert.ok(result.className)
    }
    assert.equal(formatBusinessStatus('constructor').label, '状态未知')
    assert.equal(formatBusinessStatus(null).label, '—')
})
