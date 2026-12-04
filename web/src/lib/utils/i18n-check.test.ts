import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'

const src = fileURLToPath(new URL('../../', import.meta.url))
const routeGroups = ['(app)', '(admin)', '(public)']
const coreComponents = [
    'project-chat-input', 'ai-answer', 'ai-response', 'thinking-indicator', 'tool-calls-group',
    'tool-message', 'theme-picker', 'upload-chip', 'search-results/search-result-item',
    'sidebar-user-menu', 'user-input', 'chat-history-search', 'department-action-card', 'action-card',
    'filesystem-connector-form', 'filesystem-connector-setup', 'filesystem-connector-setup-dialog',
    'web-connector-form', 'web-connector-setup', 'web-connector-setup-dialog', 'mcp-tab-content',
    'sources/source-sync-health', 'sources/source-sync-interval-card', 'sources/sync-run-history',
]
const statusPages = ['pending', 'suspended', 'oauth/done']
const legacy = [
    'Skill Library', 'Give your work a home', 'Organization Integrations', 'Available Integrations',
    'LLM Providers', 'Embedding Providers', 'User Management', 'Welcome back', 'Sign in to your',
    'Document Conversion',
]

function svelteFiles(dir: string): string[] {
    return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
        const path = join(dir, entry.name)
        return entry.isDirectory() ? svelteFiles(path) : entry.name.endsWith('.svelte') ? [path] : []
    })
}

function template(source: string): string {
    return source
        .replace(/<!--[\s\S]*?-->/g, '')
        .replace(/<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi, '')
}

function blockErrors(source: string): string[] {
    const stack: { kind: string; offset: number }[] = []
    const errors: string[] = []
    for (const match of source.matchAll(/\{([#/])(if|each|snippet|await|key)\b/g)) {
        const [, marker, kind] = match
        if (marker === '#') stack.push({ kind, offset: match.index })
        else if (stack.at(-1)?.kind === kind) stack.pop()
        else errors.push('unexpected ' + kind + ' closing block at ' + match.index)
    }
    return errors.concat(stack.map(({ kind, offset }) => 'unclosed ' + kind + ' block at ' + offset))
}

function visibleText(source: string): string {
    // Drop non-visible attributes. Keep static accessibility text and inline expressions.
    return source.replace(/<\/?[A-Za-z](?:[^<>"']|"[^"]*"|'[^']*')*>/g, (tag) => {
        const labels = [...tag.matchAll(/\b(?:aria-label|alt|title|placeholder)=(["'])(.*?)\1/gs)]
        return ' ' + labels.map((match) => match[2]).join(' ') + ' '
    })
}

const files = [
    ...routeGroups.flatMap((group) => svelteFiles(join(src, 'routes', group))),
    ...statusPages.map((page) => join(src, 'routes', page, '+page.svelte')),
    ...coreComponents.map((name) => join(src, 'lib', 'components', name + '.svelte')),
]
const templates = files.map((file) => ({
    file: relative(src, file),
    source: template(readFileSync(file, 'utf8')),
}))

test('recognizes nested blocks and reports missing or mismatched closes', () => {
    assert.deepEqual(blockErrors('{#if x}{#await p then y}{#each y as item}{#snippet a()}{/snippet}{/each}{/await}{/if}'), [])
    assert.match(blockErrors('{#if x}{#each values as value}{/if}').join(' '), /unexpected if.*unclosed each/)
    assert.deepEqual(blockErrors(template('<script>const ignored = "{#if"</script><!-- {#each -->')), [])
})

test('route and core component template control blocks are balanced', () => {
    const errors = templates.flatMap(({ file, source }) => blockErrors(source).map((error) => file + ': ' + error))
    assert.deepEqual(errors, [])
})

test('templates never expose the upstream Omni brand', () => {
    assert.doesNotMatch(visibleText('<img class="omni-logo-light" alt="Avatar">'), /\bOmni\b/i)
    assert.match(visibleText('<img alt="Omni">'), /\bOmni\b/i)
    assert.deepEqual(templates.filter(({ source }) => /\bOmni\b/i.test(visibleText(source))).map(({ file }) => file), [])
})

test('localized templates do not contain the upstream English headings', () => {
    const hits = templates.flatMap(({ file, source }) => {
        const text = visibleText(source).replace(/\s+/g, ' ').toLowerCase()
        return legacy.filter((phrase) => text.includes(phrase.toLowerCase())).map((phrase) => file + ': ' + phrase)
    })
    assert.deepEqual(hits, [])
})
