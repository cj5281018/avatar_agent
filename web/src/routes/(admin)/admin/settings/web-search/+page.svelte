<script lang="ts">
    import { enhance } from '$app/forms'
    import { Button } from '$lib/components/ui/button'
    import { Input } from '$lib/components/ui/input'
    import { Label } from '$lib/components/ui/label'
    import { Textarea } from '$lib/components/ui/textarea'
    import { Badge } from '$lib/components/ui/badge'
    import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '$lib/components/ui/card'
    import * as Dialog from '$lib/components/ui/dialog'
    import { Loader2 } from '@lucide/svelte'
    import { toast } from 'svelte-sonner'
    import type { PageData } from './$types'
    import {
        WEB_SEARCH_PROVIDER_TYPES,
        WEB_SEARCH_PROVIDER_LABELS,
        WEB_FETCH_PROVIDER_TYPES,
        WEB_FETCH_PROVIDER_LABELS,
        type WebSearchProviderType,
        type WebFetchProviderType,
    } from '$lib/types'
    import exaIcon from '$lib/images/icons/exa.png'
    import serperIcon from '$lib/images/icons/serper.png'
    import braveIcon from '$lib/images/icons/brave.png'
    import firecrawlIcon from '$lib/images/icons/firecrawl.png'

    let { data }: { data: PageData } = $props()

    type ProviderKind = 'search' | 'fetch'
    type ProviderType = WebSearchProviderType | WebFetchProviderType

    interface ProviderFormState {
        id?: string
        kind: ProviderKind
        providerType: ProviderType
        apiKey: string
        baseUrl: string
        hasApiKey: boolean
    }

    interface ProviderMeta {
        description: string
        icon: string
    }

    const emptyForm: ProviderFormState = {
        kind: 'search',
        providerType: 'exa',
        apiKey: '',
        baseUrl: '',
        hasApiKey: false,
    }

    const searchProviderMeta: Record<WebSearchProviderType, ProviderMeta> = {
        exa: {
            description: '提供适合 AI 使用的语义网页搜索与来源发现。',
            icon: exaIcon,
        },
        serper: {
            description: '通过 Serper.dev 快速获取 Google 搜索结果，调用成本较低。',
            icon: serperIcon,
        },
        brave: {
            description: '通过 Brave Search API 搜索覆盖广泛的独立网页索引。',
            icon: braveIcon,
        },
    }

    const fetchProviderMeta: Record<WebFetchProviderType, ProviderMeta> = {
        exa: {
            description: '适合已使用 Exa 的团队，通过 Exa 获取网页内容。',
            icon: exaIcon,
        },
        firecrawl: {
            description: '抓取网页内容并提取 Markdown。',
            icon: firecrawlIcon,
        },
    }

    let dialogOpen = $state(false)
    let editMode = $state(false)
    let formState = $state<ProviderFormState>({ ...emptyForm })
    let isSubmitting = $state(false)

    function enhanceWithToast() {
        return async ({ result, update }: { result: any; update: () => Promise<void> }) => {
            await update()
            if (result.type === 'success') {
                toast.success(result.data?.message || '操作成功')
            } else if (result.type === 'failure') {
                toast.error(result.data?.error || '操作失败，请重试')
            }
        }
    }

    function enhanceDialogForm() {
        isSubmitting = true
        return async ({ result, update }: { result: any; update: () => Promise<void> }) => {
            await update()
            isSubmitting = false
            if (result.type === 'success') {
                dialogOpen = false
                toast.success(result.data?.message || '操作成功')
            } else if (result.type === 'failure') {
                toast.error(result.data?.error || '操作失败，请重试')
            }
        }
    }

    let searchProviderByType = $derived(
        Object.fromEntries(
            WEB_SEARCH_PROVIDER_TYPES.map((type) => [
                type,
                data.searchProviders.find((provider) => provider.providerType === type) ?? null,
            ]),
        ) as Record<WebSearchProviderType, (typeof data.searchProviders)[0] | null>,
    )

    let fetchProviderByType = $derived(
        Object.fromEntries(
            WEB_FETCH_PROVIDER_TYPES.map((type) => [
                type,
                data.fetchProviders.find((provider) => provider.providerType === type) ?? null,
            ]),
        ) as Record<WebFetchProviderType, (typeof data.fetchProviders)[0] | null>,
    )

    function baseUrl(config: Record<string, unknown>): string | null {
        return typeof config.baseUrl === 'string' && config.baseUrl ? config.baseUrl : null
    }

    function providerLabel(kind: ProviderKind, providerType: ProviderType): string {
        return kind === 'search'
            ? WEB_SEARCH_PROVIDER_LABELS[providerType as WebSearchProviderType]
            : WEB_FETCH_PROVIDER_LABELS[providerType as WebFetchProviderType]
    }

    function providerDescription(kind: ProviderKind, providerType: ProviderType): string {
        return kind === 'search'
            ? searchProviderMeta[providerType as WebSearchProviderType].description
            : fetchProviderMeta[providerType as WebFetchProviderType].description
    }

    function dialogAction(): string {
        if (formState.kind === 'search') return editMode ? '?/editSearchProvider' : '?/addSearchProvider'
        return editMode ? '?/editFetchProvider' : '?/addFetchProvider'
    }

    function openSetupDialog(kind: ProviderKind, providerType: ProviderType) {
        editMode = false
        formState = {
            ...emptyForm,
            kind,
            providerType,
        }
        dialogOpen = true
    }

    function openEditDialog(
        kind: ProviderKind,
        provider: (typeof data.searchProviders)[0] | (typeof data.fetchProviders)[0],
    ) {
        editMode = true
        formState = {
            id: provider.id,
            kind,
            providerType: provider.providerType as ProviderType,
            apiKey: '',
            baseUrl: baseUrl(provider.config) || '',
            hasApiKey: provider.hasApiKey,
        }
        dialogOpen = true
    }
</script>

<svelte:head><title>联网搜索 - Avatar</title></svelte:head>

<div class="h-full overflow-y-auto p-6 py-8 pb-24">
    <div class="mx-auto max-w-screen-lg space-y-8">
        <div>
            <h1 class="text-3xl font-bold tracking-tight">联网搜索</h1>
            <p class="text-muted-foreground mt-2">
                配置智能体使用的网页搜索、网页读取服务及 URL 访问规则。
            </p>
        </div>

        <section class="space-y-4">
            <h2 class="text-xl font-semibold">搜索服务商</h2>
            <div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {#each WEB_SEARCH_PROVIDER_TYPES as type}
                    {@const provider = searchProviderByType[type]}
                    {@const meta = searchProviderMeta[type]}
                    <Card class="group/card">
                        <CardHeader class="pb-2">
                            <div class="flex items-center gap-3">
                                <div
                                    class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200/70 bg-white/95 shadow-sm">
                                    <img
                                        src={meta.icon}
                                        alt={WEB_SEARCH_PROVIDER_LABELS[type]}
                                        class="h-7 w-7 object-contain" />
                                </div>
                                <div class="min-w-0 flex-1">
                                    <div class="flex flex-wrap items-center gap-2">
                                        <span class="text-base leading-tight font-semibold">
                                            {WEB_SEARCH_PROVIDER_LABELS[type]}
                                        </span>
                                        {#if provider}
                                            <Badge
                                                variant="secondary"
                                                class="border-green-200 bg-green-50 text-green-700 dark:border-green-800 dark:bg-green-950 dark:text-green-400">
                                                <span
                                                    class="mr-1 inline-block h-1.5 w-1.5 rounded-full bg-green-500"
                                                ></span>
                                                已连接
                                            </Badge>
                                            {#if provider.isCurrent}<Badge>当前使用</Badge>{/if}
                                        {/if}
                                    </div>
                                </div>
                            </div>
                        </CardHeader>
                        <CardContent class="flex-1 space-y-2">
                            <CardDescription>{meta.description}</CardDescription>
                            {#if provider && baseUrl(provider.config)}
                                <div class="text-sm">
                                    <span class="text-muted-foreground">Base URL:</span>
                                    {baseUrl(provider.config)}
                                </div>
                            {/if}
                        </CardContent>
                        <CardFooter class="flex flex-wrap gap-2">
                            {#if provider}
                                <Button
                                    size="sm"
                                    variant="outline"
                                    class="cursor-pointer"
                                    onclick={() => openEditDialog('search', provider)}>
                                    编辑
                                </Button>
                                {#if !provider.isCurrent}
                                    <form
                                        method="POST"
                                        action="?/setCurrentSearchProvider"
                                        use:enhance={enhanceWithToast}>
                                        <input type="hidden" name="id" value={provider.id} />
                                        <Button type="submit" size="sm" class="cursor-pointer">
                                            设为当前服务商
                                        </Button>
                                    </form>
                                {/if}
                                <form
                                    method="POST"
                                    action="?/deleteSearchProvider"
                                    use:enhance={enhanceWithToast}>
                                    <input type="hidden" name="id" value={provider.id} />
                                    <Button
                                        type="submit"
                                        variant="ghost"
                                        size="sm"
                                        class="hover:text-destructive cursor-pointer">
                                        移除
                                    </Button>
                                </form>
                            {:else}
                                <Button
                                    size="sm"
                                    class="cursor-pointer"
                                    onclick={() => openSetupDialog('search', type)}>
                                    连接
                                </Button>
                            {/if}
                        </CardFooter>
                    </Card>
                {/each}
            </div>
        </section>

        <section class="space-y-4">
            <h2 class="text-xl font-semibold">网页读取服务商</h2>
            <div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {#each WEB_FETCH_PROVIDER_TYPES as type}
                    {@const provider = fetchProviderByType[type]}
                    {@const meta = fetchProviderMeta[type]}
                    <Card class="group/card">
                        <CardHeader class="pb-2">
                            <div class="flex items-center gap-3">
                                <div
                                    class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200/70 bg-white/95 shadow-sm">
                                    <img
                                        src={meta.icon}
                                        alt={WEB_FETCH_PROVIDER_LABELS[type]}
                                        class="h-7 w-7 object-contain" />
                                </div>
                                <div class="min-w-0 flex-1">
                                    <div class="flex flex-wrap items-center gap-2">
                                        <span class="text-base leading-tight font-semibold">
                                            {WEB_FETCH_PROVIDER_LABELS[type]}
                                        </span>
                                        {#if provider}
                                            <Badge
                                                variant="secondary"
                                                class="border-green-200 bg-green-50 text-green-700 dark:border-green-800 dark:bg-green-950 dark:text-green-400">
                                                <span
                                                    class="mr-1 inline-block h-1.5 w-1.5 rounded-full bg-green-500"
                                                ></span>
                                                已连接
                                            </Badge>
                                            {#if provider.isCurrent}<Badge>当前使用</Badge>{/if}
                                        {/if}
                                    </div>
                                </div>
                            </div>
                        </CardHeader>
                        <CardContent class="flex-1 space-y-2">
                            <CardDescription>{meta.description}</CardDescription>
                            {#if provider && baseUrl(provider.config)}
                                <div class="text-sm">
                                    <span class="text-muted-foreground">Base URL:</span>
                                    {baseUrl(provider.config)}
                                </div>
                            {/if}
                        </CardContent>
                        <CardFooter class="flex flex-wrap gap-2">
                            {#if provider}
                                <Button
                                    size="sm"
                                    variant="outline"
                                    class="cursor-pointer"
                                    onclick={() => openEditDialog('fetch', provider)}>
                                    编辑
                                </Button>
                                {#if !provider.isCurrent}
                                    <form
                                        method="POST"
                                        action="?/setCurrentFetchProvider"
                                        use:enhance={enhanceWithToast}>
                                        <input type="hidden" name="id" value={provider.id} />
                                        <Button type="submit" size="sm" class="cursor-pointer">
                                            设为当前服务商
                                        </Button>
                                    </form>
                                {/if}
                                <form
                                    method="POST"
                                    action="?/deleteFetchProvider"
                                    use:enhance={enhanceWithToast}>
                                    <input type="hidden" name="id" value={provider.id} />
                                    <Button
                                        type="submit"
                                        variant="ghost"
                                        size="sm"
                                        class="hover:text-destructive cursor-pointer">
                                        移除
                                    </Button>
                                </form>
                            {:else}
                                <Button
                                    size="sm"
                                    class="cursor-pointer"
                                    onclick={() => openSetupDialog('fetch', type)}>
                                    连接
                                </Button>
                            {/if}
                        </CardFooter>
                    </Card>
                {/each}
            </div>
        </section>

        <Dialog.Root bind:open={dialogOpen}>
            <Dialog.Content class="max-h-[90vh] overflow-y-auto sm:max-w-lg">
                <Dialog.Header>
                    <Dialog.Title>
                        {editMode ? '编辑' : '连接'}
                        {providerLabel(formState.kind, formState.providerType)}
                    </Dialog.Title>
                    <Dialog.Description>
                        {editMode
                            ? `更新${formState.kind === 'search' ? '搜索' : '网页读取'}服务配置`
                            : providerDescription(formState.kind, formState.providerType)}
                    </Dialog.Description>
                </Dialog.Header>

                <form method="POST" action={dialogAction()} use:enhance={enhanceDialogForm} class="space-y-4">
                    {#if editMode}
                        <input type="hidden" name="id" value={formState.id} />
                    {/if}
                    <input type="hidden" name="providerType" value={formState.providerType} />

                    <div class="space-y-2">
                        <Label for="apiKey">API Key {formState.hasApiKey && editMode ? '' : '*'}</Label>
                        <Input
                            id="apiKey"
                            name="apiKey"
                            type="password"
                            bind:value={formState.apiKey}
                            placeholder={formState.hasApiKey && editMode
                                ? '留空以保留现有密钥'
                                : '输入 API Key'}
                            required={!editMode} />
                    </div>

                    <div class="space-y-2">
                        <Label for="baseUrl">Base URL（选填）</Label>
                        <Input
                            id="baseUrl"
                            name="baseUrl"
                            bind:value={formState.baseUrl}
                            placeholder="服务商默认配置" />
                    </div>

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

        <section class="space-y-4">
            <div>
                <h2 class="text-xl font-semibold">URL 阻止列表</h2>
            </div>
            <Card>
                <CardHeader>
                    <CardTitle>网页访问策略</CardTitle>
                    <CardDescription>
                        支持按完整域名、通配域名（如 *.example.com）或 HTTP(S) URL 前缀阻止访问。
                    </CardDescription>
                </CardHeader>
                <CardContent>
                    <form method="POST" action="?/savePolicy" use:enhance={enhanceWithToast} class="space-y-4">
                        <div class="space-y-1.5">
                            <Label for="blocklist">阻止规则</Label>
                            <Textarea
                                id="blocklist"
                                name="blocklist"
                                rows={8}
                                value={data.blocklist.join('\n')}
                                placeholder={'example.com\n*.example.com\nhttps://example.com/private'} />
                        </div>
                        <Button type="submit" class="cursor-pointer">保存策略</Button>
                    </form>
                </CardContent>
            </Card>
        </section>
    </div>
</div>
