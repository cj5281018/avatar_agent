import { env } from '$env/dynamic/private'
import { json } from '@sveltejs/kit'
import type { RequestHandler } from './$types'

type CatalogPlugin = {
    id: string
    displayName: string
    version: string
    actionCount: number
    skills: { id: string; title: string; description: string }[]
}

function record(value: unknown): Record<string, unknown> {
    return value && typeof value === 'object' ? value as Record<string, unknown> : {}
}

function summarize(value: unknown): CatalogPlugin[] {
    const { plugins } = record(value)
    if (!Array.isArray(plugins)) return []
    return plugins.flatMap((entry): CatalogPlugin[] => {
        const { id, displayName, version, actions, skills } = record(entry)
        if (typeof id !== 'string' || typeof displayName !== 'string' || typeof version !== 'string') return []
        return [{
            id, displayName, version,
            actionCount: Array.isArray(actions) ? actions.length : 0,
            skills: Array.isArray(skills) ? skills.flatMap((entry) => {
                const { id, title, description } = record(entry)
                return typeof id === 'string' && typeof title === 'string' && typeof description === 'string'
                    ? [{ id, title, description }] : []
            }) : [],
        }]
    })
}

export const GET: RequestHandler = async ({ locals, fetch }) => {
    const headers = { 'cache-control': 'no-store' }
    if (!locals.user) return json({ error: '请先登录' }, { status: 401, headers })

    let plugins: CatalogPlugin[] = []
    if (env.AVATAR2_GATEWAY_URL && env.AVATAR2_INTERNAL_TOKEN) {
        try {
            const endpoint = env.AVATAR2_GATEWAY_URL.replace(/\/+$/, '')
            const response = await fetch(endpoint + '/internal/catalog', {
                headers: { authorization: 'Bearer ' + env.AVATAR2_INTERNAL_TOKEN },
                signal: AbortSignal.timeout(2500),
            })
            if (response.ok) plugins = summarize(await response.json())
        } catch {
            // The composer is usable while the catalog service is unavailable.
        }
    }
    return json({ plugins }, { headers })
}
