<script lang="ts">
    import { goto } from '$app/navigation'
    import { Button } from '$lib/components/ui/button'
    import * as Dialog from '$lib/components/ui/dialog'
    import { Input } from '$lib/components/ui/input'
    import { Label } from '$lib/components/ui/label'
    import { Badge } from '$lib/components/ui/badge'
    import * as Select from '$lib/components/ui/select'
    import { AuthType } from '$lib/types'
    import { Plus, Server } from '@lucide/svelte'
    import { toast } from 'svelte-sonner'

    interface McpSource {
        id: string
        name: string
        sourceType: string
        authType: string | null
        config: Record<string, unknown>
        isActive: boolean
    }

    interface ManifestInfo {
        toolCount: number
        resourceCount: number
    }

    let {
        sources = [] as McpSource[],
        manifestBySourceType = {} as Record<string, ManifestInfo>,
    }: { sources: McpSource[]; manifestBySourceType: Record<string, ManifestInfo> } = $props()

    type ProbeResult = {
        ok: boolean
        serverName: string | null
        serverVersion: string | null
        toolCount: number | null
        resourceCount: number | null
        suggestedSourceType: string | null
        oauth: unknown | null
        error?: string
    }

    // Dialog form state
    let dialogOpen = $state(false)
    let name = $state('')
    let endpointUrl = $state('')
    let sourceType = $state('')
    let authType = $state<string>('')
    let bearerToken = $state('')
    let writeToolsEnabled = $state(true)
    let probe = $state<ProbeResult | null>(null)
    let isTesting = $state(false)
    let isCreating = $state(false)

    const canCreate = $derived(
        Boolean(probe?.ok && name.trim() && endpointUrl.trim() && sourceType.trim()),
    )

    function payload(includeSecret = true) {
        return {
            name: name.trim(),
            endpointUrl: endpointUrl.trim(),
            sourceType: sourceType.trim(),
            authType: authType || null,
            bearerToken: includeSecret ? bearerToken : undefined,
            writeToolsEnabled,
        }
    }

    function resetForm() {
        name = ''
        endpointUrl = ''
        sourceType = ''
        authType = ''
        bearerToken = ''
        writeToolsEnabled = true
        probe = null
        isTesting = false
        isCreating = false
    }

    function openDialog() {
        resetForm()
        dialogOpen = true
    }

    async function testConnection() {
        isTesting = true
        probe = null
        try {
            const response = await fetch('/api/remote-mcp/test', {
                method: 'POST',
                headers: { 'content-type': 'application/json' },
                body: JSON.stringify(payload()),
            })
            const body = (await response.json().catch(() => null)) as ProbeResult | null
            if (!response.ok || !body?.ok) {
                throw new Error(body?.error || 'MCP 连接检测失败')
            }
            probe = body
            if (!sourceType && body.suggestedSourceType) sourceType = body.suggestedSourceType
            if (!name && body.serverName) name = body.serverName
            toast.success('MCP 连接测试成功')
        } catch (error) {
            toast.error(error instanceof Error ? error.message : 'MCP 连接检测失败')
        } finally {
            isTesting = false
        }
    }

    async function create() {
        if (!canCreate) return
        isCreating = true
        try {
            const response = await fetch('/api/remote-mcp', {
                method: 'POST',
                headers: { 'content-type': 'application/json' },
                body: JSON.stringify(payload()),
            })
            const body = await response.json().catch(() => null)
            if (!response.ok) throw new Error(body?.message || body?.error || '创建失败')
            toast.success('MCP 服务已创建')
            dialogOpen = false
            resetForm()
            await goto(`/admin/settings/mcp/${body.id}`)
        } catch (error) {
            toast.error(error instanceof Error ? error.message : '创建失败')
        } finally {
            isCreating = false
        }
    }

    function authLabel(authType: string | null): string {
        if (authType === AuthType.BEARER_TOKEN) return 'Bearer'
        if (authType === AuthType.OAUTH) return 'OAuth'
        return '公开'
    }
</script>

<div class="space-y-4">
    <div class="flex items-center justify-between gap-4">
        <div>
            <h2 class="text-xl font-semibold">远程 MCP 服务</h2>
            <p class="text-muted-foreground text-sm">
                连接远程 MCP 服务，自动发现可用工具和资源。
            </p>
        </div>
        <Button onclick={openDialog} class="cursor-pointer">
            <Plus class="h-4 w-4" />
            添加 MCP 服务
        </Button>
    </div>

    {#if sources.length > 0}
        <div class="space-y-2">
            {#each sources as source}
                {@const m = manifestBySourceType[source.sourceType]}
                <button
                    onclick={() => goto(`/admin/settings/mcp/${source.id}`)}
                    class="bg-card hover:bg-accent flex w-full items-center justify-between gap-4 rounded-lg border px-4 py-3 text-left transition-colors">
                    <div class="min-w-0 flex-1 space-y-1">
                        <div class="flex flex-wrap items-center gap-2">
                            <Server class="h-4 w-4 shrink-0" />
                            <span class="font-medium">{source.name}</span>
                            <Badge variant="outline">{source.sourceType}</Badge>
                            <Badge variant={m ? 'secondary' : 'outline'}>
                                {m ? '可用' : '不可用'}
                            </Badge>
                            <Badge variant="outline">{authLabel(source.authType)}</Badge>
                            {#if !source.config.write_tools_enabled}
                                <Badge variant="outline">只读</Badge>
                            {/if}
                        </div>
                        <div class="text-muted-foreground text-xs">
                            {m
                                ? `${m.toolCount} 项工具 · ${m.resourceCount} 项资源`
                                : '尚未发现能力'}
                            {#if !source.isActive}
                                · <span class="text-amber-500">未启用</span>
                            {/if}
                        </div>
                    </div>
                </button>
            {/each}
        </div>
    {:else}
        <div class="rounded-lg border border-dashed py-12 text-center">
            <Server class="text-muted-foreground mx-auto h-8 w-8" />
            <p class="text-muted-foreground mt-3 text-sm">尚未配置远程 MCP 服务。</p>
            <Button variant="outline" onclick={openDialog} class="mt-4 cursor-pointer">
                <Plus class="h-4 w-4" />
                添加第一个 MCP 服务
            </Button>
        </div>
    {/if}
</div>

<Dialog.Root
    open={dialogOpen}
    onOpenChange={(o) => {
        dialogOpen = o
        if (!o) resetForm()
    }}>
    <Dialog.Portal>
        <Dialog.Overlay class="fixed inset-0 z-50 bg-black/50" />
        <Dialog.Content
            class="bg-background fixed top-[50%] left-[50%] z-50 max-h-[85vh] w-full max-w-2xl translate-x-[-50%] translate-y-[-50%] overflow-y-auto rounded-lg border p-6 shadow-lg">
            <Dialog.Header>
                <Dialog.Title>添加远程 MCP 服务</Dialog.Title>
                <Dialog.Description>
                    连接远程 MCP 服务，仅支持 HTTP 或 HTTPS URL。
                </Dialog.Description>
            </Dialog.Header>

            <div class="space-y-5 py-4">
                <div class="space-y-2">
                    <Label for="mcp-name">显示名称</Label>
                    <Input id="mcp-name" bind:value={name} placeholder="Acme MCP" />
                </div>
                <div class="space-y-2">
                    <Label for="mcp-endpoint">端点 URL</Label>
                    <Input
                        id="mcp-endpoint"
                        bind:value={endpointUrl}
                        placeholder="https://example.com/mcp" />
                </div>
                <div class="space-y-2">
                    <Label for="mcp-slug">应用或数据源标识</Label>
                    <Input id="mcp-slug" bind:value={sourceType} placeholder="acme" />
                    <p class="text-muted-foreground text-xs">
                        保存后不可修改。使用 2 至 50 个小写字母、数字、连字符或下划线，并以字母开头。
                    </p>
                </div>
                <div class="space-y-2">
                    <Label for="mcp-auth">登录认证</Label>
                    <Select.Root type="single" bind:value={authType}>
                        <Select.Trigger id="mcp-auth" class="w-full cursor-pointer">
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
                        <Label for="mcp-token">Bearer Token</Label>
                        <Input
                            id="mcp-token"
                            type="password"
                            bind:value={bearerToken}
                            placeholder="粘贴Token" />
                    </div>
                {/if}
                {#if authType === AuthType.OAUTH}
                    <p class="text-muted-foreground rounded-md border p-3 text-sm">
                        创建后，请在编辑页配置 OAuth 并授权管理员访问。
                    </p>
                {/if}
                <label class="flex items-center gap-2 text-sm">
                    <input type="checkbox" bind:checked={writeToolsEnabled} />
                    启用可写工具
                </label>

                {#if probe?.ok}
                    <div class="rounded-md border p-3 text-sm">
                        <div class="flex flex-wrap items-center gap-2">
                            <Badge variant="secondary">已连接</Badge>
                            {#if probe.serverName}<span>{probe.serverName}</span>{/if}
                            {#if probe.serverVersion}<span class="text-muted-foreground"
                                    >v{probe.serverVersion}</span
                                >{/if}
                        </div>
                        <div class="text-muted-foreground mt-2">
                            {probe.toolCount ?? 0} tools · {probe.resourceCount ?? 0} resources
                        </div>
                    </div>
                {/if}
            </div>

            <Dialog.Footer class="flex gap-2">
                <Button variant="outline" onclick={testConnection} disabled={isTesting}
                    >{isTesting ? '正在测试…' : '测试连接'}</Button>
                <Button onclick={create} disabled={!canCreate || isCreating}
                    >{isCreating ? '正在创建…' : '创建'}</Button>
            </Dialog.Footer>
        </Dialog.Content>
    </Dialog.Portal>
</Dialog.Root>
