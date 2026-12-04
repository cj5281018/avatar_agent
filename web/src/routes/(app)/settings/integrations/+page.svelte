<script lang="ts">
    import {
        Card,
        CardContent,
        CardDescription,
        CardHeader,
        CardTitle,
        CardFooter,
    } from '$lib/components/ui/card'
    import { Button } from '$lib/components/ui/button'
    import { Switch } from '$lib/components/ui/switch'
    import * as AlertDialog from '$lib/components/ui/alert-dialog'
    import * as Dialog from '$lib/components/ui/dialog'
    import type { PageProps } from './$types'
    import googleLogo from '$lib/images/icons/google.svg'
    import windshiftLogo from '$lib/images/icons/windshift.png'
    import { Globe, HardDrive, Mail, Trash2 } from '@lucide/svelte'
    import GoogleOAuthSetup from '$lib/components/google-oauth-setup.svelte'
    import WindshiftConnectorSetup from '$lib/components/windshift-connector-setup.svelte'
    import GoogleDriveFolderSelector from '$lib/components/google-drive-folder-selector.svelte'
    import type { FolderPathFilter } from '$lib/components/google-drive-folder-selector.types'
    import { getSourceIconPath } from '$lib/utils/icons'
    import { formatDate } from '$lib/utils/sources'
    import { invalidateAll } from '$app/navigation'
    import { deserialize } from '$app/forms'
    import { toast } from 'svelte-sonner'
    import { onMount, onDestroy } from 'svelte'
    import type { SyncRun } from '$lib/server/db/schema'

    let { data }: PageProps = $props()

    type UserSource = (typeof data.userSources)[number]
    type GoogleIndexScope = 'all' | 'selected' | 'pending'

    interface GoogleDriveSourceConfig {
        auth_mode?: 'domain_wide_delegation' | 'service_account_direct'
        index_scope?: GoogleIndexScope
        folder_path_filters?: FolderPathFilter[]
    }

    let sourceToDisconnect = $state<UserSource | null>(null)
    let togglingSourceId = $state<string | null>(null)

    type SourceId = string
    type SyncStatusPayload = {
        overall?: {
            latestSyncRuns?: SyncRun[]
            documentCounts?: Record<SourceId, number>
        }
    }

    let latestSyncRuns = $state<Map<SourceId, SyncRun>>(data.latestSyncRuns)
    let documentCounts = $state<Record<SourceId, number>>(data.documentCounts)
    let eventSource = $state<EventSource | null>(null)

    $effect(() => {
        latestSyncRuns = data.latestSyncRuns
    })

    onMount(() => {
        const pendingDrive = data.userSources.find((source) => {
            if (source.sourceType !== 'google_drive') return false
            const config = source.config as GoogleDriveSourceConfig
            return config.index_scope === 'pending'
        })
        if (pendingDrive) openDriveScope(pendingDrive)

        eventSource = new EventSource('/api/indexing/status?scope=user')
        eventSource.onmessage = (event) => {
            try {
                const statusData = JSON.parse(event.data) as SyncStatusPayload
                if (statusData.overall?.latestSyncRuns) {
                    const updated = new Map(latestSyncRuns)
                    for (const sync of statusData.overall.latestSyncRuns) {
                        updated.set(sync.sourceId, sync)
                    }
                    latestSyncRuns = updated
                }
                if (statusData.overall?.documentCounts) {
                    documentCounts = statusData.overall.documentCounts
                }
            } catch {
                // Silently ignore — SSE is best-effort and user already has initial load data
            }
        }

        eventSource.onerror = () => {
            // Silently ignore — SSE is best-effort
        }
    })

    onDestroy(() => {
        if (eventSource) {
            eventSource.close()
        }
    })

    async function toggleSource(source: UserSource, nextActive: boolean) {
        togglingSourceId = source.id
        try {
            const formData = new FormData()
            formData.append('sourceId', source.id)
            const response = await fetch(`?/${nextActive ? 'enable' : 'disable'}`, {
                method: 'POST',
                body: formData,
                headers: { 'x-sveltekit-action': 'true' },
            })
            if (!response.ok) {
                throw new Error('更新数据源失败')
            }
            await invalidateAll()
        } catch (err) {
            toast.error(err instanceof Error ? err.message : '更新数据源失败')
        } finally {
            togglingSourceId = null
        }
    }

    async function confirmDisconnect() {
        const source = sourceToDisconnect
        if (!source) return
        sourceToDisconnect = null
        try {
            const response = await fetch(`/api/sources/${source.id}`, {
                method: 'DELETE',
            })
            if (!response.ok) {
                const body = await response.json().catch(() => null)
                throw new Error(body?.message || '断开数据源失败')
            }
            toast.success(`${source.name} 已断开连接`)
            await invalidateAll()
        } catch (err) {
            toast.error(err instanceof Error ? err.message : '断开数据源失败')
        }
    }

    let showGoogleOAuthSetup = $state(false)
    let showWindshiftSetup = $state(false)
    let driveToConfigure = $state<UserSource | null>(null)
    let driveScopeMode = $state<'all' | 'selected'>('all')
    let driveFolderFilters = $state<FolderPathFilter[]>([])
    let originalDriveScopeMode = $state<'all' | 'selected'>('all')
    let originalDriveFolderIds = $state<string[]>([])
    let originalDriveScopeConfigured = $state(false)
    let showDriveScopeWarning = $state(false)
    let isSavingDriveScope = $state(false)

    function folderFilterIds(filters: FolderPathFilter[]): string[] {
        return filters.map((filter) => filter.id).sort()
    }

    function driveScopeChanged(): boolean {
        return (
            driveScopeMode !== originalDriveScopeMode ||
            JSON.stringify(folderFilterIds(driveFolderFilters)) !==
                JSON.stringify(originalDriveFolderIds)
        )
    }

    function openDriveScope(source: UserSource) {
        const config = source.config as GoogleDriveSourceConfig
        driveToConfigure = source
        driveScopeMode = config.index_scope === 'selected' ? 'selected' : 'all'
        driveFolderFilters = config.folder_path_filters ?? []
        originalDriveScopeMode = driveScopeMode
        originalDriveFolderIds = folderFilterIds(driveFolderFilters)
        originalDriveScopeConfigured = config.index_scope !== 'pending'
        showDriveScopeWarning = false
    }

    async function saveDriveScope() {
        const source = driveToConfigure
        if (!source) return
        if (driveScopeMode === 'selected' && driveFolderFilters.length === 0) {
            toast.error('请至少选择一个 Google Drive 文件夹')
            return
        }

        if (originalDriveScopeConfigured && driveScopeChanged()) {
            showDriveScopeWarning = true
            return
        }

        await submitDriveScope()
    }

    async function submitDriveScope() {
        const source = driveToConfigure
        if (!source) return

        showDriveScopeWarning = false
        isSavingDriveScope = true
        try {
            const formData = new FormData()
            formData.set('sourceId', source.id)
            formData.set('indexScope', driveScopeMode)
            formData.set('folder_path_filters', JSON.stringify(driveFolderFilters))
            const response = await fetch('?/configureDrive', {
                method: 'POST',
                body: formData,
                headers: { 'x-sveltekit-action': 'true' },
            })
            const actionResult = deserialize<
                { success: true; sourceId: string },
                { error?: string; sourceId?: string }
            >(await response.text())
            if (actionResult.type !== 'success') {
                const failureData = actionResult.type === 'failure' ? actionResult.data : undefined
                if (failureData?.sourceId) {
                    driveToConfigure = null
                    await invalidateAll()
                }
                const message =
                    failureData?.error ||
                    (actionResult.type === 'error' ? actionResult.error.message : undefined) ||
                    `保存索引范围失败 (${response.status})`
                throw new Error(message)
            }
            driveToConfigure = null
            toast.success('Google Drive 索引范围已保存')
            await invalidateAll()
        } catch (err) {
            toast.error(err instanceof Error ? err.message : '保存索引范围失败')
        } finally {
            isSavingDriveScope = false
        }
    }

    let hasGoogleDrive = $derived(data.userSources.some((s) => s.sourceType === 'google_drive'))
    let hasGmail = $derived(data.userSources.some((s) => s.sourceType === 'gmail'))
    let hasAllGoogleSources = $derived(hasGoogleDrive && hasGmail)
    let hasWindshift = $derived(data.userSources.some((s) => s.sourceType === 'windshift'))

    function handleGoogleOAuthSetupSuccess() {
        showGoogleOAuthSetup = false
        invalidateAll()
    }
</script>

<svelte:head>
    <title>我的集成 - Avatar</title>
</svelte:head>

<div class="h-full overflow-y-auto p-6 py-8 pb-24">
    <div class="mx-auto max-w-screen-lg space-y-8">
        <!-- Page Header -->
        <div>
            <h1 class="text-3xl font-bold tracking-tight">我的集成</h1>
            <p class="text-muted-foreground mt-2">管理与你的账号关联的集成。</p>
        </div>

        <!-- User's Own Sources -->
        {#if data.userSources.length > 0}
            <div class="space-y-4">
                <div>
                    <h2 class="text-xl font-semibold">个人连接</h2>
                    <p class="text-muted-foreground text-sm">仅你可以使用以下账号连接。</p>
                </div>
                <div class="space-y-3">
                    {#each data.userSources as source}

                        {@const sync = latestSyncRuns.get(source.id)}
                        {@const indexedCount = documentCounts[source.id] ?? 0}
                        {@const isRunning = source.isActive && sync?.status === 'running'}
                        {@const isFailed = source.isActive && sync?.status === 'failed'}
                        {@const isDrivePending =
                            source.sourceType === 'google_drive' &&
                            (source.config as GoogleDriveSourceConfig).index_scope === 'pending'}
                        <Card
                            class="group hover:border-foreground/20 gap-0 overflow-hidden py-0 transition-colors">
                            <CardHeader
                                class="flex flex-row items-start justify-between gap-4 px-4 py-4">
                                <div class="flex min-w-0 items-start gap-3">
                                    <div
                                        class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200/70 bg-white/95 shadow-sm dark:border-white/10 dark:shadow-none">
                                        {#if getSourceIconPath(source.sourceType)}
                                            <img
                                                src={getSourceIconPath(source.sourceType)}
                                                alt={source.name}
                                                class="h-6 w-6 object-contain" />
                                        {:else if source.sourceType === 'web'}
                                            <Globe class="h-6 w-6 text-slate-700" />
                                        {:else if source.sourceType === 'local_files'}
                                            <HardDrive class="h-6 w-6 text-slate-700" />
                                        {:else if source.sourceType === 'imap'}
                                            <Mail class="h-6 w-6 text-slate-700" />
                                        {/if}
                                    </div>
                                    <div class="min-w-0">
                                        <div class="truncate font-medium">{source.name}</div>
                                        <div class="text-muted-foreground text-xs">
                                            {#if isDrivePending}
                                                待配置
                                            {:else if !source.isActive}
                                                同步已暂停
                                            {:else if isRunning}
                                                正在同步…
                                            {:else if isFailed}
                                                上次同步失败
                                            {:else}
                                                上次同步： {formatDate(
                                                    sync?.completedAt ?? null,
                                                    data.user.configuration,
                                                )}
                                            {/if}
                                        </div>
                                    </div>
                                </div>
                                <div class="flex shrink-0 items-center gap-2">
                                    <Switch
                                        checked={source.isActive}
                                        disabled={togglingSourceId === source.id || isDrivePending}
                                        onCheckedChange={(next) => toggleSource(source, next)}
                                        aria-label="切换 {source.name} 的同步状态"
                                        class="cursor-pointer" />
                                    <Button
                                        size="icon"
                                        variant="ghost"
                                        class="text-muted-foreground hover:text-destructive cursor-pointer"
                                        aria-label="断开 {source.name} 的连接"
                                        onclick={() => (sourceToDisconnect = source)}>
                                        <Trash2 class="h-4 w-4" />
                                    </Button>
                                </div>
                            </CardHeader>

                            <CardContent class="space-y-3 px-4 pt-0 pb-4">
                                {#if isFailed && sync?.errorMessage}
                                    <p class="text-destructive line-clamp-2 text-xs">
                                        {sync.errorMessage}
                                    </p>
                                {/if}

                                <div
                                    class="text-muted-foreground flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                                    {#if isRunning && (!sync?.documentsScanned || sync.documentsScanned === 0) && indexedCount === 0}
                                        <span>正在准备索引…</span>
                                    {/if}
                                    {#if isRunning && sync?.documentsScanned && sync.documentsScanned > 0}
                                        <span
                                            ><span class="text-foreground font-medium"
                                                >{sync.documentsScanned.toLocaleString()}</span>
                                            项已扫描</span>
                                    {/if}
                                    {#if isRunning && sync?.documentsUpdated && sync.documentsUpdated > 0}
                                        {#if sync?.documentsScanned && sync.documentsScanned > 0}
                                            <span aria-hidden="true">·</span>
                                        {/if}
                                        <span
                                            ><span class="text-foreground font-medium"
                                                >{sync.documentsUpdated.toLocaleString()}</span>
                                            项已更新</span>
                                    {/if}
                                    {#if indexedCount > 0}
                                        {#if (isRunning && sync?.documentsScanned && sync.documentsScanned > 0) || (isRunning && sync?.documentsUpdated && sync.documentsUpdated > 0)}
                                            <span aria-hidden="true">·</span>
                                        {/if}
                                        <span
                                            ><span class="text-foreground font-medium"
                                                >{indexedCount.toLocaleString()}</span>
                                            项已索引</span>
                                    {:else if !isRunning}
                                        <span>暂无已索引内容。</span>
                                    {/if}
                                </div>

                                {#if source.sourceType === 'google_drive'}
                                    {@const driveConfig = source.config as GoogleDriveSourceConfig}
                                    <div class="border-t pt-3">
                                        {#if driveConfig.index_scope === 'pending'}
                                            <p class="text-muted-foreground mb-2 text-xs">
                                                选择 Avatar 可以索引的 Google Drive 文件夹以完成配置。
                                            </p>
                                        {:else if driveConfig.index_scope === 'selected'}
                                            <p class="text-muted-foreground mb-2 text-xs">
                                                索引范围：已选择 {driveConfig.folder_path_filters?.length ?? 0} 个文件夹。
                                            </p>
                                        {:else}
                                            <p class="text-muted-foreground mb-2 text-xs">
                                                正在索引此 Google 账号可访问的全部文件。
                                            </p>
                                        {/if}
                                        <Button
                                            size="sm"
                                            variant="outline"
                                            class="cursor-pointer"
                                            onclick={() => openDriveScope(source)}>
                                            {driveConfig.index_scope === 'pending'
                                                ? '选择文件夹'
                                                : '管理文件夹'}
                                        </Button>
                                    </div>
                                {/if}
                            </CardContent>
                        </Card>
                    {/each}
                </div>
            </div>
        {/if}

        <!-- Available Connections -->
        <!-- TODO: Generate these cards from OAuth-capable, admin-configured providers instead of Google-specific state. -->
        {#if data.googleOAuthConfigured || data.windshiftBaseUrl}
            <div class="space-y-4">
                <div>
                    <h2 class="text-xl font-semibold">可用集成</h2>
                    <p class="text-muted-foreground text-sm">连接个人账号以访问其中的资料。</p>
                </div>

                <div class="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
                    {#if data.googleOAuthConfigured}
                        <Card class="flex flex-col">
                            <CardHeader>
                                <CardTitle class="flex items-center gap-3">
                                    <div
                                        class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200/70 bg-white/95 shadow-sm dark:border-white/10 dark:shadow-none">
                                        <img
                                            src={googleLogo}
                                            alt="Google"
                                            class="h-6 w-6 object-contain" />
                                    </div>
                                    <span>Google</span>
                                    {#if hasAllGoogleSources}
                                        <span
                                            class="ml-auto inline-flex items-center rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-800 dark:bg-green-900/20 dark:text-green-400">
                                            已连接
                                        </span>
                                    {/if}
                                </CardTitle>
                            </CardHeader>
                            <CardContent class="flex-1">
                                <p class="text-muted-foreground text-sm">
                                    以只读权限连接你的 Google Drive 和 Gmail。
                                </p>
                            </CardContent>
                            {#if !hasAllGoogleSources}
                                <CardFooter>
                                    <Button
                                        size="sm"
                                        class="cursor-pointer"
                                        onclick={() => (showGoogleOAuthSetup = true)}>
                                        连接 Google 账号
                                    </Button>
                                </CardFooter>
                            {/if}
                        </Card>
                    {/if}

                    {#if data.windshiftBaseUrl}
                        <Card class="flex flex-col">
                            <CardHeader>
                                <CardTitle class="flex items-center gap-3">
                                    <div
                                        class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200/70 bg-white/95 shadow-sm dark:border-white/10 dark:shadow-none">
                                        <img
                                            src={windshiftLogo}
                                            alt="Windshift"
                                            class="h-6 w-6 object-contain" />
                                    </div>
                                    <span>Windshift</span>
                                    {#if hasWindshift}
                                        <span
                                            class="ml-auto inline-flex items-center rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-800 dark:bg-green-900/20 dark:text-green-400">
                                            已连接
                                        </span>
                                    {/if}
                                </CardTitle>
                            </CardHeader>
                            <CardContent class="flex-1 space-y-2">
                                <p class="text-muted-foreground text-sm">
                                    索引你有权访问的 Windshift 工作区中的工作事项。
                                </p>
                                <code class="bg-muted block rounded px-2 py-1 text-xs break-all">
                                    {data.windshiftBaseUrl}
                                </code>
                            </CardContent>
                            {#if !hasWindshift}
                                <CardFooter>
                                    <Button
                                        size="sm"
                                        class="cursor-pointer"
                                        onclick={() => (showWindshiftSetup = true)}>
                                        连接 Windshift 账号
                                    </Button>
                                </CardFooter>
                            {/if}
                        </Card>
                    {/if}
                </div>
            </div>
        {:else if data.userSources.length === 0}
            <div class="py-12 text-center">
                <p class="text-muted-foreground text-sm">
                    个人集成暂不可用，请联系管理员。
                </p>
            </div>
        {/if}
    </div>
</div>

<Dialog.Root
    open={driveToConfigure !== null}
    onOpenChange={(open) => {
        if (!open && !isSavingDriveScope) driveToConfigure = null
    }}>
    <Dialog.Content class="max-w-2xl">
        <Dialog.Header>
            <Dialog.Title>选择 Google Drive 文件夹</Dialog.Title>
            <Dialog.Description>
                Avatar 只索引所选文件夹内的文件。浏览账号中的文件仍需 Google Drive 只读权限。
            </Dialog.Description>
        </Dialog.Header>

        <div class="space-y-4 py-2">
            <div class="grid gap-2 sm:grid-cols-2">
                <button
                    type="button"
                    class={`cursor-pointer rounded-lg border p-3 text-left ${driveScopeMode === 'all' ? 'border-primary bg-primary/5' : ''}`}
                    onclick={() => (driveScopeMode = 'all')}>
                    <div class="font-medium">整个云端硬盘</div>
                    <div class="text-muted-foreground text-xs">
                        索引此 Google 账号可访问的全部文件。
                    </div>
                </button>
                <button
                    type="button"
                    class={`cursor-pointer rounded-lg border p-3 text-left ${driveScopeMode === 'selected' ? 'border-primary bg-primary/5' : ''}`}
                    onclick={() => (driveScopeMode = 'selected')}>
                    <div class="font-medium">指定文件夹</div>
                    <div class="text-muted-foreground text-xs">
                        包含所选文件夹中的所有文件与子文件夹。
                    </div>
                </button>
            </div>

            {#if driveScopeMode === 'selected'}
                {#key driveToConfigure?.id ?? ''}
                    <GoogleDriveFolderSelector
                        locale="zh-CN"
                        bind:selected={driveFolderFilters}
                        sourceId={driveToConfigure?.id ?? ''}
                        label="要索引的文件夹"
                        description="按名称前缀搜索我的云端硬盘和共享云端硬盘。"
                        authMode="domain_wide_delegation"
                        action="discover_personal_folders" />
                {/key}
            {/if}
        </div>

        <Dialog.Footer>
            <Button
                variant="outline"
                class="cursor-pointer"
                disabled={isSavingDriveScope}
                onclick={() => (driveToConfigure = null)}>取消</Button>
            <Button class="cursor-pointer" disabled={isSavingDriveScope} onclick={saveDriveScope}>
                {isSavingDriveScope ? '正在保存…' : '保存并开始索引'}
            </Button>
        </Dialog.Footer>
    </Dialog.Content>
</Dialog.Root>

<GoogleOAuthSetup
    open={showGoogleOAuthSetup}
    connectedSourceTypes={data.userSources.map((s) => s.sourceType)}
    onSuccess={handleGoogleOAuthSetupSuccess}
    onCancel={() => (showGoogleOAuthSetup = false)} />

<WindshiftConnectorSetup
    open={showWindshiftSetup}
    baseUrl={data.windshiftBaseUrl}
    onCancel={() => (showWindshiftSetup = false)} />

<AlertDialog.Root
    open={showDriveScopeWarning}
    onOpenChange={(open) => {
        if (!open && !isSavingDriveScope) showDriveScopeWarning = false
    }}>
    <AlertDialog.Content>
        <AlertDialog.Header>
            <AlertDialog.Title>更改 Google Drive 文件夹？</AlertDialog.Title>
            <AlertDialog.Description>
                保存后将按新的文件夹范围进行完整同步。新选中的文件会加入索引，移出范围的文件可能在后续清理前仍可搜索。
            </AlertDialog.Description>
        </AlertDialog.Header>
        <AlertDialog.Footer>
            <AlertDialog.Cancel class="cursor-pointer">继续编辑</AlertDialog.Cancel>
            <AlertDialog.Action class="cursor-pointer" onclick={submitDriveScope}
                >保存并开始索引</AlertDialog.Action>
        </AlertDialog.Footer>
    </AlertDialog.Content>
</AlertDialog.Root>

<AlertDialog.Root
    open={sourceToDisconnect !== null}
    onOpenChange={(open) => {
        if (!open) sourceToDisconnect = null
    }}>
    <AlertDialog.Content>
        <AlertDialog.Header>
            <AlertDialog.Title>断开「{sourceToDisconnect?.name}」的连接？</AlertDialog.Title>
            <AlertDialog.Description>
                断开后将停止同步此数据源，你可以随时重新连接。
            </AlertDialog.Description>
        </AlertDialog.Header>
        <AlertDialog.Footer>
            <AlertDialog.Cancel>取消</AlertDialog.Cancel>
            <AlertDialog.Action onclick={confirmDisconnect}>断开连接</AlertDialog.Action>
        </AlertDialog.Footer>
    </AlertDialog.Content>
</AlertDialog.Root>
