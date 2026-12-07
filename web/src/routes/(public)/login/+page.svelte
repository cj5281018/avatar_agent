<script lang="ts">
    import { enhance } from '$app/forms'
    import { Button } from '$lib/components/ui/button/index.js'
    import { Input } from '$lib/components/ui/input/index.js'
    import { Label } from '$lib/components/ui/label/index.js'
    import {
        Card,
        CardContent,
        CardDescription,
        CardHeader,
        CardTitle,
    } from '$lib/components/ui/card/index.js'
    import type { ActionData } from './$types.js'
    import googleIcon from '$lib/images/icons/google.svg'
    import oktaIcon from '$lib/images/icons/okta.svg'
    import microsoftIcon from '$lib/images/icons/microsoft.svg'

    export let form: ActionData
    export let data: any

    let loading = false
</script>

<svelte:head>
    <title>登录 - Avatar</title>
</svelte:head>

<Card class="w-full">
    <CardHeader class="text-center">
        <CardTitle class="text-2xl">欢迎登录 Avatar</CardTitle>
        <CardDescription>使用工作账号登录</CardDescription>
    </CardHeader>
    <CardContent>
        {#if data?.success}
            <div class="mb-4 rounded-md bg-green-50 p-4 dark:bg-green-900/50">
                <div class="text-sm text-green-800 dark:text-green-200">
                    {data.success}
                </div>
            </div>
        {/if}

        {#if form?.error || data?.error}
            <div class="bg-destructive/10 mb-4 rounded-md p-4">
                <div class="text-destructive text-sm">
                    {form?.error || data?.error}
                </div>
            </div>
        {/if}

        {#if data?.googleAuthEnabled || data?.oktaAuthEnabled || data?.entraAuthEnabled}
            <div class="flex flex-col gap-2">
                {#if data?.googleAuthEnabled}
                    <Button
                        variant="outline"
                        class="w-full cursor-pointer gap-2"
                        href="/auth/google">
                        <img src={googleIcon} alt="Google" class="h-4 w-4" />
                        使用 Google 登录
                    </Button>
                {/if}

                {#if data?.oktaAuthEnabled}
                    <Button variant="outline" class="w-full cursor-pointer gap-2" href="/auth/okta">
                        <img src={oktaIcon} alt="Okta" class="h-4 w-4" />
                        使用 Okta 登录
                    </Button>
                {/if}

                {#if data?.entraAuthEnabled}
                    <Button
                        variant="outline"
                        class="w-full cursor-pointer gap-2"
                        href="/auth/entra">
                        <img src={microsoftIcon} alt="Microsoft" class="h-4 w-4" />
                        使用 Microsoft 登录
                    </Button>
                {/if}
            </div>

            {#if data?.passwordAuthEnabled}
                <div class="relative my-6">
                    <div class="absolute inset-0 flex items-center">
                        <span class="w-full border-t"></span>
                    </div>
                    <div class="relative flex justify-center text-xs uppercase">
                        <span class="bg-card text-muted-foreground px-2">或</span>
                    </div>
                </div>
            {/if}
        {/if}

        {#if data?.passwordAuthEnabled}
            <form
                method="POST"
                use:enhance={() => {
                    loading = true
                    return async ({ result, update }) => {
                        if (result.type !== 'redirect') {
                            loading = false
                        }
                        await update()
                    }
                }}
                class="space-y-4">
                <div class="space-y-2">
                    <Label for="email">用户名</Label>
                    <Input
                        id="email"
                        name="email"
                        type="text"
                        autocomplete="username"
                        placeholder="请输入用户名（如 manager、bob）"
                        class="bg-transparent"
                        value={form?.email ?? ''}
                        required
                        disabled={loading} />
                    <p class="text-muted-foreground text-xs">也可使用完整邮箱登录。</p>
                </div>

                <div class="space-y-2">
                    <Label for="password">密码</Label>
                    <Input
                        id="password"
                        name="password"
                        type="password"
                        class="bg-transparent"
                        placeholder="请输入密码"
                        required
                        disabled={loading} />
                </div>

                <Button type="submit" class="w-full" disabled={loading}>
                    {loading ? '正在登录…' : '登录'}
                </Button>
            </form>

            <div class="mt-6 text-center text-sm">
                <span class="text-muted-foreground">还没有账号？</span>
                <a href="/signup" class="text-foreground hover:text-foreground/80 font-medium">
                    注册
                </a>
            </div>
        {/if}
    </CardContent>
</Card>
