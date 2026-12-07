<script lang="ts">
    import { Button } from '$lib/components/ui/button'
    import { openHr } from '$lib/hr-entry'
    import type { PageProps } from './$types'

    let { data }: PageProps = $props()
    let opening = $state(false)
    let message = $state('')

    async function launch(target: 'me' | 'approvals') {
        opening = true
        message = ''
        try {
            await openHr(target)
        } catch (cause) {
            message = cause instanceof Error ? cause.message : '暂时无法打开部门应用。'
        } finally {
            opening = false
        }
    }
</script>

<svelte:head><title>部门应用 - Avatar</title></svelte:head>

<main class="mx-auto w-full max-w-6xl space-y-6 px-4 py-6 sm:px-8 sm:py-10">
    <h1 class="text-2xl font-semibold tracking-tight sm:text-3xl">部门应用</h1>
    {#if message}<p class="text-destructive text-sm" role="alert">{message}</p>{/if}
    {#if !data.available}
        <p class="text-muted-foreground" role="status">暂时无法读取部门目录，请稍后重试。</p>
    {:else if !data.plugins.length}
        <p class="text-muted-foreground">暂无已接入的部门应用。</p>
    {:else}
        {#if !data.employeeReady}
            <p class="text-muted-foreground text-sm" role="status">员工身份暂不可用，请联系管理员核对人员目录。</p>
        {/if}
        <div class="grid gap-4 md:grid-cols-2">
            {#each data.plugins as plugin (plugin.id)}
                <article class="bg-card border-border space-y-3 rounded-xl border p-5 shadow-xs">
                    <div class="flex items-center justify-between gap-3">
                        <h2 class="font-semibold">{plugin.displayName}</h2>
                        <span class="text-muted-foreground text-xs">版本 {plugin.version}</span>
                    </div>
                    <p class="text-muted-foreground text-sm">
                        {plugin.actionCount} 项可用工具 · {plugin.skills.length ? '已挂载 SOP Skill' : '暂无可用 SOP Skill'}
                    </p>
                    {#if plugin.webEntry}
                        <div class="flex flex-wrap gap-2">
                            {#if plugin.id === 'hr' && plugin.webEntry === '/web/me'}
                                <Button disabled={!data.employeeReady || opening} onclick={() => launch('me')}>进入我的假勤</Button>
                                {#if data.canApprove}
                                    <Button variant="outline" disabled={!data.employeeReady || opening}
                                        onclick={() => launch('approvals')}>处理待审批</Button>
                                {/if}
                            {:else}
                                <Button href={plugin.webEntry}>打开应用</Button>
                            {/if}
                        </div>
                    {/if}
                </article>
            {/each}
        </div>
    {/if}
</main>
