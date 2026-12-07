import { env } from '$env/dynamic/private'

type Employee = { id: string; email: string; role: string }

export function canApprove(role: string): boolean {
    return role === 'admin' || role === 'manager'
}

export async function gatewayRequest(path: string, body?: object): Promise<Response | null> {
    if (!env.AVATAR2_GATEWAY_URL || !env.AVATAR2_INTERNAL_TOKEN) return null
    try {
        return await fetch(env.AVATAR2_GATEWAY_URL.replace(/\/+$/, '') + path, {
            method: body === undefined ? 'GET' : 'POST',
            headers: { authorization: 'Bearer ' + env.AVATAR2_INTERNAL_TOKEN, 'content-type': 'application/json' },
            body: body === undefined ? undefined : JSON.stringify(body),
            signal: AbortSignal.timeout(3000),
        })
    } catch {
        return null
    }
}

function provisionedHandle(user: Employee): string | null {
    // Password signup is open. An email local-part alone cannot prove ownership
    // of the corresponding HR identity. Provisioning must authorize the immutable user ID.
    try {
        const accounts = JSON.parse(env.AVATAR2_AUTO_HR_ACCOUNTS || '{}')
        if (!accounts || !Object.hasOwn(accounts, user.id)) return null
        const grant = accounts[user.id]
        const username = user.email.split('@')[0].toLowerCase()
        const handle = grant === true
            ? (username === 'manager' && canApprove(user.role) ? 'admin' : username)
            : grant
        if (typeof handle !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,63}$/.test(handle)) return null
        if (handle === 'admin' && !canApprove(user.role)) return null
        return handle
    } catch {
        return null
    }
}

export async function ensureEmployee(user: Employee): Promise<boolean> {
    const body = { user_id: user.id }
    const current = await gatewayRequest('/internal/bindings/ensure', body)
    if (current?.ok) return true
    if (current?.status !== 403) return false
    const handle = provisionedHandle(user)
    if (!handle) return false
    const assignment = await gatewayRequest('/internal/hr-directory', { ...body, handle })
    if (!assignment?.ok) return false
    return (await gatewayRequest('/internal/bindings/ensure', body))?.ok === true
}

function record(value: unknown): Record<string, unknown> {
    return value && typeof value === 'object' ? value as Record<string, unknown> : {}
}

function safeEntry(entry: unknown): string | null {
    if (typeof entry !== 'string' || !/^\/(?!\/)[A-Za-z0-9/_-]+$/.test(entry)) return null
    return entry
}

export async function departmentCatalog(user: Employee) {
    const [catalog, binding] = await Promise.all([gatewayRequest('/internal/catalog'), ensureEmployee(user)])
    const tools = binding ? await gatewayRequest('/internal/tools/list', { user_id: user.id }) : null
    const catalogData = record(await catalog?.json().catch(() => null))
    const toolData = record(await tools?.json().catch(() => null))
    const available = new Set(Array.isArray(toolData.tools) ? toolData.tools.map((item) => record(item).name) : [])
    const plugins = Array.isArray(catalogData.plugins) ? catalogData.plugins.flatMap((entry) => {
        const { id, displayName, version, actions, skills, webEntry } = record(entry)
        if (typeof id !== 'string' || typeof displayName !== 'string' || typeof version !== 'string') return []
        const actionCount = Array.isArray(actions) ? actions.filter((action) => available.has(record(action).tool)).length : 0
        const visibleSkills = actionCount && Array.isArray(skills) ? skills.flatMap((entry) => {
            const { id, title, description } = record(entry)
            return typeof id === 'string' && typeof title === 'string' && typeof description === 'string'
                ? [{ id, title, description }] : []
        }) : []
        return [{ id, displayName, version, actionCount, skills: visibleSkills, webEntry: safeEntry(webEntry) }]
    }) : []
    return { plugins, available: catalog?.ok === true, employeeReady: binding, canApprove: canApprove(user.role) }
}
