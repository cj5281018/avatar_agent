<script lang="ts">
    import {
        Card,
        CardContent,
        CardDescription,
        CardHeader,
        CardTitle,
    } from '$lib/components/ui/card/index.js'
    import { Button } from '$lib/components/ui/button/index.js'

    async function logout() {
        await fetch('/logout', {
            method: 'POST',
        })
        window.location.href = '/login'
    }
</script>

<svelte:head>
    <title>账号待审核 - Avatar</title>
</svelte:head>

<div class="from-background to-muted min-h-screen bg-gradient-to-br">
    <div class="flex min-h-screen items-center justify-center p-4">
        <div class="w-full max-w-md">
            <div class="mb-8 text-center">
                <h1 class="text-foreground text-3xl font-bold">Avatar</h1>
                <p class="text-muted-foreground mt-2">Avatar 内部助手</p>
            </div>

            <Card class="w-full">
                <CardHeader class="text-center">
                    <CardTitle class="text-2xl">账号待审核</CardTitle>
                    <CardDescription>账号正在等待管理员审核</CardDescription>
                </CardHeader>
                <CardContent class="space-y-4 text-center">
                    <div class="rounded-md bg-yellow-50 p-4 dark:bg-yellow-900/50">
                        <div class="text-sm text-yellow-800 dark:text-yellow-200">
                            账号已创建，通过管理员审核后即可使用 Avatar。
                        </div>
                    </div>

                    <p class="text-muted-foreground text-sm">
                        审核通过后，你将收到邮件通知。
                        如有疑问，请联系管理员。
                    </p>

                    <Button onclick={logout} class="w-full">退出登录</Button>
                </CardContent>
            </Card>
        </div>
    </div>
</div>
