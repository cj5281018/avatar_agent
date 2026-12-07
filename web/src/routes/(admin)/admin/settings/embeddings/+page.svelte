<script lang="ts">
    import { enhance } from '$app/forms'
    import { Button } from '$lib/components/ui/button'
    import { Input } from '$lib/components/ui/input'
    import { Label } from '$lib/components/ui/label'
    import { Badge } from '$lib/components/ui/badge'
    import * as Card from '$lib/components/ui/card'
    import * as Alert from '$lib/components/ui/alert'
    import * as AlertDialog from '$lib/components/ui/alert-dialog'
    import * as Dialog from '$lib/components/ui/dialog'
    import { Loader2, Info, Pencil, Trash2, Server, Zap } from '@lucide/svelte'
    import { toast } from 'svelte-sonner'
    import type { PageData } from './$types'
    import {
        EMBEDDING_PROVIDER_TYPES,
        PROVIDER_LABELS,
        type EmbeddingProviderType,
    } from '$lib/types'
    import openaiIcon from '$lib/images/icons/openai.svg'
    import awsIcon from '$lib/images/icons/aws.svg'
    import jinaIcon from '$lib/images/icons/jina.svg'
    import cohereIcon from '$lib/images/icons/cohere.svg'

    let { data }: { data: PageData } = $props()

    interface ProviderFormState {
        id?: string
        providerType: EmbeddingProviderType
        model: string
        apiKey: string
        apiUrl: string
        dimensions: string
        maxModelLen: string
    }

    const emptyForm: ProviderFormState = {
        providerType: 'jina',
        model: '',
        apiKey: '',
        apiUrl: '',
        dimensions: '',
        maxModelLen: '',
    }

    let dialogOpen = $state(false)
    let editMode = $state(false)
    let formState = $state<ProviderFormState>({ ...emptyForm })
    let isSubmitting = $state(false)
    let editingHasApiKey = $state(false)

    let confirmDialogOpen = $state(false)
    let confirmTitle = $state('')
    let confirmDescription = $state('')
    let confirmFormRef = $state<HTMLFormElement | null>(null)
    let confirmActionLabel = $state('Confirm')
    let confirmDestructive = $state(true)

    function requestConfirm(
        title: string,
        description: string,
        formEl: HTMLFormElement,
        actionLabel = 'Remove',
        destructive = true,
    ) {
        confirmTitle = title
        confirmDescription = description
        confirmFormRef = formEl
        confirmActionLabel = actionLabel
        confirmDestructive = destructive
        confirmDialogOpen = true
    }

    const providerDefaults: Record<EmbeddingProviderType, { model: string; apiUrl: string }> = {
        local: { model: 'BAAI/bge-small-zh-v1.5', apiUrl: 'http://embeddings:8001/v1' },
        jina: { model: 'jina-embeddings-v3', apiUrl: 'https://api.jina.ai/v1/embeddings' },
        openai: { model: 'text-embedding-3-small', apiUrl: 'https://api.openai.com/v1' },
        cohere: { model: 'embed-v4.0', apiUrl: 'https://api.cohere.com/v2/embed' },
        bedrock: { model: 'amazon.titan-embed-text-v2:0', apiUrl: '' },
    }

    const coreProviderTypes: EmbeddingProviderType[] = ['openai', 'local']
    const openaiPresets = [
        { label: '硅基流动', apiUrl: 'https://api.siliconflow.cn/v1', model: 'BAAI/bge-m3' },
        { label: '阿里云百炼', apiUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'text-embedding-v3' },
        { label: 'OpenAI 官方', ...providerDefaults.openai },
    ]

    function applyOpenaiPreset(preset: (typeof openaiPresets)[number]) {
        if (formState.apiUrl !== preset.apiUrl) formState.apiKey = ''
        formState.apiUrl = preset.apiUrl
        formState.model = preset.model
        formState.dimensions = ''
        formState.maxModelLen = ''
    }

    const showApiKey = (p: EmbeddingProviderType) => ['jina', 'openai', 'cohere'].includes(p)
    const showApiUrl = (p: EmbeddingProviderType) => ['local', 'jina', 'openai', 'cohere'].includes(p)
    const show向量维度 = (p: EmbeddingProviderType) => ['openai', 'cohere'].includes(p)

    const providerMeta: Record<
        EmbeddingProviderType,
        { description: string; icon: string | null }
    > = {
        local: {
            description: '通过自部署的 Hugging Face TEI 服务生成向量',
            icon: null,
        },
        jina: {
            description: '通过 Jina API 生成多语言文本向量',
            icon: jinaIcon,
        },
        openai: {
            description: '支持硅基流动、阿里云百炼、OpenAI 等兼容向量接口',
            icon: openaiIcon,
        },
        cohere: {
            description: '通过 Cohere API 使用向量模型',
            icon: cohereIcon,
        },
        bedrock: {
            description: '通过 IAM 授权访问 AWS Bedrock 向量模型',
            icon: awsIcon,
        },
    }

    function enhanceWithToast() {
        return async ({ result, update }: { result: any; update: () => Promise<void> }) => {
            await update()
            confirmDialogOpen = false
            if (result.type === 'success') {
                toast.success(result.data?.message || '操作成功')
            } else if (result.type === 'failure') {
                toast.error(result.data?.error || '操作失败，请重试')
            }
        }
    }

    let providerByType = $derived(
        Object.fromEntries(
            EMBEDDING_PROVIDER_TYPES.map((t) => [
                t,
                data.providers.find((p) => p.providerType === t) ?? null,
            ]),
        ) as Record<EmbeddingProviderType, (typeof data.providers)[0] | null>,
    )

    let connectedProviders = $derived(
        EMBEDDING_PROVIDER_TYPES.filter((t) => providerByType[t] !== null).map((t) => ({
            type: t,
            provider: providerByType[t]!,
            meta: providerMeta[t],
        })),
    )

    let unconfiguredTypes = $derived(
        coreProviderTypes.filter((t) => providerByType[t] === null),
    )

    function openSetupDialog(type: EmbeddingProviderType) {
        editMode = false
        editingHasApiKey = false
        const defaults = providerDefaults[type]
        formState = {
            ...emptyForm,
            providerType: type,
            model: defaults.model,
            apiUrl: defaults.apiUrl,
        }
        dialogOpen = true
    }

    function openEditDialog(provider: (typeof data.providers)[0]) {
        editMode = true
        editingHasApiKey = provider.hasApiKey
        const config = provider.config as Record<string, string>
        formState = {
            id: provider.id,
            providerType: provider.providerType as EmbeddingProviderType,
            model: config.model || '',
            apiKey: '',
            apiUrl: config.apiUrl || '',
            dimensions: config.dimensions || '',
            maxModelLen: config.maxModelLen || '',
        }
        dialogOpen = true
    }
    function providerLabel(type: EmbeddingProviderType): string {
        if (type === 'openai') return '兼容 OpenAI 向量接口'
        return type === 'local' ? '本地模型（TEI）' : PROVIDER_LABELS[type]
    }
</script>

<svelte:head><title>向量模型 - Avatar</title></svelte:head>

<div class="h-full overflow-y-auto p-6 py-8 pb-24">
    <div class="mx-auto max-w-screen-lg space-y-8">
        <div>
            <h1 class="text-3xl font-bold tracking-tight">向量模型</h1>
            <p class="text-muted-foreground mt-2">
                为语义搜索配置向量模型服务。每次仅使用一个服务商。
            </p>
        </div>

        <!-- Connected Provider Cards -->
        {#if connectedProviders.length > 0}
            <div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {#each connectedProviders as { type, provider, meta } (provider.id)}
                    <Card.Root class={'group/card ' + (provider.isCurrent ? 'border-emerald-500/65' : '')}>
                        <Card.Header class="pb-2">
                            <div class="flex items-center gap-3">
                                {#if meta.icon}
                                    <div
                                        class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200/70 bg-white/95 shadow-sm">
                                        <img
                                            src={meta.icon}
                                            alt={providerLabel(type)}
                                            class="h-7 w-7 object-contain" />
                                    </div>
                                {:else}
                                    <div
                                        class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200/70 bg-white/95 shadow-sm">
                                        <Server class="h-6 w-6 text-slate-700" />
                                    </div>
                                {/if}
                                <div>
                                    <div class="text-base leading-tight font-semibold">
                                        {providerLabel(type)}
                                    </div>
                                    <div class="mt-1 flex items-center gap-1.5">
                                        <Badge
                                            variant="secondary"
                                            class="border-green-200 bg-green-50 text-green-700 dark:border-green-800 dark:bg-green-950 dark:text-green-400">
                                            <span
                                                class="mr-1 inline-block h-1.5 w-1.5 rounded-full bg-slate-500"
                                            ></span>
                                            已配置
                                        </Badge>
                                        {#if provider.isCurrent}
                                            <Badge class="bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">当前生效</Badge>
                                        {/if}
                                    </div>
                                </div>
                            </div>
                            <Card.Action>
                                <div
                                    class="flex items-center gap-1 opacity-0 transition-opacity group-hover/card:opacity-100">
                                    <Button
                                        variant="ghost"
                                        size="icon"
                                        class="h-8 w-8 cursor-pointer"
                                        title="编辑服务商"
                                        onclick={() => openEditDialog(provider)}>
                                        <Pencil class="h-4 w-4" />
                                    </Button>
                                    <form
                                        method="POST"
                                        action="?/delete"
                                        use:enhance={enhanceWithToast}>
                                        <input type="hidden" name="id" value={provider.id} />
                                        <Button
                                            variant="ghost"
                                            size="icon"
                                            class="hover:text-destructive h-8 w-8 cursor-pointer"
                                            title="移除服务商"
                                            onclick={(e) => {
                                                const form = (
                                                    e.currentTarget as HTMLElement
                                                ).closest('form')!
                                                requestConfirm(
                                                    '移除服务商',
                                                    `确定移除「${providerLabel(type)}」？${provider.isCurrent ? ' 此服务商正在使用，移除后语义搜索将暂停，直至启用其他服务商。' : ''}`,
                                                    form as HTMLFormElement,
                                                )
                                            }}>
                                            <Trash2 class="h-4 w-4" />
                                        </Button>
                                    </form>
                                </div>
                            </Card.Action>
                        </Card.Header>
                        <Card.Content>
                            {@const config = provider.config as Record<string, string>}
                            <div class="space-y-1">
                                <span
                                    class="text-muted-foreground text-xs font-semibold tracking-wider uppercase">
                                    配置
                                </span>
                                <div class="text-sm">
                                    <span class="text-muted-foreground">模型：</span>
                                    {config.model || '未设置'}
                                </div>
                            </div>

                            {#if !provider.isCurrent}
                                <div class="mt-3">
                                    <form
                                        method="POST"
                                        action="?/setCurrent"
                                        use:enhance={enhanceWithToast}>
                                        <input type="hidden" name="id" value={provider.id} />
                                        <Button
                                            type="button"
                                            variant="outline"
                                            size="sm"
                                            class="cursor-pointer gap-1"
                                            onclick={(e) => {
                                                const form = (
                                                    e.currentTarget as HTMLElement
                                                ).closest('form')!
                                                requestConfirm(
                                                    '切换向量模型服务商',
                                                    `将切换至「${providerLabel(type)}」，并使用新模型重新索引全部文档。所需时间取决于文档数量，语义搜索将在重建期间逐步切换至新模型。`,
                                                    form as HTMLFormElement,
                                                    'Switch & Re-index',
                                                    false,
                                                )
                                            }}>
                                            <Zap class="h-3 w-3" />
                                            设为当前服务商
                                        </Button>
                                    </form>
                                </div>
                            {/if}
                        </Card.Content>
                    </Card.Root>
                {/each}
            </div>
        {/if}

        <!-- 连接服务商 -->
        {#if unconfiguredTypes.length > 0}
            <div class="space-y-3">
                <h2 class="text-lg font-semibold">连接服务商</h2>
                <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {#each unconfiguredTypes as type}
                        {@const meta = providerMeta[type]}
                        <button
                            type="button"
                            class="cursor-pointer text-left"
                            onclick={() => openSetupDialog(type)}>
                            <Card.Root
                                class="hover:border-foreground/20 hover:bg-accent/50 h-full transition-colors">
                                <Card.Header>
                                    <div class="flex items-center gap-3">
                                        {#if meta.icon}
                                            <div
                                                class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200/70 bg-white/95 shadow-sm">
                                                <img
                                                    src={meta.icon}
                                                    alt={providerLabel(type)}
                                                    class="h-7 w-7 object-contain" />
                                            </div>
                                        {:else}
                                            <div
                                                class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200/70 bg-white/95 shadow-sm">
                                                <Server class="h-6 w-6 text-slate-700" />
                                            </div>
                                        {/if}
                                        <div>
                                            <Card.Title class="text-sm">
                                                {providerLabel(type)}{type === 'openai' ? '（推荐）' : ''}
                                            </Card.Title>
                                            <Card.Description class="text-xs">
                                                {meta.description}
                                            </Card.Description>
                                        </div>
                                    </div>
                                </Card.Header>
                            </Card.Root>
                        </button>
                    {/each}
                </div>
            </div>
        {/if}

        <!-- Provider Setup / Edit Dialog -->
        <Dialog.Root bind:open={dialogOpen}>
            <Dialog.Content class="max-h-[90vh] overflow-y-auto sm:max-w-lg">
                <Dialog.Header>
                    <Dialog.Title>
                        {editMode ? '编辑' : '连接'}
                        {providerLabel(formState.providerType)}
                    </Dialog.Title>
                    <Dialog.Description>
                        {editMode
                            ? '更新向量模型配置'
                            : providerMeta[formState.providerType].description}
                    </Dialog.Description>
                </Dialog.Header>

                <form
                    method="POST"
                    action={editMode ? '?/edit' : '?/add'}
                    use:enhance={() => {
                        isSubmitting = true
                        return async ({ result, update }) => {
                            await update()
                            isSubmitting = false
                            if (result.type === 'success') {
                                dialogOpen = false
                                toast.success(
                                    result.data?.message || '操作成功',
                                )
                            } else if (result.type === 'failure') {
                                toast.error(result.data?.error || '操作失败，请重试')
                            }
                        }
                    }}
                    class="space-y-4">
                    {#if editMode}
                        <input type="hidden" name="id" value={formState.id} />
                    {/if}
                    <input type="hidden" name="providerType" value={formState.providerType} />

                    {#if !editMode && formState.providerType === 'openai'}
                        <fieldset class="space-y-2">
                            <legend class="text-sm font-medium">快捷预设</legend>
                            <div class="flex flex-wrap gap-2">
                                {#each openaiPresets as preset (preset.apiUrl)}
                                    <Button type="button" variant="outline" size="sm"
                                        onclick={() => applyOpenaiPreset(preset)}>{preset.label}</Button>
                                {/each}
                            </div>
                        </fieldset>
                    {:else if !editMode && formState.providerType === 'local'}
                        <p class="text-muted-foreground text-xs">
                            使用 <code>--local-embeddings</code> 启动演示并等模型加载完成后，可直接保存预填配置。
                        </p>
                    {/if}

                    <!-- Model -->
                    <div class="space-y-2">
                        <Label for="model">模型 *</Label>
                        <Input
                            id="model"
                            name="model"
                            bind:value={formState.model}
                            placeholder={providerDefaults[formState.providerType].model}
                            required />
                    </div>

                    <!-- API Key -->
                    {#if showApiKey(formState.providerType)}
                        <div class="space-y-2">
                            <Label for="apiKey">
                                API Key {editingHasApiKey && editMode ? '' : '*'}
                            </Label>
                            <Input
                                id="apiKey"
                                name="apiKey"
                                type="password"
                                bind:value={formState.apiKey}
                                placeholder={editingHasApiKey && editMode
                                    ? '留空以保留现有密钥'
                                    : '输入 API Key'}
                                required={!editMode && showApiKey(formState.providerType)} />
                        </div>
                    {/if}

                    <!-- API URL -->
                    {#if showApiUrl(formState.providerType)}
                        <div class="space-y-2">
                            <Label for="apiUrl">
                                {formState.providerType === 'openai' ? 'Base URL' : 'API URL'}
                                {formState.providerType === 'local' ? ' *' : '（选填）'}
                            </Label>
                            <Input
                                id="apiUrl"
                                name="apiUrl"
                                bind:value={formState.apiUrl}
                                placeholder={providerDefaults[formState.providerType].apiUrl}
                                required={formState.providerType === 'local'} />
                        </div>
                    {/if}

                    <!-- 向量维度 -->
                    {#if show向量维度(formState.providerType)}
                        <div class="space-y-2">
                            <Label for="dimensions">向量维度</Label>
                            <Input
                                id="dimensions"
                                name="dimensions"
                                type="number"
                                bind:value={formState.dimensions}
                                placeholder="留空以使用模型默认值"
                                min="1"
                                max="4096" />
                        </div>
                    {/if}

                    <!-- Max Model Length -->
                    <div class="space-y-2">
                        <Label for="maxModelLen">最大 Token 长度</Label>
                        <Input
                            id="maxModelLen"
                            name="maxModelLen"
                            type="number"
                            bind:value={formState.maxModelLen}
                            placeholder="默认：8192"
                            min="1" />
                        <p class="text-muted-foreground text-sm">
                            发送给向量模型的文本分块所允许的最大 Token 数
                        </p>
                    </div>

                    <!-- Bedrock IAM notice -->
                    {#if formState.providerType === 'bedrock'}
                        <Alert.Root>
                            <Info class="h-4 w-4" />
                            <Alert.Description>
                                请确认应用具备调用 Bedrock 向量模型所需的 IAM 权限。
                            </Alert.Description>
                        </Alert.Root>
                    {/if}

                    <Dialog.Footer>
                        <Button
                            variant="outline"
                            type="button"
                            class="cursor-pointer"
                            onclick={() => (dialogOpen = false)}>
                            取消
                        </Button>
                        <Button type="submit" disabled={isSubmitting} class="cursor-pointer">
                            {#if isSubmitting}
                                <Loader2 class="mr-2 h-4 w-4 animate-spin" />
                                正在保存…
                            {:else}
                                {editMode ? '更新' : '连接'}
                            {/if}
                        </Button>
                    </Dialog.Footer>
                </form>
            </Dialog.Content>
        </Dialog.Root>

        <!-- Confirm Dialog -->
        <AlertDialog.Root bind:open={confirmDialogOpen}>
            <AlertDialog.Content>
                <AlertDialog.Header>
                    <AlertDialog.Title>{confirmTitle}</AlertDialog.Title>
                    <AlertDialog.Description>{confirmDescription}</AlertDialog.Description>
                </AlertDialog.Header>
                <AlertDialog.Footer>
                    <AlertDialog.Cancel class="cursor-pointer">取消</AlertDialog.Cancel>
                    <AlertDialog.Action
                        class="cursor-pointer {confirmDestructive
                            ? 'bg-destructive text-destructive-foreground hover:bg-destructive/90'
                            : ''}"
                        onclick={() => {
                            confirmFormRef?.requestSubmit()
                        }}>
                        {confirmActionLabel}
                    </AlertDialog.Action>
                </AlertDialog.Footer>
            </AlertDialog.Content>
        </AlertDialog.Root>
    </div>
</div>
