<script lang="ts">
    import { Button } from '$lib/components/ui/button/index.js'
    import { Badge } from '$lib/components/ui/badge/index.js'
    import { Input } from '$lib/components/ui/input/index.js'
    import { Label } from '$lib/components/ui/label/index.js'
    import { Textarea } from '$lib/components/ui/textarea/index.js'
    import * as Card from '$lib/components/ui/card/index.js'
    import * as Dialog from '$lib/components/ui/dialog/index.js'
    import * as AlertDialog from '$lib/components/ui/alert-dialog/index.js'
    import * as DropdownMenu from '$lib/components/ui/dropdown-menu/index.js'
    import * as Tabs from '$lib/components/ui/tabs/index.js'
    import {
        Plus,
        Folder,
        Pencil,
        Trash2,
        Archive,
        ArchiveRestore,
        MoreVertical,
        Search,
        MessageSquare,
    } from '@lucide/svelte'
    import { invalidateAll } from '$app/navigation'
    import { resolve } from '$app/paths'
    import { toast } from 'svelte-sonner'
    import { formatDateTime } from '$lib/utils/datetime'
    import type { PageData } from './$types.js'
    import type { Project } from '$lib/server/db/schema.js'

    let { data }: { data: PageData } = $props()

    let showNewForm = $state(false)
    let newName = $state('')
    let newDescription = $state('')
    let newInstructions = $state('')
    let saving = $state(false)

    let showEditForm = $state(false)
    let editingProject = $state<Project | null>(null)
    let editName = $state('')
    let editDescription = $state('')
    let editInstructions = $state('')

    let showDeleteConfirm = $state(false)
    let deletingProject = $state<Project | null>(null)

    type ProjectTab = 'active' | 'archived'
    let activeTab = $state<ProjectTab>('active')
    let showArchived = $derived(activeTab === 'archived')
    let query = $state('')

    let visibleProjects = $derived(
        data.projects.filter(
            (project) =>
                project.isArchived === showArchived &&
                `${project.name} ${project.description ?? ''}`
                    .toLowerCase()
                    .includes(query.trim().toLowerCase()),
        ),
    )
    let archivedCount = $derived(data.projects.filter((p) => p.isArchived).length)
    let activeCount = $derived(data.projects.filter((p) => !p.isArchived).length)

    function resetNewForm() {
        newName = ''
        newDescription = ''
        newInstructions = ''
    }

    function openEdit(project: Project) {
        editingProject = project
        editName = project.name
        editDescription = project.description ?? ''
        editInstructions = project.instructions ?? ''
        showEditForm = true
    }

    async function handleCreate() {
        if (!newName.trim()) {
            toast.error('请填写项目名称')
            return
        }
        saving = true
        try {
            const res = await fetch('/api/projects', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: newName.trim(),
                    description: newDescription.trim() || null,
                    instructions: newInstructions.trim() || null,
                }),
            })
            if (res.ok) {
                showNewForm = false
                resetNewForm()
                toast.success('项目已创建')
                invalidateAll()
            } else {
                const body = await res.json()
                toast.error(body.error || '创建项目失败')
            }
        } catch {
            toast.error('创建项目失败')
        } finally {
            saving = false
        }
    }

    async function handleUpdate() {
        if (!editingProject) return
        if (!editName.trim()) {
            toast.error('请填写项目名称')
            return
        }
        saving = true
        try {
            const res = await fetch(`/api/projects/${editingProject.id}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: editName.trim(),
                    description: editDescription.trim() || null,
                    instructions: editInstructions.trim() || null,
                }),
            })
            if (res.ok) {
                showEditForm = false
                editingProject = null
                toast.success('项目已更新')
                invalidateAll()
            } else {
                const body = await res.json()
                toast.error(body.error || '更新项目失败')
            }
        } catch {
            toast.error('更新项目失败')
        } finally {
            saving = false
        }
    }

    async function toggleArchive(project: Project) {
        const res = await fetch(`/api/projects/${project.id}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ isArchived: !project.isArchived }),
        })
        if (res.ok) {
            toast.success(project.isArchived ? '项目已取消归档' : '项目已归档')
            invalidateAll()
        } else {
            const body = await res.json()
            toast.error(body.error || '更新项目失败')
        }
    }

    async function handleDelete() {
        if (!deletingProject) return
        try {
            const res = await fetch(`/api/projects/${deletingProject.id}`, {
                method: 'DELETE',
            })
            if (res.ok) {
                toast.success('项目已删除，原有会话已保留并移出项目。')
                invalidateAll()
            } else {
                const body = await res.json()
                toast.error(body.error || '删除项目失败')
            }
        } catch {
            toast.error('删除项目失败')
        } finally {
            showDeleteConfirm = false
            deletingProject = null
        }
    }
</script>

<svelte:head><title>项目空间 · Avatar</title></svelte:head>

<div class="mx-auto w-full max-w-6xl px-4 py-6 sm:px-8 sm:py-10">
    <div class="mb-8 flex flex-wrap items-center justify-between gap-4">
        <div class="min-w-0 flex-1">
            <h1 class="text-2xl font-semibold tracking-tight sm:text-3xl">项目空间</h1>
            <p class="text-muted-foreground mt-2 text-sm">
                集中管理相关会话、常设指令和参考文档。
            </p>
        </div>
        <Button
            onclick={() => (showNewForm = true)}
            aria-label="新建项目"
            class="h-9 w-9 shrink-0 cursor-pointer p-0 sm:h-10 sm:w-auto sm:px-4">
            <Plus class="h-4 w-4 sm:mr-2" />
            <span class="hidden sm:inline">新建项目</span>
        </Button>
    </div>

    <Tabs.Root
        value={activeTab}
        onValueChange={(value) => (activeTab = value as ProjectTab)}
        class="w-full">
        <div
            class="mb-6 flex flex-col gap-2 border-b pb-2 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
            <Tabs.List
                variant="line"
                class="order-2 gap-6 p-0 sm:order-1"
                aria-label="项目状态">
                <Tabs.Trigger
                    value="active"
                    class="data-[state=active]:text-foreground data-[state=active]:after:bg-foreground text-muted-foreground h-11 cursor-pointer rounded-none px-1 data-[state=active]:font-semibold data-[state=active]:after:bottom-[-10px] data-[state=active]:after:opacity-100">
                    进行中 <span class="text-muted-foreground text-xs font-normal"
                        >{activeCount}</span>
                </Tabs.Trigger>
                <Tabs.Trigger
                    value="archived"
                    class="data-[state=active]:text-foreground data-[state=active]:after:bg-foreground text-muted-foreground h-11 cursor-pointer rounded-none px-1 data-[state=active]:font-semibold data-[state=active]:after:bottom-[-10px] data-[state=active]:after:opacity-100">
                    已归档 <span class="text-muted-foreground text-xs font-normal"
                        >{archivedCount}</span>
                </Tabs.Trigger>
            </Tabs.List>
            <div
                class="bg-card order-1 flex h-10 w-full items-center gap-2 rounded-lg border px-3 pb-0 sm:order-2 sm:w-64 sm:pb-0">
                <Search class="text-muted-foreground h-4 w-4 shrink-0" />
                <Input
                    bind:value={query}
                    aria-label="搜索项目"
                    placeholder="搜索项目…"
                    class="h-9 min-w-0 flex-1 border-0 bg-transparent px-0 shadow-none focus-visible:ring-0" />
            </div>
        </div>

        <Tabs.Content value={activeTab} class="mt-0">
            {#if visibleProjects.length === 0}
                <div
                    class="flex flex-col items-center justify-center rounded-lg border border-dashed p-12 text-center">
                    <Folder class="text-muted-foreground mb-4 h-12 w-12" />
                    <h2 class="mb-2 text-lg font-medium">
                        {query.trim()
                            ? '未找到匹配的项目'
                            : showArchived
                              ? '暂无已归档项目'
                              : '为你的工作建立专属空间'}
                    </h2>
                    <p class="text-muted-foreground mb-4 max-w-sm text-sm">
                        {query.trim()
                            ? '试试其他名称或描述。'
                            : showArchived
                              ? '归档的项目会显示在这里。'
                              : '创建项目，把相关会话、指令和关键文档集中在一起。'}
                    </p>
                    {#if query.trim()}
                        <Button
                            variant="outline"
                            onclick={() => (query = '')}
                            class="cursor-pointer">清除搜索</Button>
                    {:else if !showArchived}
                        <Button onclick={() => (showNewForm = true)} class="cursor-pointer">
                            <Plus class="mr-2 h-4 w-4" /> 新建项目
                        </Button>
                    {/if}
                </div>
            {:else}
                <div class="grid gap-5 md:grid-cols-2">
                    {#each visibleProjects as project (project.id)}
                        <Card.Root
                            class="group hover:border-primary/30 relative flex min-h-[214px] gap-0 shadow-none transition-all hover:shadow-sm sm:min-h-[214px]">
                            <Card.Header class="flex-1 pb-4">
                                <div class="flex items-start justify-between gap-2">
                                    <div class="bg-muted text-muted-foreground rounded-lg p-2.5">
                                        <Folder class="h-5 w-5" />
                                    </div>
                                    <DropdownMenu.Root>
                                        <DropdownMenu.Trigger>
                                            {#snippet child({ props })}
                                                <Button
                                                    variant="ghost"
                                                    size="icon"
                                                    class="relative z-10 cursor-pointer"
                                                    {...props}>
                                                    <MoreVertical class="h-4 w-4" />
                                                    <span class="sr-only">项目操作</span>
                                                </Button>
                                            {/snippet}
                                        </DropdownMenu.Trigger>
                                        <DropdownMenu.Content align="end">
                                            <DropdownMenu.Item
                                                class="cursor-pointer"
                                                onclick={() => openEdit(project)}>
                                                <Pencil class="mr-2 h-4 w-4" />
                                                编辑
                                            </DropdownMenu.Item>
                                            <DropdownMenu.Item
                                                class="cursor-pointer"
                                                onclick={() => toggleArchive(project)}>
                                                {#if project.isArchived}
                                                    <ArchiveRestore class="mr-2 h-4 w-4" />
                                                    取消归档
                                                {:else}
                                                    <Archive class="mr-2 h-4 w-4" />
                                                    归档
                                                {/if}
                                            </DropdownMenu.Item>
                                            <DropdownMenu.Item
                                                class="text-destructive cursor-pointer"
                                                onclick={() => {
                                                    deletingProject = project
                                                    showDeleteConfirm = true
                                                }}>
                                                <Trash2 class="mr-2 h-4 w-4" />
                                                删除
                                            </DropdownMenu.Item>
                                        </DropdownMenu.Content>
                                    </DropdownMenu.Root>
                                </div>
                                <Card.Title class="mt-4 text-lg leading-snug">
                                    <a
                                        href={resolve(`/projects/${project.id}`)}
                                        class="focus-visible:after:ring-ring after:absolute after:inset-0 after:rounded-xl focus-visible:outline-none focus-visible:after:ring-2">
                                        <span class="break-words">{project.name}</span>
                                    </a>
                                </Card.Title>
                                <Card.Description class="mt-2 line-clamp-2 min-h-10 leading-5">
                                    {project.description ??
                                        '添加指令和文档，供项目会话共同参考。'}
                                </Card.Description>
                            </Card.Header>
                            <Card.Footer
                                class="text-muted-foreground mt-auto flex flex-wrap items-center gap-x-4 gap-y-2 pt-3 text-xs">
                                <span class="inline-flex items-center gap-1.5">
                                    <MessageSquare class="h-3.5 w-3.5" />
                                    {project.chatCount}
                                    个会话
                                </span>
                                {#if project.isArchived}
                                    <Badge variant="outline">已归档</Badge>
                                {/if}
                                <span class="text-muted-foreground">
                                    更新于 {formatDateTime(
                                        project.updatedAt,
                                        data.user.configuration?.timezone,
                                    )}
                                </span>
                            </Card.Footer>
                        </Card.Root>
                    {/each}
                </div>
            {/if}
        </Tabs.Content>
    </Tabs.Root>
</div>

<Dialog.Root bind:open={showNewForm}>
    <Dialog.Content class="sm:max-w-lg">
        <Dialog.Header>
            <Dialog.Title>新建项目</Dialog.Title>
            <Dialog.Description>
                将相关会话、常设指令和参考文档集中管理。
            </Dialog.Description>
        </Dialog.Header>
        <div class="grid gap-4 py-4">
            <div class="grid gap-2">
                <Label for="project-name">名称</Label>
                <Input id="project-name" bind:value={newName} placeholder="例如：第三季度上线计划" />
            </div>
            <div class="grid gap-2">
                <Label for="project-description">项目说明（选填）</Label>
                <Input
                    id="project-description"
                    bind:value={newDescription}
                    placeholder="简要说明项目内容" />
            </div>
            <div class="grid gap-2">
                <Label for="project-instructions">项目指令（选填）</Label>
                <Textarea
                    id="project-instructions"
                    bind:value={newInstructions}
                    placeholder="适用于本项目每次会话的常设指令"
                    rows={4} />
            </div>
        </div>
        <Dialog.Footer>
            <Button variant="outline" onclick={() => (showNewForm = false)} class="cursor-pointer">
                取消
            </Button>
            <Button onclick={handleCreate} disabled={saving} class="cursor-pointer">
                {saving ? '正在创建…' : '新建项目'}
            </Button>
        </Dialog.Footer>
    </Dialog.Content>
</Dialog.Root>

<Dialog.Root bind:open={showEditForm}>
    <Dialog.Content class="sm:max-w-lg">
        <Dialog.Header>
            <Dialog.Title>编辑项目</Dialog.Title>
        </Dialog.Header>
        <div class="grid gap-4 py-4">
            <div class="grid gap-2">
                <Label for="edit-project-name">名称</Label>
                <Input id="edit-project-name" bind:value={editName} />
            </div>
            <div class="grid gap-2">
                <Label for="edit-project-description">说明</Label>
                <Input id="edit-project-description" bind:value={editDescription} />
            </div>
            <div class="grid gap-2">
                <Label for="edit-project-instructions">指令</Label>
                <Textarea
                    id="edit-project-instructions"
                    bind:value={editInstructions}
                    placeholder="适用于本项目每次会话的常设指令"
                    rows={4} />
            </div>
        </div>
        <Dialog.Footer>
            <Button variant="outline" onclick={() => (showEditForm = false)} class="cursor-pointer">
                取消
            </Button>
            <Button onclick={handleUpdate} disabled={saving} class="cursor-pointer">
                {saving ? '正在保存…' : '保存更改'}
            </Button>
        </Dialog.Footer>
    </Dialog.Content>
</Dialog.Root>

<AlertDialog.Root bind:open={showDeleteConfirm}>
    <AlertDialog.Content>
        <AlertDialog.Header>
            <AlertDialog.Title>删除「{deletingProject?.name}」？</AlertDialog.Title>
            <AlertDialog.Description>
                项目、项目指令及附件将被永久删除。原有会话会保留并移出项目。
            </AlertDialog.Description>
        </AlertDialog.Header>
        <AlertDialog.Footer>
            <AlertDialog.Cancel class="cursor-pointer">取消</AlertDialog.Cancel>
            <AlertDialog.Action
                class="bg-destructive hover:bg-destructive/90 cursor-pointer text-white"
                onclick={handleDelete}>
                删除项目
            </AlertDialog.Action>
        </AlertDialog.Footer>
    </AlertDialog.Content>
</AlertDialog.Root>
