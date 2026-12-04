<script>
    import { onMount } from 'svelte'

    let status = 'processing'
    let message = '正在验证登录链接…'

    onMount(() => {
        // This page should redirect automatically via the server load function
        // If we get here, there might be an error
        setTimeout(() => {
            if (status === 'processing') {
                status = 'error'
                message = '登录失败，请重试。'
            }
        }, 5000)
    })
</script>

<svelte:head><title>验证登录链接 - Avatar</title></svelte:head>

<div class="flex min-h-screen items-center justify-center bg-gray-50">
    <div class="w-full max-w-md space-y-8">
        <div class="text-center">
            <h2 class="mt-6 text-3xl font-bold text-gray-900">
                {#if status === 'processing'}
                    正在登录…
                {:else}
                    身份验证失败
                {/if}
            </h2>
            <p class="mt-2 text-sm text-gray-600">
                {message}
            </p>
        </div>

        {#if status === 'processing'}
            <div class="flex justify-center">
                <div class="h-8 w-8 animate-spin rounded-full border-b-2 border-blue-600"></div>
            </div>
        {:else}
            <div class="text-center">
                <a href="/login" class="text-sm text-blue-600 hover:text-blue-500">
                    返回登录
                </a>
            </div>
        {/if}
    </div>
</div>
