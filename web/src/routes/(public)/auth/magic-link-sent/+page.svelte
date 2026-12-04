<script>
    import { page } from '$app/stores'

    $: email = $page.url.searchParams.get('email') || ''
</script>

<svelte:head><title>查收登录邮件 - Avatar</title></svelte:head>

<div class="flex min-h-screen items-center justify-center bg-gray-50">
    <div class="w-full max-w-md space-y-8">
        <div class="text-center">
            <div
                class="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-green-100">
                <svg
                    class="h-6 w-6 text-green-600"
                    fill="none"
                    stroke="currentColor"
                    viewBox="0 0 24 24">
                    <path
                        stroke-linecap="round"
                        stroke-linejoin="round"
                        stroke-width="2"
                        d="M5 13l4 4L19 7" />
                </svg>
            </div>
            <h2 class="mt-6 text-3xl font-bold text-gray-900">请查收邮件</h2>
            <p class="mt-2 text-sm text-gray-600">
                安全登录链接已发送至
                {#if email}
                    <span class="font-medium">{email}</span>
                {:else}
                    你的工作邮箱
                {/if}
            </p>
        </div>

        <div class="rounded-md bg-blue-50 p-4">
            <div class="text-sm text-blue-700">
                <p class="font-medium">如何登录</p>
                <ul class="mt-2 list-inside list-disc space-y-1">
                    <li>请查收邮件 inbox (and spam folder)</li>
                    <li>点击邮件里的「登录」按钮</li>
                    <li>验证成功后将自动登录</li>
                </ul>
            </div>
        </div>

        <div class="space-y-2 text-center">
            <p class="text-sm text-gray-500">登录链接将在 15 分钟后失效。</p>
            <div class="flex justify-center space-x-4">
                <a
                    href="/auth/request-magic-link"
                    class="text-sm text-blue-600 hover:text-blue-500">
                    重新发送链接
                </a>
                <a href="/login" class="text-sm text-blue-600 hover:text-blue-500">
                    返回登录
                </a>
            </div>
        </div>
    </div>
</div>
