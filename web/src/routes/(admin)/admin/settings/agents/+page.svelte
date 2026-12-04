<script lang="ts">
    import { Button } from '$lib/components/ui/button/index.js'
    import { Badge } from '$lib/components/ui/badge/index.js'
    import { Input } from '$lib/components/ui/input/index.js'
    import { Textarea } from '$lib/components/ui/textarea/index.js'
    import { Label } from '$lib/components/ui/label/index.js'
    import * as Select from '$lib/components/ui/select/index.js'
    import * as Switch from '$lib/components/ui/switch/index.js'
    import * as Dialog from '$lib/components/ui/dialog/index.js'
    import * as AlertDialog from '$lib/components/ui/alert-dialog/index.js'
    import { Plus, Play, Bot, Trash2, MessageSquare } from '@lucide/svelte'
    import { invalidateAll, goto } from '$app/navigation'
    import { formatEmployeeSchedule } from '$lib/utils/schedule.js'
    import type { PageData } from './$types.js'

    let { data }: { data: PageData } = $props()

    // Dialog state — shared for create and edit
    let showDialog = $state(false)
    let editingAgentId = $state<string | null>(null)
    let name = $state('')
    let instructions = $state('')
    let schedulePreset = $state('daily')
    let customCron = $state('')
    let allowedActions = $state('')
    let isEnabled = $state(true)
    let selectedModelId = $state<string | undefined>(undefined)
    let submitting = $state(false)
    let error = $state('')

    const defaultModelId = $derived(data.models.find((m) => m.isDefault)?.id)

    let showDeleteConfirm = $state(false)
    let deleteTargetId = $state<string | null>(null)

    let isEditing = $derived(editingAgentId !== null)

    const schedulePresets: Record<string, { type: string; value: string; label: string }> = {
        hourly: { type: 'interval', value: '3600', label: '每小时' },
        '6hours': { type: 'interval', value: '21600', label: '每 6 小时' },
        daily: { type: 'cron', value: '0 9 * * *', label: '每天 9:00' },
        weekly: { type: 'cron', value: '0 9 * * 1', label: '每周一 9:00' },
        custom: { type: 'cron', value: '', label: '自定义 Cron' },
    }

    function openCreate() {
        editingAgentId = null
        name = ''
        instructions = ''
        schedulePreset = 'daily'
        customCron = ''
        allowedActions = ''
        isEnabled = true
        selectedModelId = defaultModelId
        error = ''
        showDialog = true
    }

    function openEdit(agent: any) {
        editingAgentId = agent.id
        name = agent.name
        instructions = agent.instructions
        isEnabled = agent.isEnabled
        error = ''

        // Try to match schedule to a preset
        const matchedPreset = Object.entries(schedulePresets).find(
            ([key, p]) =>
                key !== 'custom' &&
                p.type === agent.scheduleType &&
                p.value === agent.scheduleValue,
        )
        if (matchedPreset) {
            schedulePreset = matchedPreset[0]
            customCron = ''
        } else {
            schedulePreset = 'custom'
            customCron = agent.scheduleValue
        }

        const actions = agent.allowedActions as string[]
        allowedActions = Array.isArray(actions) ? actions.join(', ') : ''
        selectedModelId = agent.modelId ?? defaultModelId

        showDialog = true
    }

    async function handleSubmit() {
        if (!name.trim() || !instructions.trim()) {
            error = '请填写名称和任务指令'
            return
        }

        const preset = schedulePresets[schedulePreset]
        const scheduleType = preset.type
        const scheduleValue = schedulePreset === 'custom' ? customCron : preset.value

        if (!scheduleValue) {
            error = '请设置运行计划'
            return
        }

        submitting = true
        error = ''

        const parsedActions = allowedActions
            .split(',')
            .map((a) => a.trim())
            .filter(Boolean)

        try {
            if (isEditing) {
                const res = await fetch(`/api/agents/${editingAgentId}`, {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        name: name.trim(),
                        instructions: instructions.trim(),
                        scheduleType,
                        scheduleValue,
                        allowedActions: parsedActions,
                        modelId: selectedModelId || null,
                        isEnabled,
                    }),
                })
                if (!res.ok) {
                    const result = await res.json()
                    error = result.error || '更新智能体失败'
                    return
                }
            } else {
                const res = await fetch('/api/agents', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        name: name.trim(),
                        instructions: instructions.trim(),
                        agentType: 'org',
                        scheduleType,
                        scheduleValue,
                        allowedActions: parsedActions,
                        modelId: selectedModelId || undefined,
                    }),
                })
                if (!res.ok) {
                    const result = await res.json()
                    error = result.error || '创建智能体失败'
                    return
                }
            }

            showDialog = false
            invalidateAll()
        } catch {
            error = isEditing ? '更新智能体失败' : '创建智能体失败'
        } finally {
            submitting = false
        }
    }

    async function confirmDelete() {
        if (!deleteTargetId) return
        await fetch(`/api/agents/${deleteTargetId}`, { method: 'DELETE' })
        deleteTargetId = null
        showDeleteConfirm = false
        showDialog = false
        invalidateAll()
    }

    async function triggerAgent(agentId: string) {
        await fetch(`/api/agents/${agentId}/trigger`, { method: 'POST' })
        invalidateAll()
    }

    function activeLabel(agentId: string): string | null {
        const run = data.activeRuns?.[agentId]
        if (!run) return null
        return run.status === 'pending' ? '排队中' : '运行中'
    }

    async function startChat(agentId: string) {
        const res = await fetch(`/api/agents/${agentId}/chat`, { method: 'POST' })
        if (res.ok) {
            const { chatId } = await res.json()
            goto(`/chat/${chatId}`, { state: { stream: true } })
        }
    }
</script>

<svelte:head><title>定时智能体 - Avatar</title></svelte:head>

<!-- Delete confirmation -->
<AlertDialog.Root
    open={showDeleteConfirm}
    onOpenChange={(open) => {
        if (!open) {
            showDeleteConfirm = false
            deleteTargetId = null
        }
    }}>
    <AlertDialog.Content>
        <AlertDialog.Header>
            <AlertDialog.Title>删除组织智能体</AlertDialog.Title>
            <AlertDialog.Description>
                将永久删除此智能体，此操作无法撤销。
            </AlertDialog.Description>
        </AlertDialog.Header>
        <AlertDialog.Footer>
            <AlertDialog.Cancel>取消</AlertDialog.Cancel>
            <AlertDialog.Action onclick={confirmDelete}>删除</AlertDialog.Action>
        </AlertDialog.Footer>
    </AlertDialog.Content>
</AlertDialog.Root>

<!-- Create / Edit dialog -->
<Dialog.Root
    open={showDialog}
    onOpenChange={(open) => {
        showDialog = open
    }}>
    <Dialog.Content class="max-w-lg">
        <Dialog.Header>
            <Dialog.Title>{isEditing ? '编辑组织智能体' : '新建组织智能体'}</Dialog.Title>
            <Dialog.Description>
                组织智能体可读取所有数据源，仅可执行明确允许的写入操作。
            </Dialog.Description>
        </Dialog.Header>
        <form
            onsubmit={(e) => {
                e.preventDefault()
                handleSubmit()
            }}
            class="space-y-4">
            <div class="space-y-2">
                <Label for="org-name">名称</Label>
                <Input id="org-name" bind:value={name} placeholder="例如：公司每周简报" />
            </div>
            <div class="space-y-2">
                <Label for="org-instructions">指令</Label>
                <Textarea
                    id="org-instructions"
                    bind:value={instructions}
                    class="max-h-96 overflow-y-auto"
                    rows={4}
                    placeholder="描述智能体要执行的任务…" />
            </div>
            <div class="space-y-2">
                <Label>运行计划</Label>
                <Select.Root
                    type="single"
                    value={schedulePreset}
                    onValueChange={(v) => {
                        schedulePreset = v
                    }}>
                    <Select.Trigger class="cursor-pointer">
                        {schedulePresets[schedulePreset]?.label || '请选择'}
                    </Select.Trigger>
                    <Select.Content>
                        {#each Object.entries(schedulePresets) as [key, preset]}
                            <Select.Item value={key} class="cursor-pointer"
                                >{preset.label}</Select.Item>
                        {/each}
                    </Select.Content>
                </Select.Root>
                {#if schedulePreset === 'custom'}
                    <Input bind:value={customCron} placeholder="*/30 * * * *" class="mt-2" />
                {/if}
            </div>
            <div class="space-y-2">
                <Label>模型</Label>
                <Select.Root
                    type="single"
                    value={selectedModelId}
                    onValueChange={(v) => {
                        selectedModelId = v
                    }}>
                    <Select.Trigger class="cursor-pointer">
                        {data.models.find((m) => m.id === selectedModelId)?.displayName ||
                            '选择模型'}
                    </Select.Trigger>
                    <Select.Content>
                        {#each data.models as model (model.id)}
                            <Select.Item value={model.id} class="cursor-pointer">
                                {model.displayName}
                            </Select.Item>
                        {/each}
                    </Select.Content>
                </Select.Root>
                <p class="text-muted-foreground text-xs">
                    默认使用工作区的模型。
                </p>
            </div>

            <div class="space-y-2">
                <Label for="org-actions">允许的写入操作</Label>
                <Input
                    id="org-actions"
                    bind:value={allowedActions}
                    placeholder="gmail__send_email, slack__post_message" />
                <p class="text-muted-foreground text-xs">
                    用逗号分隔允许执行写入操作的工具名。默认可读取所有数据源。
                </p>
            </div>

            {#if isEditing}
                <div class="flex items-center justify-between">
                    <Label>启用</Label>
                    <Switch.Root bind:checked={isEnabled} class="cursor-pointer" />
                </div>
            {/if}

            <div
                class="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-300">
                <p class="font-semibold">
                    创建前请核对任务范围。组织智能体可读取整个组织的数据，包括所有用户的文档。
                </p>
                <p>
                    运行记录只展示状态、时间及摘要，执行日志对所有用户（包括管理员）均不可见。
                </p>
            </div>

            {#if error}
                <p class="text-sm text-red-500">{error}</p>
            {/if}

            <Dialog.Footer>
                {#if isEditing}
                    <Button
                        variant="destructive"
                        size="sm"
                        class="mr-auto cursor-pointer"
                        onclick={() => {
                            deleteTargetId = editingAgentId
                            showDeleteConfirm = true
                        }}>
                        <Trash2 class="mr-1 h-3 w-3" /> Delete
                    </Button>
                {/if}
                <Button
                    variant="outline"
                    onclick={() => {
                        showDialog = false
                    }}>取消</Button>
                <Button type="submit" disabled={submitting} class="cursor-pointer">
                    {submitting
                        ? isEditing
                            ? '正在保存…'
                            : '正在创建…'
                        : isEditing
                          ? '保存'
                          : '创建'}
                </Button>
            </Dialog.Footer>
        </form>
    </Dialog.Content>
</Dialog.Root>

<div class="mx-auto max-w-4xl p-6">
    <div class="mb-6 flex items-center justify-between">
        <div>
            <h1 class="text-2xl font-bold">定时智能体</h1>
            <p class="text-muted-foreground text-sm">
                可读取所有数据源的组织级定时智能体
            </p>
        </div>
        <Button class="cursor-pointer" onclick={openCreate}>
            <Plus class="mr-2 h-4 w-4" />
            新建组织智能体
        </Button>
    </div>

    {#if data.agents.length === 0}
        <div
            class="flex flex-col items-center justify-center rounded-lg border border-dashed p-12 text-center">
            <Bot class="text-muted-foreground mb-4 h-12 w-12" />
            <h3 class="mb-2 text-lg font-medium">暂无组织智能体</h3>
            <p class="text-muted-foreground mb-4 text-sm">
                创建组织智能体，自动执行跨团队任务。
            </p>
        </div>
    {:else}
        <div class="space-y-3">
            {#each data.agents as agent (agent.id)}
                {@const label = activeLabel(agent.id)}
                <div
                    class="hover:bg-muted/50 flex items-center justify-between rounded-lg border p-4 transition-colors">
                    <button
                        class="min-w-0 flex-1 cursor-pointer text-left"
                        onclick={() => openEdit(agent)}>
                        <div class="flex items-center gap-2">
                            <h3 class="font-medium">{agent.name}</h3>
                            <Badge variant={agent.isEnabled ? 'default' : 'secondary'}>
                                {agent.isEnabled ? '已启用' : '已暂停'}
                            </Badge>
                        </div>
                        <p class="text-muted-foreground mt-1 truncate text-sm">
                            {agent.instructions}
                        </p>
                        <p class="text-muted-foreground mt-1 text-xs">
                            运行计划： {formatEmployeeSchedule(agent.scheduleType, agent.scheduleValue)}
                        </p>
                    </button>
                    <div class="ml-4 flex items-center gap-1">
                        <Button
                            variant="ghost"
                            size="icon"
                            class="cursor-pointer"
                            title="与智能体对话"
                            onclick={() => startChat(agent.id)}>
                            <MessageSquare class="h-4 w-4" />
                        </Button>
                        <Button
                            variant="ghost"
                            size={label ? 'sm' : 'icon'}
                            class="cursor-pointer"
                            title={label ?? '立即运行'}
                            disabled={!!label}
                            onclick={() => triggerAgent(agent.id)}>
                            {#if label}
                                {label}
                            {:else}
                                <Play class="h-4 w-4" />
                            {/if}
                        </Button>
                    </div>
                </div>
            {/each}
        </div>
    {/if}
</div>
