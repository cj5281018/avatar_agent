import { error } from '@sveltejs/kit'
import { departmentCatalog } from '$lib/server/avatar2'
import type { PageServerLoad } from './$types'

export const load: PageServerLoad = async ({ locals, setHeaders }) => {
    if (!locals.user) error(401, '请先登录')
    setHeaders({ 'cache-control': 'no-store' })
    return departmentCatalog(locals.user)
}
