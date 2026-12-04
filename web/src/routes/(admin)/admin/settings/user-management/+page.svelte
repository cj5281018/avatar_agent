<script lang="ts">
    import { enhance } from '$app/forms'
    import { invalidateAll } from '$app/navigation'
    import * as Dialog from '$lib/components/ui/dialog'
    import * as AlertDialog from '$lib/components/ui/alert-dialog'
    import * as Tooltip from '$lib/components/ui/tooltip'
    import { Button } from '$lib/components/ui/button'
    import { copyTextToClipboard } from '$lib/utils'
    import { Input } from '$lib/components/ui/input'
    import { Label } from '$lib/components/ui/label'
    import { Badge } from '$lib/components/ui/badge'
    import { toast } from 'svelte-sonner'
    import { formatDate as formatDateOnly } from '$lib/utils/datetime'
    import type { PageData, ActionData } from './$types'
    import { Plus, Pencil, Key, Power, Trash2, Search } from '@lucide/svelte'

    let { data, form }: { data: PageData; form: ActionData } = $props()

    let showCreateDialog = $state(false)
    let showEditDialog = $state(false)
    let showDeleteDialog = $state(false)
    let showPasswordDialog = $state(false)
    let isSubmitting = $state(false)
    let searchQuery = $state(data.searchQuery || '')

    let generatedPassword = $state('')
    let passwordUserEmail = $state('')

    let createForm = $state({
        email: '',
        role: 'user' as 'admin' | 'user' | 'viewer',
    })

    let editForm = $state({
        userId: '',
        email: '',
        role: 'user' as 'admin' | 'user' | 'viewer',
    })

    let deleteUserId = $state('')
    let deleteUserEmail = $state('')

    function formatDate(date: Date | null) {
        if (!date) return 'N/A'
        return formatDateOnly(date, data.user.configuration)
    }

    function openCreateDialog() {
        createForm = {
            email: '',
            role: 'user',
        }
        showCreateDialog = true
    }

    function openEditDialog(user: any) {
        editForm = {
            userId: user.id,
            email: user.email,
            role: user.role,
        }
        showEditDialog = true
    }

    function openDeleteDialog(user: any) {
        deleteUserId = user.id
        deleteUserEmail = user.email
        showDeleteDialog = true
    }

    async function copyPassword() {
        try {
            await copyTextToClipboard(generatedPassword)
            toast.success('密码已复制')
        } catch (err) {
            toast.error('复制密码失败')
        }
    }

    $effect(() => {
        if (form?.success) {
            isSubmitting = false
            if (form.action === 'createUser' && form.password) {
                showCreateDialog = false
                generatedPassword = form.password
                passwordUserEmail = form.email || ''
                showPasswordDialog = true
                toast.success('用户已创建')
            } else if (form.action === 'resetPassword' && form.password) {
                generatedPassword = form.password
                passwordUserEmail = form.email || ''
                showPasswordDialog = true
                toast.success('密码已重置')
            } else if (form.action === 'updateUser') {
                showEditDialog = false
                toast.success('用户信息已更新')
            } else if (form.action === 'deleteUser') {
                showDeleteDialog = false
                toast.success('用户已删除')
            } else if (form.action === 'toggleActive') {
                toast.success(form.message || '用户状态已更新')
            }
            invalidateAll()
        } else if (form?.error) {
            isSubmitting = false
            toast.error(form.error)
        }
    })
</script>

<svelte:head><title>用户管理 - Avatar</title></svelte:head>

<div class="h-full overflow-y-auto p-6 py-8 pb-24">
    <div class="mx-auto max-w-screen-lg space-y-8">
        <div class="flex items-center justify-between">
            <div>
                <h1 class="text-3xl font-bold tracking-tight">用户管理</h1>
                <p class="text-muted-foreground mt-2">
                    管理用户账号与权限
                </p>
            </div>
            <Button onclick={openCreateDialog} class="cursor-pointer">
                <Plus />
                添加用户
            </Button>
        </div>

        <div class="space-y-3">
            <form method="GET" class="relative max-w-md">
                <Search
                    class="text-muted-foreground pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2" />
                <Input
                    type="search"
                    name="search"
                    placeholder="按邮箱搜索用户…"
                    value={searchQuery}
                    class="bg-card pl-9" />
            </form>

            <div class="ring-border overflow-hidden rounded-lg shadow ring-1">
                <table class="divide-border min-w-full divide-y">
                    <thead class="bg-muted/50">
                        <tr>
                            <th class="text-foreground px-6 py-3 text-left text-sm font-semibold"
                                >邮箱</th>
                            <th class="text-foreground px-6 py-3 text-left text-sm font-semibold"
                                >角色</th>
                            <th class="text-foreground px-6 py-3 text-left text-sm font-semibold"
                                >状态</th>
                            <th class="text-foreground px-6 py-3 text-left text-sm font-semibold"
                                >创建时间</th>
                            <th class="text-foreground px-6 py-3 text-right text-sm font-semibold"
                            ></th>
                        </tr>
                    </thead>
                    <tbody class="divide-border bg-card divide-y">
                        {#each data.users as user}
                            <tr class="group">
                                <td class="px-6 py-4">
                                    <div class="text-foreground text-sm font-medium">
                                        {user.email}
                                    </div>
                                    {#if user.mustChangePassword}
                                        <Badge variant="outline" class="mt-1 text-xs"
                                            >需修改密码</Badge>
                                    {/if}
                                </td>
                                <td class="text-muted-foreground px-6 py-4 text-sm capitalize">
                                    {user.role === 'admin' ? '管理员' : user.role === 'viewer' ? '访客' : '用户'}
                                </td>
                                <td class="px-6 py-4 text-sm">
                                    <Badge
                                        variant={user.isActive ? 'secondary' : 'destructive'}
                                        class={user.isActive
                                            ? 'border-green-200 bg-green-100 text-green-800 dark:border-green-800 dark:bg-green-900/20 dark:text-green-400'
                                            : ''}>
                                        {user.isActive ? '已启用' : '未启用'}
                                    </Badge>
                                </td>
                                <td class="text-muted-foreground px-6 py-4 text-sm">
                                    {formatDate(user.createdAt)}
                                </td>
                                <td class="px-6 py-4 text-right text-sm">
                                    <div
                                        class="flex justify-end gap-1 opacity-0 transition-opacity group-hover:opacity-100">
                                        <Tooltip.Provider delayDuration={300}>
                                            <Tooltip.Root>
                                                <Tooltip.Trigger>
                                                    <Button
                                                        variant="ghost"
                                                        size="icon"
                                                        class="h-8 w-8 cursor-pointer"
                                                        onclick={() => openEditDialog(user)}>
                                                        <Pencil class="h-4 w-4" />
                                                    </Button>
                                                </Tooltip.Trigger>
                                                <Tooltip.Content>
                                                    <p>编辑用户</p>
                                                </Tooltip.Content>
                                            </Tooltip.Root>
                                        </Tooltip.Provider>

                                        <Tooltip.Provider delayDuration={300}>
                                            <Tooltip.Root>
                                                <Tooltip.Trigger>
                                                    {#if user.id === data.user.id}
                                                        <Button
                                                            type="button"
                                                            variant="ghost"
                                                            size="icon"
                                                            class="h-8 w-8 cursor-pointer"
                                                            disabled>
                                                            <Key class="h-4 w-4" />
                                                        </Button>
                                                    {:else}
                                                        <form
                                                            method="POST"
                                                            action="?/resetPassword"
                                                            use:enhance={() => {
                                                                isSubmitting = true
                                                                return async ({ update }) => {
                                                                    await update()
                                                                }
                                                            }}>
                                                            <input
                                                                type="hidden"
                                                                name="userId"
                                                                value={user.id} />
                                                            <Button
                                                                type="submit"
                                                                variant="ghost"
                                                                size="icon"
                                                                class="h-8 w-8 cursor-pointer"
                                                                disabled={isSubmitting}>
                                                                <Key class="h-4 w-4" />
                                                            </Button>
                                                        </form>
                                                    {/if}
                                                </Tooltip.Trigger>
                                                <Tooltip.Content>
                                                    <p>
                                                        {user.id === data.user.id
                                                            ? '请在个人资料中修改自己的密码'
                                                            : '重置密码'}
                                                    </p>
                                                </Tooltip.Content>
                                            </Tooltip.Root>
                                        </Tooltip.Provider>

                                        <Tooltip.Provider delayDuration={300}>
                                            <Tooltip.Root>
                                                <Tooltip.Trigger>
                                                    <form
                                                        method="POST"
                                                        action="?/toggleActive"
                                                        use:enhance={() => {
                                                            isSubmitting = true
                                                            return async ({ update }) => {
                                                                await update()
                                                            }
                                                        }}>
                                                        <input
                                                            type="hidden"
                                                            name="userId"
                                                            value={user.id} />
                                                        <Button
                                                            type="submit"
                                                            variant="ghost"
                                                            size="icon"
                                                            class="h-8 w-8 cursor-pointer"
                                                            disabled={isSubmitting}>
                                                            <Power class="h-4 w-4" />
                                                        </Button>
                                                    </form>
                                                </Tooltip.Trigger>
                                                <Tooltip.Content>
                                                    <p>
                                                        {user.isActive ? '停用用户' : '启用用户'}
                                                    </p>
                                                </Tooltip.Content>
                                            </Tooltip.Root>
                                        </Tooltip.Provider>

                                        <Tooltip.Provider delayDuration={300}>
                                            <Tooltip.Root>
                                                <Tooltip.Trigger>
                                                    <Button
                                                        variant="ghost"
                                                        size="icon"
                                                        class="text-destructive hover:text-destructive h-8 w-8 cursor-pointer"
                                                        onclick={() => openDeleteDialog(user)}>
                                                        <Trash2 class="h-4 w-4" />
                                                    </Button>
                                                </Tooltip.Trigger>
                                                <Tooltip.Content>
                                                    <p>删除用户</p>
                                                </Tooltip.Content>
                                            </Tooltip.Root>
                                        </Tooltip.Provider>
                                    </div>
                                </td>
                            </tr>
                        {/each}
                        {#if data.users.length === 0}
                            <tr>
                                <td colspan="5" class="text-muted-foreground px-6 py-8 text-center">
                                    未找到用户
                                </td>
                            </tr>
                        {/if}
                    </tbody>
                </table>
            </div>
        </div>
    </div>
</div>

<Dialog.Root bind:open={showCreateDialog}>
    <Dialog.Content>
        <Dialog.Header>
            <Dialog.Title>创建用户</Dialog.Title>
            <Dialog.Description>
                创建用户后会生成临时密码，用户首次登录时必须修改。
            </Dialog.Description>
        </Dialog.Header>
        <form
            method="POST"
            action="?/createUser"
            use:enhance={() => {
                isSubmitting = true
                return async ({ update }) => {
                    await update()
                }
            }}>
            <div class="space-y-4 py-4">
                <div class="space-y-2">
                    <Label for="email">邮箱</Label>
                    <Input
                        id="email"
                        name="email"
                        type="email"
                        required
                        bind:value={createForm.email}
                        placeholder="user@example.com" />
                </div>
                <div class="space-y-2">
                    <Label for="role">角色</Label>
                    <select
                        id="role"
                        name="role"
                        bind:value={createForm.role}
                        class="border-input bg-background ring-offset-background placeholder:text-muted-foreground focus-visible:ring-ring flex h-10 w-full rounded-md border px-3 py-2 text-sm focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50">
                        <option value="viewer">访客</option>
                        <option value="user">用户</option>
                        <option value="admin">管理员</option>
                    </select>
                </div>
            </div>
            <Dialog.Footer>
                <Button type="button" variant="outline" onclick={() => (showCreateDialog = false)}>
                    取消
                </Button>
                <Button type="submit" disabled={isSubmitting}>
                    {isSubmitting ? '正在创建…' : '创建用户'}
                </Button>
            </Dialog.Footer>
        </form>
    </Dialog.Content>
</Dialog.Root>

<Dialog.Root bind:open={showEditDialog}>
    <Dialog.Content>
        <Dialog.Header>
            <Dialog.Title>编辑用户</Dialog.Title>
            <Dialog.Description>更新用户信息和角色</Dialog.Description>
        </Dialog.Header>
        <form
            method="POST"
            action="?/updateUser"
            use:enhance={() => {
                isSubmitting = true
                return async ({ update }) => {
                    await update()
                }
            }}>
            <input type="hidden" name="userId" value={editForm.userId} />
            <div class="space-y-4 py-4">
                <div class="space-y-2">
                    <Label for="edit-email">邮箱</Label>
                    <Input
                        id="edit-email"
                        name="email"
                        type="email"
                        required
                        bind:value={editForm.email} />
                </div>
                <div class="space-y-2">
                    <Label for="edit-role">角色</Label>
                    <select
                        id="edit-role"
                        name="role"
                        bind:value={editForm.role}
                        class="border-input bg-background ring-offset-background placeholder:text-muted-foreground focus-visible:ring-ring flex h-10 w-full rounded-md border px-3 py-2 text-sm focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50">
                        <option value="viewer">访客</option>
                        <option value="user">用户</option>
                        <option value="admin">管理员</option>
                    </select>
                </div>
            </div>
            <Dialog.Footer>
                <Button type="button" variant="outline" onclick={() => (showEditDialog = false)}>
                    取消
                </Button>
                <Button type="submit" disabled={isSubmitting}>
                    {isSubmitting ? '正在更新…' : '更新用户'}
                </Button>
            </Dialog.Footer>
        </form>
    </Dialog.Content>
</Dialog.Root>

<AlertDialog.Root bind:open={showDeleteDialog}>
    <AlertDialog.Content>
        <AlertDialog.Header>
            <AlertDialog.Title>确认删除？</AlertDialog.Title>
            <AlertDialog.Description>
                将永久删除 <strong>{deleteUserEmail}</strong
                >，此操作无法撤销。
            </AlertDialog.Description>
        </AlertDialog.Header>
        <AlertDialog.Footer>
            <AlertDialog.Cancel>取消</AlertDialog.Cancel>
            <form
                method="POST"
                action="?/deleteUser"
                use:enhance={() => {
                    isSubmitting = true
                    return async ({ update }) => {
                        await update()
                    }
                }}>
                <input type="hidden" name="userId" value={deleteUserId} />
                <AlertDialog.Action type="submit" disabled={isSubmitting} class="bg-destructive">
                    {isSubmitting ? '正在删除…' : '删除用户'}
                </AlertDialog.Action>
            </form>
        </AlertDialog.Footer>
    </AlertDialog.Content>
</AlertDialog.Root>

<Dialog.Root bind:open={showPasswordDialog}>
    <Dialog.Content>
        <Dialog.Header>
            <Dialog.Title>临时密码</Dialog.Title>
            <Dialog.Description>
                请将此临时密码交给 <strong>{passwordUserEmail}</strong>。用户首次登录时必须修改密码。
            </Dialog.Description>
        </Dialog.Header>
        <div class="space-y-4 py-4">
            <div class="space-y-2">
                <Label>密码</Label>
                <div class="bg-muted flex items-center gap-2 rounded-md p-3">
                    <code class="text-foreground flex-1 font-mono text-sm">
                        {generatedPassword}
                    </code>
                    <Button type="button" size="sm" variant="outline" onclick={copyPassword}>
                        复制
                    </Button>
                </div>
            </div>
            <div class="bg-muted/50 rounded-md border p-3 text-sm">
                <p class="text-muted-foreground">
                    <strong>注意：</strong> 请妥善复制并通过安全渠道转交。
                    此密码仅显示一次。
                </p>
            </div>
        </div>
        <Dialog.Footer>
            <Button type="button" onclick={() => (showPasswordDialog = false)}>完成</Button>
        </Dialog.Footer>
    </Dialog.Content>
</Dialog.Root>
