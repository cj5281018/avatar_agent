<script lang="ts">
    import { browser } from '$app/environment'
    import { enhance } from '$app/forms'
    import { invalidateAll } from '$app/navigation'
    import ChevronsUpDownIcon from '@lucide/svelte/icons/chevrons-up-down'
    import Monitor from '@lucide/svelte/icons/monitor'
    import Moon from '@lucide/svelte/icons/moon'
    import Sun from '@lucide/svelte/icons/sun'
    import { tick } from 'svelte'
    import { toast } from 'svelte-sonner'
    import { Badge } from '$lib/components/ui/badge'
    import { Button } from '$lib/components/ui/button'
    import * as Card from '$lib/components/ui/card'
    import * as Command from '$lib/components/ui/command/index.js'
    import { Label } from '$lib/components/ui/label'
    import * as Popover from '$lib/components/ui/popover/index.js'
    import * as Select from '$lib/components/ui/select/index.js'
    import * as ToggleGroup from '$lib/components/ui/toggle-group/index.js'
    import { getPreferredModelId, setPreferredModelId, userPreferences } from '$lib/preferences'
    import type { InputMode } from '$lib/components/user-input.svelte'
    import type { ThemePreference } from '$lib/preferences/user-preferences'
    import { themeStore } from '$lib/themes/store.svelte'
    import { formatProviderName } from '$lib/utils/providers.js'
    import type { PageProps } from './$types'

    let { data, form }: PageProps = $props()

    function timezoneOptions(): string[] {
        const supportedValuesOf = (
            Intl as unknown as {
                supportedValuesOf?: (key: 'timeZone') => string[]
            }
        ).supportedValuesOf
        const zones = supportedValuesOf ? supportedValuesOf('timeZone') : []
        const values = new Set<string>(zones)
        values.add(data.timezone)

        const detected = browser ? Intl.DateTimeFormat().resolvedOptions().timeZone : null
        if (detected) values.add(detected)

        return Array.from(values).sort((a, b) => a.localeCompare(b))
    }

    let timezone = $state(data.timezone)
    let timezoneOpen = $state(false)
    let timezoneTriggerRef = $state<HTMLButtonElement>(null!)
    let inputMode = $state<InputMode>(userPreferences.get('inputMode'))
    let preferredModelId = $state<string>(getPreferredModelId() ?? '')
    let isSubmitting = $state(false)
    const timezones = $derived(timezoneOptions())
    const defaultModel = $derived(data.models.find((model) => model.isDefault))
    const selectedTimezoneLabel = $derived(timezone || '选择时区…')
    const groupedModels = $derived(
        Object.entries(
            data.models.reduce<Record<string, typeof data.models>>((groups, model) => {
                const provider = model.providerType
                groups[provider] ??= []
                groups[provider].push(model)
                return groups
            }, {}),
        ),
    )
    const preferredModel = $derived(
        preferredModelId ? data.models.find((model) => model.id === preferredModelId) : null,
    )
    const selectedModelLabel = $derived(
        preferredModel?.displayName ?? defaultModel?.displayName ?? '系统默认',
    )
    const themeOptions: Array<{
        value: ThemePreference
        label: string
        icon: typeof Sun
    }> = [
        { value: 'light', label: '浅色', icon: Sun },
        { value: 'dark', label: '深色', icon: Moon },
        { value: 'system', label: '跟随系统', icon: Monitor },
    ]
    const currentThemeLabel = $derived(
        themeStore.preference === 'system'
            ? `跟随系统（${themeStore.current.colorScheme === 'dark' ? '深色' : '浅色'}）`
            : themeStore.current.colorScheme === 'dark'
              ? '深色'
              : '浅色',
    )

    function closeTimezoneAndFocusTrigger() {
        timezoneOpen = false
        tick().then(() => timezoneTriggerRef.focus())
    }

    function saveInputMode(value: string) {
        inputMode = value as InputMode
        userPreferences.set('inputMode', inputMode)
    }

    function savePreferredModel(value: string) {
        preferredModelId = value
        setPreferredModelId(value || null)
    }
</script>

<svelte:head>
    <title>个人资料 - Avatar</title>
</svelte:head>

<div class="h-full overflow-y-auto p-6 py-8 pb-24">
    <div class="mx-auto max-w-screen-md space-y-8">
        <div>
            <h1 class="text-3xl font-bold tracking-tight">个人资料</h1>
            <p class="text-muted-foreground mt-2">管理账号信息和个人偏好。</p>
        </div>

        <Card.Root>
            <Card.Header>
                <Card.Title>账号</Card.Title>
                <Card.Description>查看你的 Avatar 账号信息。</Card.Description>
            </Card.Header>
            <Card.Content class="space-y-4">
                <div class="grid gap-4 sm:grid-cols-2">
                    <div class="space-y-1">
                        <p class="text-muted-foreground text-sm">工作邮箱</p>
                        <p class="font-medium">{data.user.email}</p>
                    </div>
                    <div class="space-y-1">
                        <p class="text-muted-foreground text-sm">角色</p>
                        <Badge variant="secondary" class="capitalize">{data.user.role === 'admin' ? '管理员' : '员工'}</Badge>
                    </div>
                </div>

                {#if data.canChangePassword}
                    <Button href="/change-password" variant="outline" class="cursor-pointer">
                        修改密码
                    </Button>
                {/if}
            </Card.Content>
        </Card.Root>

        <Card.Root>
            <Card.Header>
                <Card.Title>偏好设置</Card.Title>
                <Card.Description>
                    设置 Avatar 的外观和默认使用方式。
                </Card.Description>
            </Card.Header>
            <Card.Content class="space-y-6">
                <form
                    method="POST"
                    action="?/saveTimezone"
                    class="space-y-4"
                    use:enhance={() => {
                        isSubmitting = true
                        return async ({ result, update }) => {
                            isSubmitting = false
                            await update()
                            if (result.type === 'success') {
                                toast.success('时区已保存')
                                await invalidateAll()
                            } else if (result.type === 'failure') {
                                const error = result.data?.error
                                toast.error(
                                    typeof error === 'string' ? error : '保存时区失败',
                                )
                            }
                        }
                    }}>
                    <div class="space-y-2">
                        <Label for="timezone">时区</Label>
                        <input type="hidden" name="timezone" value={timezone} />
                        <Popover.Root bind:open={timezoneOpen}>
                            <Popover.Trigger bind:ref={timezoneTriggerRef}>
                                {#snippet child({ props })}
                                    <Button
                                        {...props}
                                        id="timezone"
                                        variant="outline"
                                        class="w-full justify-between sm:w-[320px]"
                                        role="combobox"
                                        aria-expanded={timezoneOpen}>
                                        <span class="truncate">{selectedTimezoneLabel}</span>
                                        <ChevronsUpDownIcon class="opacity-50" />
                                    </Button>
                                {/snippet}
                            </Popover.Trigger>
                            <Popover.Content class="w-[320px] p-0" align="start">
                                <Command.Root bind:value={timezone}>
                                    <Command.Input placeholder="搜索时区…" />
                                    <Command.List>
                                        <Command.Empty>未找到时区。</Command.Empty>
                                        <Command.Group value="timezones">
                                            {#each timezones as option (option)}
                                                <Command.Item
                                                    value={option}
                                                    onSelect={() => {
                                                        timezone = option
                                                        closeTimezoneAndFocusTrigger()
                                                    }}>
                                                    {option}
                                                </Command.Item>
                                            {/each}
                                        </Command.Group>
                                    </Command.List>
                                </Command.Root>
                            </Popover.Content>
                        </Popover.Root>
                    </div>

                    {#if !data.timezoneSaved}
                        <p class="text-muted-foreground text-sm">
                            尚未保存浏览器时区，Avatar 暂时使用 UTC。
                        </p>
                    {/if}

                    {#if form?.error}
                        <p class="text-sm text-red-500">{form.error}</p>
                    {/if}

                    <Button type="submit" disabled={isSubmitting} class="cursor-pointer">
                        {isSubmitting ? '正在保存…' : '保存时区'}
                    </Button>
                </form>

                <div class="border-border border-t pt-6">
                    <div class="flex items-center justify-between gap-4">
                        <div>
                            <Label for="input-mode">默认输入模式</Label>
                            <p class="text-muted-foreground mt-1 text-sm">
                                选择首页输入框默认使用对话或搜索模式。
                            </p>
                        </div>
                        <Select.Root
                            type="single"
                            value={inputMode}
                            onValueChange={(value) => saveInputMode(value)}>
                            <Select.Trigger id="input-mode" class="w-36 cursor-pointer">
                                {inputMode === 'chat' ? '对话' : '搜索'}
                            </Select.Trigger>
                            <Select.Content>
                                <Select.Item value="chat" class="cursor-pointer">对话</Select.Item>
                                <Select.Item value="search" class="cursor-pointer"
                                    >搜索</Select.Item>
                            </Select.Content>
                        </Select.Root>
                    </div>
                </div>

                {#if data.models.length > 1}
                    <div class="border-border border-t pt-6">
                        <div
                            class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                            <div>
                                <Label for="preferred-model">首选对话模型</Label>
                            </div>
                            <Select.Root
                                type="single"
                                value={preferredModelId || 'system-default'}
                                onValueChange={(value) =>
                                    savePreferredModel(value === 'system-default' ? '' : value)}>
                                <Select.Trigger
                                    id="preferred-model"
                                    class="w-full cursor-pointer sm:w-72">
                                    {selectedModelLabel}
                                </Select.Trigger>
                                <Select.Content>
                                    <Select.Item value="system-default" class="cursor-pointer">
                                        系统默认
                                    </Select.Item>
                                    {#each groupedModels as [provider, providerModels] (provider)}
                                        <Select.Group>
                                            <Select.GroupHeading>
                                                {formatProviderName(provider)}
                                            </Select.GroupHeading>
                                            {#each providerModels as model (model.id)}
                                                <Select.Item
                                                    value={model.id}
                                                    class="cursor-pointer">
                                                    {model.displayName}
                                                </Select.Item>
                                            {/each}
                                        </Select.Group>
                                    {/each}
                                </Select.Content>
                            </Select.Root>
                        </div>
                    </div>
                {/if}

                <div class="border-border border-t pt-6">
                    <div class="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
                        <div>
                            <p class="text-sm font-medium">外观</p>
                            <p class="text-muted-foreground mt-1 text-sm">
                                当前主题： {currentThemeLabel}
                            </p>
                        </div>
                        <ToggleGroup.Root
                            type="single"
                            variant="outline"
                            value={themeStore.preference}
                            onValueChange={(value) => {
                                if (value) themeStore.set(value as ThemePreference)
                            }}
                            class="w-full sm:w-auto">
                            {#each themeOptions as option (option.value)}
                                <ToggleGroup.Item
                                    value={option.value}
                                    aria-label={`${option.label} theme`}
                                    class="h-9 min-w-[6.5rem] flex-none cursor-pointer gap-2 px-4">
                                    {@const Icon = option.icon}
                                    <Icon class="h-4 w-4" />
                                    <span>{option.label}</span>
                                </ToggleGroup.Item>
                            {/each}
                        </ToggleGroup.Root>
                    </div>
                </div>
            </Card.Content>
        </Card.Root>

        <Card.Root>
            <Card.Header>
                <Card.Title>快捷入口</Card.Title>
                <Card.Description>访问其他个人设置。</Card.Description>
            </Card.Header>
            <Card.Content class="flex flex-wrap gap-3">
                <Button href="/settings/integrations" variant="outline" class="cursor-pointer">
                    我的集成
                </Button>
                {#if data.memoryEnabled}
                    <Button href="/settings/memory" variant="outline" class="cursor-pointer">
                        记忆管理
                    </Button>
                {/if}
                {#if data.user.role === 'admin'}
                    <Button href="/admin/settings" variant="outline" class="cursor-pointer">
                        系统设置
                    </Button>
                {/if}
            </Card.Content>
        </Card.Root>
    </div>
</div>
