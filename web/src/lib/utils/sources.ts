import { SourceType } from '$lib/types'
import { formatDateTime, type TimeZoneInput } from '$lib/utils/datetime'

export function isSyncDisabledConfig(config: unknown): boolean {
    return (
        typeof config === 'object' &&
        config !== null &&
        !Array.isArray(config) &&
        (config as Record<string, unknown>).sync_enabled === false
    )
}

export function isSyncDisabledSource(source: { config: unknown }): boolean {
    return isSyncDisabledConfig(source.config)
}

export function formatDate(date: Date | null, timeZone?: TimeZoneInput) {
    if (!date) return '暂无记录'
    return formatDateTime(date, timeZone)
}

export function formatSyncRunDate(value: Date | string | null, timeZone?: TimeZoneInput) {
    return value ? formatDateTime(value, timeZone) : '-'
}

export function formatSyncRunDuration(
    startedAt: Date | string | null,
    completedAt: Date | string | null,
) {
    if (!startedAt || !completedAt) return '-'
    const ms = new Date(completedAt).getTime() - new Date(startedAt).getTime()
    if (!Number.isFinite(ms) || ms < 0) return '-'
    const seconds = Math.round(ms / 1000)
    if (seconds < 60) return `${seconds} 秒`
    const minutes = Math.floor(seconds / 60)
    const remainingSeconds = seconds % 60
    return `${minutes} 分 ${remainingSeconds} 秒`
}

const sourceNouns: Record<string, string> = {
    [SourceType.GOOGLE_DRIVE]: '文档',
    [SourceType.GMAIL]: '主题串',
    [SourceType.GOOGLE_CHAT]: '会话',
    [SourceType.SLACK]: '主题串',
    [SourceType.CONFLUENCE]: '页面',
    [SourceType.JIRA]: '议题',
    [SourceType.HUBSPOT]: '记录',
    [SourceType.SALESFORCE]: '记录',
    [SourceType.FIREFLIES]: '转录稿',
    [SourceType.IMAP]: '邮件',
    [SourceType.ONE_DRIVE]: '文件',
    [SourceType.OUTLOOK]: '邮件',
    [SourceType.OUTLOOK_CALENDAR]: '日程',
    [SourceType.SHARE_POINT]: '文档',
    [SourceType.WEB]: '页面',
    [SourceType.LINEAR]: '工作项',
    [SourceType.LOCAL_FILES]: '文件',
    [SourceType.CLICKUP]: '任务',
    [SourceType.NOTION]: '页面',
    [SourceType.GITHUB]: '文档',
    [SourceType.PAPERLESS_NGX]: '文档',
    [SourceType.NEXTCLOUD]: '文件',
    [SourceType.GOOGLE_ADS]: '记录',
    [SourceType.ZENDESK]: '工单',
}

export function getSourceNoun(sourceType: SourceType): string {
    return sourceNouns[sourceType] ?? '文档'
}

export function getStatusColor(isActive: boolean) {
    return isActive
        ? 'bg-green-100 text-green-800 dark:bg-green-900/20 dark:text-green-400'
        : 'bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-300'
}

export function getSyncRunStatusColor(status: string) {
    switch (status.toLowerCase()) {
        case 'completed':
            return 'bg-green-100 text-green-800 dark:bg-green-900/20 dark:text-green-400'
        case 'failed':
            return 'bg-red-100 text-red-800 dark:bg-red-900/20 dark:text-red-400'
        case 'running':
            return 'bg-blue-100 text-blue-800 dark:bg-blue-900/20 dark:text-blue-400'
        case 'cancelled':
            return 'bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-300'
        default:
            return 'bg-muted text-muted-foreground'
    }
}

export function getSyncRunStatusLabel(status: string) {
    switch (status.toLowerCase()) {
        case 'pending': return '排队中'
        case 'running': return '同步中'
        case 'completed': return '已完成'
        case 'failed': return '失败'
        case 'cancelled': return '已取消'
        default: return '状态未知'
    }
}

export function getSyncTypeLabel(type: string) {
    if (type === 'full') return '全量'
    if (type === 'incremental') return '增量'
    return '未知类型'
}
