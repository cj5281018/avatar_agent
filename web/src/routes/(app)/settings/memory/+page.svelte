<script lang="ts">
    import { enhance } from '$app/forms'
    import { Button } from '$lib/components/ui/button'
    import * as Card from '$lib/components/ui/card'
    import * as RadioGroup from '$lib/components/ui/radio-group'
    import { Label } from '$lib/components/ui/label'
    import type { PageProps } from './$types'

    let { data, form }: PageProps = $props()

    const modeLabels: Record<string, string> = {
        off: '关闭',
        chat: '对话记忆',
        full: '完整记忆',
    }

    const MODE_RANK: Record<string, number> = { off: 0, chat: 1, full: 2 }

    const orgCeiling = $derived(data.orgDefault)
    const ceilingRank = $derived(MODE_RANK[orgCeiling] ?? 0)
    const memoryLockedByOrg = $derived(orgCeiling === 'off')

    // If the user previously picked a mode above the current ceiling,
    // the saved value is still there but effectively capped. Show the
    // capped value as the initial selection.
    const initialMode = $derived(
        data.currentMode && (MODE_RANK[data.currentMode] ?? 99) > ceilingRank
            ? orgCeiling
            : (data.currentMode ?? ''),
    )

    let selectedMode = $state<string>(
        data.embedderAvailable && !memoryLockedByOrg ? initialMode : 'off',
    )
    let isSubmitting = $state(false)
    let isDeletingAll = $state(false)

    const orgDefaultLabel = $derived(modeLabels[orgCeiling] ?? orgCeiling)

    const allOptions = [
        {
            value: '',
            label: '使用组织默认设置',
            description: '沿用组织统一设置。',
            rank: -1,
        },
        {
            value: 'off',
            label: '关闭',
            description: 'Avatar 不会在不同会话之间保留记忆。',
            rank: 0,
        },
        {
            value: 'chat',
            label: '对话记忆',
            description: '保存对话中的事实信息。',
            rank: 1,
        },
        {
            value: 'full',
            label: '完整记忆',
            description: '保存对话记忆及智能体运行上下文。',
            rank: 2,
        },
    ]

    const options = $derived(
        allOptions
            .filter((o) => o.rank <= ceilingRank)
            .map((o) =>
                o.value === '' ? { ...o, label: `使用组织默认设置 (${orgDefaultLabel})` } : o,
            ),
    )
</script>

<svelte:head>
    <title>记忆管理 - Avatar</title>
</svelte:head>

<div class="h-full overflow-y-auto p-6 py-8 pb-24">
    <div class="mx-auto max-w-screen-lg space-y-8">
        <div>
            <h1 class="text-3xl font-bold tracking-tight">记忆管理</h1>
            <p class="text-muted-foreground mt-2">
                管理 Avatar 在不同会话之间保留的记忆。
            </p>
        </div>

        <Card.Root>
            <Card.Header>
                <Card.Title>记忆模式</Card.Title>
                <Card.Description>
                    选择 Avatar 在不同会话之间保留的信息范围。
                </Card.Description>
            </Card.Header>
            <Card.Content>
                <form
                    method="POST"
                    action="?/save"
                    use:enhance={() => {
                        isSubmitting = true
                        return async ({ update }) => {
                            isSubmitting = false
                            await update()
                        }
                    }}>
                    <input type="hidden" name="mode" value={selectedMode} />

                    {#if !data.embedderAvailable}
                        <div
                            class="mb-4 rounded-md border border-amber-400/50 bg-amber-50/50 p-4 text-sm dark:border-amber-500/30 dark:bg-amber-950/20">
                            <p class="font-medium">记忆功能暂不可用</p>
                            <p class="text-muted-foreground mt-1">
                                组织尚未配置嵌入模型。请联系管理员配置后启用记忆。
                            </p>
                        </div>
                    {:else if memoryLockedByOrg}
                        <div
                            class="mb-4 rounded-md border border-amber-400/50 bg-amber-50/50 p-4 text-sm dark:border-amber-500/30 dark:bg-amber-950/20">
                            <p class="font-medium">管理员已关闭记忆功能</p>
                            <p class="text-muted-foreground mt-1">
                                组织已关闭记忆功能。如需启用，请联系管理员修改默认设置。
                            </p>
                        </div>
                    {:else}
                        <p class="text-muted-foreground mb-4 text-sm">
                            管理员允许的最高级别为<span class="font-medium"
                                >{orgDefaultLabel}</span
                            >。
                        </p>
                    {/if}

                    <RadioGroup.Root
                        value={selectedMode}
                        disabled={!data.embedderAvailable || memoryLockedByOrg}
                        onValueChange={(v) => {
                            selectedMode = v
                        }}>
                        {#each options as option}
                            {@const selected = selectedMode === option.value}
                            <Label
                                for={`mode-${option.value || 'default'}`}
                                class="flex cursor-pointer items-start gap-3 rounded-md border p-4 transition-colors
                                    {selected
                                    ? 'border-blue-400/50 bg-blue-50/50 dark:border-blue-500/30 dark:bg-blue-950/20'
                                    : 'border-input hover:bg-accent/50'}">
                                <RadioGroup.Item
                                    value={option.value}
                                    id={`mode-${option.value || 'default'}`}
                                    class="mt-0.5 shrink-0" />
                                <div>
                                    <p class="text-sm font-medium">{option.label}</p>
                                    <p class="text-muted-foreground text-sm">
                                        {option.description}
                                    </p>
                                </div>
                            </Label>
                        {/each}
                    </RadioGroup.Root>

                    {#if form?.error}
                        <p class="mt-4 text-sm text-red-500">{form.error}</p>
                    {/if}

                    {#if form?.success}
                        <p class="text-muted-foreground mt-4 text-sm">偏好已保存。</p>
                    {/if}

                    <div class="mt-6">
                        <Button
                            type="submit"
                            disabled={isSubmitting || !data.embedderAvailable || memoryLockedByOrg}
                            class="cursor-pointer">
                            {isSubmitting ? '正在保存…' : '保存偏好'}
                        </Button>
                    </div>
                </form>
            </Card.Content>
        </Card.Root>

        <Card.Root>
            <Card.Header>
                <Card.Title>已保存的记忆</Card.Title>
                <Card.Description>
                    查看 Avatar 保存的个人记忆，可删除不需要保留的内容。
                </Card.Description>
            </Card.Header>
            <Card.Content>
                {#if form?.deleteError}
                    <p class="mb-4 text-sm text-red-500">{form.deleteError}</p>
                {/if}

                {#if data.memories.length === 0}
                    <p class="text-muted-foreground text-sm">暂无已保存的记忆。</p>
                {:else}
                    <div class="mb-4 flex items-center justify-between">
                        <p class="text-muted-foreground text-sm">
                            已保存 {data.memories.length} 条记忆。
                        </p>
                        <form
                            method="POST"
                            action="?/deleteAll"
                            use:enhance={({ cancel }) => {
                                if (
                                    !confirm(
                                        '删除 Avatar 保存的所有个人记忆？此操作无法撤销。',
                                    )
                                ) {
                                    cancel()
                                    return
                                }
                                isDeletingAll = true
                                return async ({ update }) => {
                                    isDeletingAll = false
                                    await update()
                                }
                            }}>
                            <Button
                                type="submit"
                                variant="outline"
                                disabled={isDeletingAll}
                                class="cursor-pointer">
                                {isDeletingAll ? '正在删除…' : '全部删除'}
                            </Button>
                        </form>
                    </div>

                    <ul class="divide-y border-t border-b">
                        {#each data.memories as memory (memory.id)}
                            <li class="flex items-start justify-between gap-4 py-3 text-sm">
                                <span class="flex-1 break-words whitespace-pre-wrap">
                                    {memory.memory}
                                </span>
                                <form
                                    method="POST"
                                    action="?/deleteOne"
                                    use:enhance={() => {
                                        return async ({ update }) => {
                                            await update()
                                        }
                                    }}>
                                    <input type="hidden" name="memoryId" value={memory.id} />
                                    <Button
                                        type="submit"
                                        variant="ghost"
                                        size="sm"
                                        class="cursor-pointer">
                                        删除
                                    </Button>
                                </form>
                            </li>
                        {/each}
                    </ul>
                {/if}
            </Card.Content>
        </Card.Root>
    </div>
</div>
