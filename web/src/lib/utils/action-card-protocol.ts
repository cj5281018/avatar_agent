export const OPERATION_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_-]{1,79}$/

function validOperation(value: unknown): value is string {
    return typeof value === 'string' && OPERATION_ID_PATTERN.test(value)
}

export function extractCardOperationId(toolResultText: string): string | undefined {
    try {
        const payload: unknown = JSON.parse(toolResultText)
        if (!payload || typeof payload !== 'object') return
        const item = payload as Record<string, unknown>
        const card = item.uiCard
        if (card && typeof card === 'object' && 'operationId' in card && validOperation(card.operationId)) {
            return card.operationId
        }
        if (item.type === 'leave_preview' && validOperation(item.operationId)) return item.operationId
    } catch {
        // Non-card tool results may be plain text.
    }
}

const TONES = {
    green: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300',
    indigo: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300',
    amber: 'bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-300',
    neutral: 'bg-muted text-muted-foreground',
    red: 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300',
}

const STATUSES = new Map<string, [string, keyof typeof TONES]>([
    ['approved', ['已批准', 'green']],
    ['submitted', ['已提交', 'indigo']],
    ['pending', ['待处理', 'amber']],
    ['confirmed', ['已确认', 'indigo']],
    ['expired', ['已过期', 'neutral']],
    ['rejected', ['已驳回', 'red']],
    ['cancelled', ['已取消', 'neutral']],
    ['prepared', ['已起草', 'amber']],
])

export function formatBusinessStatus(status: string | null | undefined) {
    const [label, tone] = STATUSES.get(status ?? '') ?? [status ? '状态未知' : '—', 'neutral']
    return { label, tone, className: TONES[tone] }
}
