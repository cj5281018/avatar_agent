import assert from 'node:assert/strict'
import test from 'node:test'
import {
    isValidLoginIdentifier, loginCandidates, normalizeLoginIdentifier, registrationEmail,
} from './login-identifier.ts'

test('normalizes short usernames and looks up the stored value first', () => {
    assert.equal(normalizeLoginIdentifier('  BoB  '), 'bob')
    assert.deepEqual(loginCandidates('  BoB  '), ['bob', 'bob@example.test'])
    assert.deepEqual(loginCandidates('Manager'), ['manager', 'manager@example.test'])
    assert.equal(registrationEmail(' Team.Bob_19-ops '), 'team.bob_19-ops@example.test')
})

test('admin is an alias only for login', () => {
    assert.deepEqual(loginCandidates(' ADMIN '), ['admin', 'manager@example.test'])
    assert.equal(registrationEmail('ADMIN'), 'admin@example.test')
    assert.deepEqual(loginCandidates('admin@example.test'), ['admin@example.test'])
})

test('full email keeps its address and uses a single lookup', () => {
    const email = ' team+tag@Company.Example '
    assert.deepEqual(loginCandidates(email), ['team+tag@company.example'])
    assert.equal(registrationEmail(email), 'team+tag@company.example')
})

test('rejects invalid identifiers and username lengths', () => {
    for (const value of ['', 'a', 'a'.repeat(65), '-bob', 'bo b', 'bo/b', '中文', 'bob@', 'bob@@a.test', 'x@localhost']) {
        assert.equal(isValidLoginIdentifier(value), false, value)
        assert.deepEqual(loginCandidates(value), [])
        assert.equal(registrationEmail(value), null)
    }
    assert.equal(isValidLoginIdentifier('a'.repeat(64)), true)
})

