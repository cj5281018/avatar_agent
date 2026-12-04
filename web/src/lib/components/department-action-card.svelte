<script lang="ts">
    import { openHr } from '$lib/hr-entry'
    import { formatBusinessStatus } from '$lib/utils/action-card-protocol'
    import ActionCard from './action-card.svelte'

    type Descriptor = {
        title: string
        label: string
        department: string
        departmentName?: string
        rows: { label: string; value: string }[]
        buttons: { id: string; label: string; disabled?: boolean }[]
        note?: string
        status?: string
    }

    let { chatId, operationId }: { chatId: string; operationId: string } = $props()
    let descriptor = $state<Descriptor | null>(null)
    let status = $state<string | null>(null)
    let busy = $state(false)
    let message = $state('')
    let controller: AbortController | undefined

    function errorMessage(payload: unknown, fallback: string): string {
        if (!payload || typeof payload !== 'object') return fallback
        const item = payload as Record<string, unknown>
        if (typeof item.detail === 'string') return item.detail
        if (typeof item.message === 'string') return item.message
        if (item.detail && typeof item.detail === 'object' && 'message' in item.detail &&
            typeof item.detail.message === 'string') return item.detail.message
        return fallback
    }

    async function loadDescriptor(signal: AbortSignal) {
        const response = await fetch('/api/action/' + encodeURIComponent(chatId) + '/' + encodeURIComponent(operationId), { signal })
        const body = await response.json()
        if (!response.ok) throw new Error(errorMessage(body, '暂时无法读取动作卡'))
        if (!signal.aborted) descriptor = body as Descriptor
    }

    async function refresh() {
        const signal = controller?.signal
        if (!signal || busy) return
        busy = true
        message = ''
        try {
            await loadDescriptor(signal)
        } catch (error) {
            if (!signal.aborted) message = error instanceof Error ? error.message : '暂时无法读取动作卡'
        } finally {
            if (!signal.aborted) busy = false
        }
    }

    $effect(() => {
        const next = new AbortController()
        controller = next
        descriptor = null
        status = null
        busy = false
        // Defer reading the busy flag so it is not an effect dependency.
        const currentChat = chatId
        const currentOperation = operationId
        queueMicrotask(() => {
            if (!next.signal.aborted && currentChat === chatId && currentOperation === operationId) void refresh()
        })
        return () => next.abort()
    })

    async function handle(id: string) {
        const signal = controller?.signal
        if (!signal || busy) return
        busy = true
        message = ''
        let succeeded = false
        try {
            if (id === 'open_hr') {
                await openHr('me', { chatId, operationId })
                return
            }
            if (id !== 'status' && id !== 'confirm') return
            const response = await fetch('/api/avatar2', {
                method: 'POST',
                headers: { 'content-type': 'application/json' },
                body: JSON.stringify({ action: id, chatId, operationId }),
                signal,
            })
            const data = await response.json()
            if (!response.ok) throw new Error(errorMessage(data, '操作失败'))
            if (signal.aborted) return
            succeeded = true
            status = typeof data.hrStatus === 'string' ? data.hrStatus
                : typeof data.status === 'string' ? data.status : null
            if (id === 'confirm') {
                descriptor = descriptor && {
                    ...descriptor, buttons: descriptor.buttons.filter((button) => button.id !== 'confirm'),
                }
            }
            message = id === 'confirm' ? '操作已确认' : '办理状态已更新'
            await loadDescriptor(signal)
        } catch (error) {
            if (!signal.aborted) message = succeeded ? '操作已完成，卡片详情暂未刷新'
                : error instanceof Error ? error.message : '部门服务暂时不可用'
        } finally {
            if (!signal.aborted) busy = false
        }
    }

    const state = $derived(status ?? descriptor?.status ?? descriptor?.rows.find((row) => row.label === '状态')?.value)
    const rows = $derived(descriptor?.rows.map((row) => {
        if (row.label !== '状态') return row
        const { label } = formatBusinessStatus(row.value)
        return { ...row, value: label === '状态未知' ? row.value : label }
    }) ?? [])
</script>

{#if descriptor}
    <ActionCard
        title={descriptor.title}
        label={descriptor.label}
        departmentName={descriptor.departmentName ?? descriptor.department}
        status={state}
        badge={descriptor.buttons.some((button) => button.id === 'confirm') ? '需人工确认' : undefined}
        {rows}
        buttons={descriptor.buttons.map((button) => ({ ...button, disabled: busy || button.disabled }))}
        note={message || descriptor.note || ''}
        onaction={handle} />
{:else}
    <div class="border-border bg-card my-3 flex items-center justify-between gap-3 rounded-xl border p-3 text-sm">
        <p class="text-muted-foreground" role="status">{message || '正在读取动作卡…'}</p>
        {#if message}
            <button class="text-primary shrink-0 text-xs underline" type="button" disabled={busy}
                onclick={refresh}>重试</button>
        {/if}
    </div>
{/if}
