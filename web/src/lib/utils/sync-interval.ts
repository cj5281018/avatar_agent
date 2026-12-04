export const MIN_SYNC_INTERVAL_SECONDS = 60
export const MAX_SYNC_INTERVAL_SECONDS = 365 * 24 * 60 * 60

export type SyncIntervalUnit = 'minutes' | 'hours' | 'days'

export const SYNC_INTERVAL_UNIT_SECONDS: Record<SyncIntervalUnit, number> = {
    minutes: 60,
    hours: 60 * 60,
    days: 24 * 60 * 60,
}

export const SYNC_INTERVAL_PRESETS = [
    { value: '1800', seconds: 30 * 60, label: '每 30 分钟' },
    { value: '3600', seconds: 60 * 60, label: '每小时' },
    { value: '21600', seconds: 6 * 60 * 60, label: '每 6 小时' },
    { value: '43200', seconds: 12 * 60 * 60, label: '每 12 小时' },
    { value: '86400', seconds: 24 * 60 * 60, label: '每天' },
    { value: '604800', seconds: 7 * 24 * 60 * 60, label: '每周' },
] as const


export function isValidSyncIntervalSeconds(seconds: unknown): seconds is number {
    return (
        typeof seconds === 'number' &&
        Number.isInteger(seconds) &&
        seconds >= MIN_SYNC_INTERVAL_SECONDS &&
        seconds <= MAX_SYNC_INTERVAL_SECONDS
    )
}

export function formatSyncInterval(seconds: number | null | undefined): string {
    if (!seconds || seconds <= 0) {
        return '未配置'
    }

    const preset = SYNC_INTERVAL_PRESETS.find((option) => option.seconds === seconds)
    if (preset) {
        return preset.label
    }

    const weekSeconds = 7 * SYNC_INTERVAL_UNIT_SECONDS.days
    if (seconds % weekSeconds === 0) {
        const weeks = seconds / weekSeconds
        return `每 ${weeks} 周`
    }

    if (seconds % SYNC_INTERVAL_UNIT_SECONDS.days === 0) {
        const days = seconds / SYNC_INTERVAL_UNIT_SECONDS.days
        return `每 ${days} 天`
    }

    if (seconds % SYNC_INTERVAL_UNIT_SECONDS.hours === 0) {
        const hours = seconds / SYNC_INTERVAL_UNIT_SECONDS.hours
        return `每 ${hours} 小时`
    }

    if (seconds % SYNC_INTERVAL_UNIT_SECONDS.minutes === 0) {
        const minutes = seconds / SYNC_INTERVAL_UNIT_SECONDS.minutes
        return `每 ${minutes} 分钟`
    }

    return `每 ${seconds} 秒`
}

export function deriveCustomSyncInterval(seconds: number | null | undefined): {
    value: number
    unit: SyncIntervalUnit
} {
    if (!seconds || seconds <= 0) {
        return { value: 1, unit: 'hours' }
    }

    if (seconds % SYNC_INTERVAL_UNIT_SECONDS.days === 0) {
        return { value: seconds / SYNC_INTERVAL_UNIT_SECONDS.days, unit: 'days' }
    }

    if (seconds % SYNC_INTERVAL_UNIT_SECONDS.hours === 0) {
        return { value: seconds / SYNC_INTERVAL_UNIT_SECONDS.hours, unit: 'hours' }
    }

    return {
        value: Math.max(1, Math.round(seconds / SYNC_INTERVAL_UNIT_SECONDS.minutes)),
        unit: 'minutes',
    }
}
