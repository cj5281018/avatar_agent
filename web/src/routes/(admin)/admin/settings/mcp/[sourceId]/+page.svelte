<script lang="ts">
    import { goto, invalidateAll } from '$app/navigation'
    import { page } from '$app/state'
    import { Button } from '$lib/components/ui/button'
    import {
        Card,
        CardContent,
        CardDescription,
        CardHeader,
        CardTitle,
    } from '$lib/components/ui/card'
    import { Input } from '$lib/components/ui/input'
    import { Label } from '$lib/components/ui/label'
    import { Badge } from '$lib/components/ui/badge'
    import * as Select from '$lib/components/ui/select'
    import * as Tooltip from '$lib/components/ui/tooltip'
    import OAuthClientConfigDialog from '$lib/components/oauth-integrations/oauth-client-config-dialog.svelte'
    import { AuthType } from '$lib/types'
    import { RefreshCw } from '@lucide/svelte'
    import { toast } from 'svelte-sonner'
    import type { PageProps } from './$types'

    let { data }: PageProps = $props()
    const source = $derived(data.source)

    const initialName = data.source.name
    const initialEndpointUrl = String(
        (data.source.config as Record<string, unknown>).endpoint_url ?? '',
    )
    const initialAuthType: string = data.source.authType ?? ''
    const initialWriteToolsEnabled =
        (data.source.config as Record<string, unknown>).write_tools_enabled !== false

    let name = $state(initialName)
    let endpointUrl = $state(initialEndpointUrl)
    let authType = $state<string>(initialAuthType)
    let bearerToken = $state('')
    let writeToolsEnabled = $state(initialWriteToolsEnabled)
    let isTesting = $state(false)
    let isSaving = $state(false)
    let isDeleting = $state(false)
    let oauthDialogOpen = $state(false)
    let probeSummary = $state<string | null>(null)

    const hasChanges = $derived(
        name !== initialName ||
            endpointUrl !== initialEndpointUrl ||
            authType !== initialAuthType ||
            writeToolsEnabled !== initialWriteToolsEnabled ||
            Boolean(bearerToken),
    )

    function payload(includeSecret = true) {
        return {
            name: name.trim(),
            sourceType: source.sourceType,
            endpointUrl: endpointUrl.trim(),
            authType: authType || null,
            bearerToken: includeSecret ? bearerToken : undefined,
            sourceId: source.id,
            writeToolsEnabled,
        }
    }

    async function testConnection() {
        isTesting = true
        probeSummary = null
        try {
            const response = await fetch('/api/remote-mcp/test', {
                method: 'POST',
                headers: { 'content-type': 'application/json' },
                body: JSON.stringify(payload(!!bearerToken)),
            })
            const body = await response.json().catch(() => null)
            if (!response.ok || !body?.ok) throw new Error(body?.error || '检测失败')
            probeSummary = `${body.toolCount ?? 0} tools · ${body.resourceCount ?? 0} resources`
            toast.success('MCP 连接已刷新')
            // Re-fetch page data to show the Connector Manager's updated manifest
            await invalidateAll()
            probeSummary = null
        } catch (error) {
            toast.error(error instanceof Error ? error.message : '检测失败')
        } finally {
            isTesting = false
        }
    }

    async function save() {
        if (!hasChanges) return
        isSaving = true
        try {
            const response = await fetch(`/api/remote-mcp/${source.id}`, {
                method: 'PUT',
                headers: { 'content-type': 'application/json' },
                body: JSON.stringify(payload(!!bearerToken)),
            })
            const body = await response.json().catch(() => null)
            if (!response.ok) throw new Error(body?.message || body?.error || '保存失败')
            bearerToken = ''
            toast.success('MCP 服务已更新')
            await invalidateAll()
            probeSummary = null
        } catch (error) {
            toast.error(error instanceof Error ? error.message : '保存失败')
        } finally {
            isSaving = false
        }
    }

    async function startOAuth() {
        const returnTo = encodeURIComponent(page.url.pathname)
        window.location.href = `/api/oauth/start?source_id=${source.id}&flow=org_source&return_to=${returnTo}`
    }

    async function deleteSource() {
        if (
            !confirm(
                `Delete ${source.name}? This permanently removes the connection and all stored credentials.`,
            )
        )
            return
        isDeleting = true
        try {
            const response = await fetch(`/api/remote-mcp/${source.id}`, { method: 'DELETE' })
            const body = await response.json().catch(() => null)
            if (!response.ok) throw new Error(body?.message || body?.error || '删除失败')
            toast.success('MCP 服务已删除')
            await goto('/admin/settings/mcp')
        } catch (error) {
            toast.error(error instanceof Error ? error.message : '删除失败')
        } finally {
            isDeleting = false
        }
    }
</script>

<svelte:head><title>{source.name} - 远程 MCP 服务 - Avatar</title></svelte:head>

<div class="h-full overflow-y-auto p-6 py-8 pb-24">
    <div class="mx-auto max-w-screen-md space-y-6">
        <div>
            <h1 class="text-3xl font-bold tracking-tight">编辑远程 MCP 服务</h1>
            <p class="text-muted-foreground mt-2">
                {source.name} · <code>{source.sourceType}</code>
            </p>
        </div>

        <Card>
            <CardHeader>
                <div class="flex items-start justify-between gap-4">
                    <div>
                        <CardTitle>连接</CardTitle>
                    </div>
                    <div class="flex shrink-0 items-center gap-2 text-sm">
                        <Badge variant={data.manifest.available ? 'secondary' : 'outline'}>
                            {data.manifest.available ? '可用' : '不可用'}
                        </Badge>
                        {#if probeSummary}
                            <span class="text-muted-foreground">{probeSummary}</span>
                        {:else}
                            <span class="text-muted-foreground">
                                {data.manifest.toolCount} tools · {data.manifest.resourceCount}{' '}
                                项资源
                            </span>
                        {/if}
                        <Tooltip.Root>
                            <Tooltip.Trigger>
                                <Button
                                    variant="ghost"
                                    size="sm"
                                    onclick={testConnection}
                                    disabled={isTesting}
                                    class="cursor-pointer">
                                    <RefreshCw
                                        class="h-3.5 w-3.5 {isTesting ? 'animate-spin' : ''}" />
                                </Button>
                            </Tooltip.Trigger>
                            <Tooltip.Content side="bottom">刷新</Tooltip.Content>
                        </Tooltip.Root>
                    </div>
                </div>
            </CardHeader>
            <CardContent class="space-y-5">
                <div class="space-y-2">
                    <Label for="name">显示名称</Label>
                    <Input id="name" bind:value={name} />
                </div>
                <div class="space-y-2">
                    <Label for="slug">应用或数据源标识</Label>
                    <Input id="slug" value={source.sourceType} disabled />
                </div>
                <div class="space-y-2">
                    <Label for="endpoint">端点 URL</Label>
                    <Input id="endpoint" bind:value={endpointUrl} />
                </div>
                <div class="space-y-2">
                    <Label for="auth">登录认证</Label>
                    <Select.Root type="single" bind:value={authType}>
                        <Select.Trigger id="auth" class="w-full cursor-pointer">
                            {authType === AuthType.BEARER_TOKEN
                                ? '共享 Bearer Token'
                                : authType === AuthType.OAUTH
                                  ? '按用户进行 OAuth 授权'
                                  : '公开，无需凭据'}
                        </Select.Trigger>
                        <Select.Content>
                            <Select.Item value="" class="cursor-pointer"
                                >公开，无需凭据</Select.Item>
                            <Select.Item value={AuthType.BEARER_TOKEN} class="cursor-pointer"
                                >共享 Bearer Token</Select.Item>
                            <Select.Item value={AuthType.OAUTH} class="cursor-pointer"
                                >按用户进行 OAuth 授权</Select.Item>
                        </Select.Content>
                    </Select.Root>
                </div>
                {#if authType === AuthType.BEARER_TOKEN}
                    <div class="space-y-2">
                        <Label for="token">更换 Bearer Token</Label>
                        <Input
                            id="token"
                            type="password"
                            bind:value={bearerToken}
                            placeholder="留空以保留现有Token" />
                    </div>
                {/if}
                <label class="flex items-center gap-2 text-sm">
                    <input type="checkbox" bind:checked={writeToolsEnabled} />
                    启用可写工具
                </label>
                <div class="flex flex-wrap items-center gap-2">
                    <Button
                        onclick={save}
                        disabled={!hasChanges || isSaving}
                        class="cursor-pointer">
                        {isSaving ? '正在保存…' : '保存'}
                    </Button>
                    <Button
                        variant="destructive"
                        onclick={deleteSource}
                        disabled={isDeleting}
                        class="cursor-pointer">
                        {isDeleting ? '正在删除…' : '删除'}
                    </Button>
                </div>
            </CardContent>
        </Card>

        {#if authType === AuthType.OAUTH}
            <Card>
                <CardHeader>
                    <CardTitle>OAuth</CardTitle>
                    <CardDescription
                        >此连接的 OAuth 设置： <code>{data.oauth.provider}</code
                        >.</CardDescription>
                </CardHeader>
                <CardContent class="space-y-4">
                    <div class="flex flex-wrap items-center gap-2 text-sm">
                        <Badge variant={data.oauth.configured ? 'secondary' : 'outline'}
                            >{data.oauth.configured
                                ? 'OAuth 已配置'
                                : 'OAuth 未配置'}</Badge>
                        <span>使用受保护的工具前，每位用户须单独授权。</span>
                    </div>
                    <div class="flex flex-wrap gap-2">
                        <Button variant="outline" onclick={() => (oauthDialogOpen = true)}
                            >{data.oauth.configured
                                ? '编辑 OAuth 设置'
                                : '添加 OAuth 设置'}</Button>
                        <Button onclick={startOAuth} disabled={!data.oauth.configured}
                            >授权管理员访问</Button>
                    </div>
                </CardContent>
            </Card>
        {/if}
    </div>
</div>

<OAuthClientConfigDialog
    open={oauthDialogOpen}
    provider={data.oauth.provider}
    displayName={`${source.name} MCP`}
    configured={data.oauth.configured}
    registrationRequiresInitialAccessToken={data.oauth.registrationRequiresInitialAccessToken}
    config={data.oauth.config}
    onSaved={() => (oauthDialogOpen = false)}
    onCancel={() => (oauthDialogOpen = false)} />
