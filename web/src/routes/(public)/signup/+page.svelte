<script lang="ts">
    import { enhance } from '$app/forms'
    import { Button } from '$lib/components/ui/button/index.js'
    import { Input } from '$lib/components/ui/input/index.js'
    import { Label } from '$lib/components/ui/label/index.js'
    import { type PageProps } from './$types'
    import {
        Card,
        CardContent,
        CardDescription,
        CardHeader,
        CardTitle,
    } from '$lib/components/ui/card/index.js'

    const { data, form }: PageProps = $props()

    let loading = $state(false)
</script>

<svelte:head>
    <title>{data.isFirstUser ? '初始化 - Avatar' : '注册 - Avatar'}</title>
</svelte:head>

<Card class="w-full">
    <CardHeader class="text-center">
        {#if data.isFirstUser}
            <CardTitle class="text-xl">创建 Avatar 管理员账号</CardTitle>
            <CardDescription>设置首个管理员账号以初始化工作台</CardDescription>
        {:else}
            <CardTitle class="text-2xl">创建 Avatar 账号</CardTitle>
            <CardDescription>使用用户名或工作邮箱注册</CardDescription>
        {/if}
    </CardHeader>
    <CardContent>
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
            {#if form?.error}
                <div class="bg-destructive/10 rounded-md p-4">
                    <div class="text-destructive text-sm">
                        {form.error}
                    </div>
                </div>
            {/if}

            <div class="space-y-2">
                <Label for="email">用户名</Label>
                <Input
                    id="email"
                    name="email"
                    type="text"
                    autocomplete="username"
                    placeholder="请输入用户名"
                    class="bg-transparent"
                    value={form?.email ?? ''}
                    required
                    disabled={loading} />
                <p class="text-muted-foreground text-xs">也可填写完整邮箱。若注册用户名 admin，请使用 admin@example.test 登录。</p>
            </div>

            <div class="space-y-2">
                <Label for="password">密码</Label>
                <Input
                    id="password"
                    name="password"
                    type="password"
                    placeholder="设置密码"
                    class="bg-transparent"
                    required
                    disabled={loading} />
                <p class="text-muted-foreground text-xs">8 到 128 个字符</p>
            </div>

            <div class="space-y-2">
                <Label for="confirmPassword">确认密码</Label>
                <Input
                    id="confirmPassword"
                    name="confirmPassword"
                    type="password"
                    placeholder="再次输入密码"
                    class="bg-transparent"
                    required
                    disabled={loading} />
            </div>

            <Button type="submit" class="w-full cursor-pointer" disabled={loading}>
                {#if loading}
                    {data.isFirstUser ? '正在创建管理员账号…' : '正在创建账号…'}
                {:else}
                    {data.isFirstUser ? '创建管理员账号' : '创建账号'}
                {/if}
            </Button>
        </form>

        <div class="mt-6 text-center text-sm">
            <span class="text-muted-foreground">已有账号？</span>
            <a href="/login" class="text-foreground hover:text-foreground/80 font-medium">
                登录
            </a>
        </div>
    </CardContent>
</Card>
