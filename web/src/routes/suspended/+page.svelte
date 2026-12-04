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
    <title>账号已停用 - Avatar</title>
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
                    <CardTitle class="text-2xl">账号已停用</CardTitle>
                    <CardDescription>账号已被停用</CardDescription>
                </CardHeader>
                <CardContent class="space-y-4 text-center">
                    <div class="bg-destructive/10 rounded-md p-4">
                        <div class="text-destructive text-sm">
                            管理员已停用你的账号，当前无法访问 Avatar。
                        </div>
                    </div>

                    <p class="text-muted-foreground text-sm">
                        如需了解账号状态，请联系管理员。
                    </p>

                    <Button onclick={logout} class="w-full">退出登录</Button>
                </CardContent>
            </Card>
        </div>
    </div>
</div>
