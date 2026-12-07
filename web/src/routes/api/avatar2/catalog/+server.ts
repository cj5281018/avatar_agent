import { json } from '@sveltejs/kit'
import { departmentCatalog } from '$lib/server/avatar2'
import type { RequestHandler } from './$types'

export const GET: RequestHandler = async ({ locals }) => {
    const headers = { 'cache-control': 'no-store' }
    if (!locals.user) return json({ error: '请先登录' }, { status: 401, headers })
    const { plugins } = await departmentCatalog(locals.user)
    return json({ plugins }, { headers })
}
