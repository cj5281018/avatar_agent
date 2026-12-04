<script lang="ts">
    import { onMount } from 'svelte'

    let { data } = $props()

    onMount(() => {
        try {
            const ch = new BroadcastChannel('omni-user-auth')
            ch.postMessage({
                type: 'omni:user-auth-result',
                ok: data.ok,
                sourceId: data.sourceId,
                approvalId: data.approvalId,
                message: data.message,
            })
            ch.close()
        } catch {}
        setTimeout(() => {
            try {
                window.close()
            } catch {}
        }, 1000)
    })
</script>

<svelte:head><title>OAuth 授权结果 - Avatar</title></svelte:head>

<main class="flex min-h-screen items-center justify-center p-8 text-center">
    <p class="text-muted-foreground text-sm">
        {data.ok ? '授权已完成。' : '授权失败。'} 可以关闭此窗口。
        {#if !data.ok && data.message}<span class="block">详细原因：{data.message}</span>{/if}
    </p>
</main>
