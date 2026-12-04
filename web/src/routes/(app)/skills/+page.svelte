<script lang="ts">
    import { Button } from '$lib/components/ui/button/index.js'
    import { Badge } from '$lib/components/ui/badge/index.js'
    import { Input } from '$lib/components/ui/input/index.js'
    import { Label } from '$lib/components/ui/label/index.js'
    import { Switch } from '$lib/components/ui/switch/index.js'
    import * as Tabs from '$lib/components/ui/tabs/index.js'
    import * as Card from '$lib/components/ui/card/index.js'
    import * as Dialog from '$lib/components/ui/dialog/index.js'
    import * as AlertDialog from '$lib/components/ui/alert-dialog/index.js'
    import { Tooltip, TooltipTrigger, TooltipContent } from '$lib/components/ui/tooltip/index.js'
    import { Plus, BookOpen, Copy, Pencil, Trash2, Globe, Lock, Search } from '@lucide/svelte'
    import { invalidateAll } from '$app/navigation'
    import { toast } from 'svelte-sonner'
    import { formatDateTime } from '$lib/utils/datetime'
    import type { PageData } from './$types.js'
    import type { Skill } from '$lib/server/db/schema.js'

    let { data }: { data: PageData } = $props()

    let tab = $state('mine')

    let showNewForm = $state(false)
    let newName = $state('')
    let newDescription = $state('')
    let newInstructions = $state('')
    let newIsPublic = $state(false)
    let saving = $state(false)
    let filterQuery = $state('')

    let showEditForm = $state(false)
    let editingSkill = $state<Skill | null>(null)
    let editName = $state('')
    let editDescription = $state('')
    let editInstructions = $state('')
    let editIsPublic = $state(false)
    let showDeleteConfirm = $state(false)
    let deletingSkill = $state<Skill | null>(null)

    let cloningIds = $state<string[]>([])

    function matchesFilter(skill: Skill) {
        const query = filterQuery.trim().toLocaleLowerCase()
        if (!query) return true
        return (
            skill.name.toLocaleLowerCase().includes(query) ||
            skill.description.toLocaleLowerCase().includes(query) ||
            skill.instructions.toLocaleLowerCase().includes(query) ||
            `library:${skill.id}`.toLocaleLowerCase().includes(query)
        )
    }

    let mySkills = $derived(
        data.skills.filter((skill) => skill.ownerId === data.user.id && matchesFilter(skill)),
    )
    let publicSkills = $derived(
        data.skills.filter(
            (skill) =>
                skill.visibility === 'public' &&
                skill.ownerId !== data.user.id &&
                matchesFilter(skill),
        ),
    )

    function resetNewForm() {
        newName = ''
        newDescription = ''
        newInstructions = ''
        newIsPublic = false
    }

    function openEdit(skill: Skill) {
        editingSkill = skill
        editName = skill.name
        editDescription = skill.description
        editInstructions = skill.instructions
        editIsPublic = skill.visibility === 'public'
        showEditForm = true
    }

    function openDelete(skill: Skill) {
        deletingSkill = skill
        showDeleteConfirm = true
    }

    async function handleCreate() {
        if (!newName.trim() || !newDescription.trim() || !newInstructions.trim()) {
            toast.error('请填写 Skill 名称、说明和指令')
            return
        }
        saving = true
        try {
            const res = await fetch('/api/skills', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: newName.trim(),
                    description: newDescription.trim(),
                    instructions: newInstructions.trim(),
                    visibility: newIsPublic ? 'public' : 'private',
                }),
            })
            if (res.ok) {
                showNewForm = false
                toast.success(' Skill 已创建')
                invalidateAll()
            } else {
                const body = await res.json()
                toast.error(body.error || '创建 Skill 失败')
            }
        } catch {
            toast.error('创建 Skill 失败')
        } finally {
            saving = false
        }
    }

    async function handleUpdate() {
        if (!editingSkill) return
        if (!editName.trim() || !editDescription.trim() || !editInstructions.trim()) {
            toast.error('请填写 Skill 名称、说明和指令')
            return
        }
        saving = true
        try {
            const res = await fetch(`/api/skills/${editingSkill.id}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: editName.trim(),
                    description: editDescription.trim(),
                    instructions: editInstructions.trim(),
                    visibility: editIsPublic ? 'public' : 'private',
                }),
            })
            if (res.ok) {
                showEditForm = false
                editingSkill = null
                toast.success(' Skill 已更新')
                invalidateAll()
            } else {
                const body = await res.json()
                toast.error(body.error || '更新 Skill 失败')
            }
        } catch {
            toast.error('更新 Skill 失败')
        } finally {
            saving = false
        }
    }

    async function confirmDelete() {
        if (!deletingSkill) return
        const skillId = deletingSkill.id
        deletingSkill = null
        showDeleteConfirm = false

        try {
            const res = await fetch(`/api/skills/${skillId}`, { method: 'DELETE' })
            if (!res.ok) {
                const body = await res.json()
                toast.error(body.error || '删除 Skill 失败')
                return
            }
            toast.success(' Skill 已删除')
            invalidateAll()
        } catch {
            toast.error('删除 Skill 失败')
        }
    }

    async function handleClone(skillId: string) {
        cloningIds = [...cloningIds, skillId]
        try {
            const res = await fetch(`/api/skills/${skillId}/clone`, { method: 'POST' })
            if (res.ok) {
                toast.success('已复制为私有 Skill')
                await invalidateAll()
                tab = 'mine'
                return
            }
            const body = await res.json()
            toast.error(body.error || '复制 Skill 失败')
        } catch {
            toast.error('复制 Skill 失败')
        } finally {
            cloningIds = cloningIds.filter((id) => id !== skillId)
        }
    }
</script>

<div class="mx-auto w-full max-w-6xl px-4 py-6 sm:px-8 sm:py-10">
    <div class="mb-6 flex items-center justify-between">
        <div>
            <h1 class="text-2xl font-semibold tracking-tight sm:text-3xl">Skill 库</h1>
            <p class="text-muted-foreground text-sm">
                创建和管理工作 Skill。公开 Skill 对所有员工可见。
            </p>
        </div>
        <Button
            class="cursor-pointer"
            onclick={() => {
                resetNewForm()
                showNewForm = true
            }}>
            <Plus class="mr-2 h-4 w-4" />
            新建 Skill</Button>
    </div>

    <!-- Create skill dialog -->
    <Dialog.Root bind:open={showNewForm}>
        <Dialog.Content
            class="flex h-[calc(100dvh-2rem)] max-h-[calc(100dvh-2rem)] flex-col sm:max-w-3xl lg:max-w-4xl">
            <Dialog.Header>
                <Dialog.Title>新建 Skill</Dialog.Title>
                <Dialog.Description>
                    编写加载 Skill 后助手应遵循的指令。
                </Dialog.Description>
            </Dialog.Header>
            <form
                onsubmit={(e) => {
                    e.preventDefault()
                    handleCreate()
                }}
                class="flex min-h-0 flex-1 flex-col gap-4">
                <div class="space-y-2">
                    <Label for="new-name">名称</Label>
                    <Input
                        id="new-name"
                        bind:value={newName}
                        placeholder="例如：代码审查清单" />
                </div>
                <div class="space-y-2">
                    <Label for="new-description">说明</Label>
                    <Input
                        id="new-description"
                        bind:value={newDescription}
                        maxlength={500}
                        placeholder="简述 Skill 用途和适用场景…" />
                </div>
                <div class="flex min-h-0 flex-1 flex-col space-y-2">
                    <Label for="new-instructions">指令</Label>
                    <div
                        id="new-instructions"
                        bind:innerText={newInstructions}
                        class="before:text-muted-foreground border-input focus-visible:border-ring focus-visible:ring-ring/50 relative min-h-0 flex-1 cursor-text overflow-y-auto rounded-md border bg-transparent px-3 py-2 text-base break-words whitespace-pre-wrap shadow-xs transition-[color,box-shadow] outline-none focus-visible:ring-[3px] md:text-sm"
                        class:before:content-[attr(data-placeholder)]={!newInstructions.trim()}
                        class:before:content-none={newInstructions.trim()}
                        contenteditable="plaintext-only"
                        role="textbox"
                        aria-multiline="true"
                        data-placeholder="说明任务步骤、应使用的工具及输出格式…">
                    </div>
                </div>
                <div class="flex items-center gap-2">
                    <Switch
                        id="new-is-public"
                        checked={newIsPublic}
                        onCheckedChange={(v) => (newIsPublic = v)}
                        class="cursor-pointer" />
                    <Label for="new-is-public" class="cursor-pointer">公开给所有员工</Label>
                </div>
                <Dialog.Footer>
                    <Button
                        variant="outline"
                        class="cursor-pointer"
                        onclick={() => {
                            showNewForm = false
                        }}
                        type="button">取消</Button>
                    <Button type="submit" disabled={saving} class="cursor-pointer"
                        >{saving ? '正在创建…' : '创建'}</Button>
                </Dialog.Footer>
            </form>
        </Dialog.Content>
    </Dialog.Root>

    <!-- Edit skill dialog -->
    <Dialog.Root bind:open={showEditForm}>
        <Dialog.Content
            class="flex h-[calc(100dvh-2rem)] max-h-[calc(100dvh-2rem)] flex-col sm:max-w-3xl lg:max-w-4xl">
            <Dialog.Header>
                <Dialog.Title>编辑 Skill</Dialog.Title>
                <Dialog.Description
                    >修改 Skill 名称、指令或可见范围。</Dialog.Description>
            </Dialog.Header>
            <form
                onsubmit={(e) => {
                    e.preventDefault()
                    handleUpdate()
                }}
                class="flex min-h-0 flex-1 flex-col gap-4">
                <div class="space-y-2">
                    <Label for="edit-name">名称</Label>
                    <Input id="edit-name" bind:value={editName} />
                </div>
                <div class="space-y-2">
                    <Label for="edit-description">说明</Label>
                    <Input
                        id="edit-description"
                        bind:value={editDescription}
                        maxlength={500}
                        placeholder="简述 Skill 用途和适用场景…" />
                </div>
                <div class="flex min-h-0 flex-1 flex-col space-y-2">
                    <Label for="edit-instructions">指令</Label>
                    <div
                        id="edit-instructions"
                        bind:innerText={editInstructions}
                        class="before:text-muted-foreground border-input focus-visible:border-ring focus-visible:ring-ring/50 relative min-h-0 flex-1 cursor-text overflow-y-auto rounded-md border bg-transparent px-3 py-2 text-base break-words whitespace-pre-wrap shadow-xs transition-[color,box-shadow] outline-none focus-visible:ring-[3px] md:text-sm"
                        class:before:content-[attr(data-placeholder)]={!editInstructions.trim()}
                        class:before:content-none={editInstructions.trim()}
                        contenteditable="plaintext-only"
                        role="textbox"
                        aria-multiline="true"
                        data-placeholder="说明任务步骤、应使用的工具及输出格式…">
                    </div>
                </div>
                <div class="flex items-center gap-2">
                    <Switch
                        id="edit-is-public"
                        checked={editIsPublic}
                        onCheckedChange={(v) => (editIsPublic = v)}
                        class="cursor-pointer" />
                    <Label for="edit-is-public" class="cursor-pointer">公开给所有员工</Label>
                </div>
                <Dialog.Footer>
                    <Button
                        variant="outline"
                        class="cursor-pointer"
                        onclick={() => {
                            showEditForm = false
                        }}
                        type="button">取消</Button>
                    <Button type="submit" disabled={saving} class="cursor-pointer"
                        >{saving ? '正在保存…' : '保存更改'}</Button>
                </Dialog.Footer>
            </form>
        </Dialog.Content>
    </Dialog.Root>

    <div class="mb-4">
        <Label for="skill-filter">筛选 Skill</Label>
        <div class="relative mt-2">
            <Search
                class="text-muted-foreground pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2" />
            <Input
                id="skill-filter"
                bind:value={filterQuery}
                placeholder="按名称、说明、指令或 library:<id> 搜索"
                class="pl-9" />
        </div>
    </div>

    <!-- Tabs -->
    <Tabs.Root value={tab} onValueChange={(v) => (tab = v)} class="w-full">
        <div class="mb-4 border-b pb-2">
            <Tabs.List variant="line" class="gap-6 p-0" aria-label="Skill 库">
                <Tabs.Trigger
                    value="mine"
                    class="text-muted-foreground h-9 cursor-pointer rounded-md px-3 after:hidden data-[state=active]:!bg-indigo-600 data-[state=active]:!text-white data-[state=active]:font-semibold">
                    我的 Skill ({mySkills.length})
                </Tabs.Trigger>
                <Tabs.Trigger
                    value="public"
                    class="text-muted-foreground h-9 cursor-pointer rounded-md px-3 after:hidden data-[state=active]:!bg-indigo-600 data-[state=active]:!text-white data-[state=active]:font-semibold">
                    公共Skill 库 ({publicSkills.length})
                </Tabs.Trigger>
            </Tabs.List>
        </div>

        <!-- 我的 Skill tab -->
        <Tabs.Content value="mine">
            {#if mySkills.length === 0}
                <div
                    class="flex flex-col items-center justify-center rounded-lg border border-dashed p-12 text-center">
                    <BookOpen class="text-muted-foreground mb-4 h-12 w-12" />
                    <h3 class="mb-2 text-lg font-medium">暂无 Skill</h3>
                    <p class="text-muted-foreground mb-4 text-sm">
                        将常见任务整理为可复用的 Skill 指令。
                    </p>
                    <Button
                        class="cursor-pointer"
                        onclick={() => {
                            resetNewForm()
                            showNewForm = true
                        }}>
                        <Plus class="mr-2 h-4 w-4" />
                        创建第一个 Skill</Button>
                </div>
            {:else}
                <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {#each mySkills as skill (skill.id)}
                        <Card.Root class="group hover:border-indigo-500/50 transition-colors">
                            <Card.Content class="flex items-start justify-between">
                                <div class="min-w-0 flex-1">
                                    <div class="flex items-center gap-2">
                                        <span class="shrink-0 rounded-lg bg-indigo-100 p-2 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300"><BookOpen class="size-4" aria-hidden="true" /></span>
                                        <h3 class="font-medium">{skill.name}</h3>
                                        {#if skill.visibility === 'public'}
                                            <Badge variant="outline">
                                                <Globe class="mr-1 h-3 w-3" />
                                                公开
                                            </Badge>
                                        {:else}
                                            <Badge variant="secondary">
                                                <Lock class="mr-1 h-3 w-3" />
                                                私有
                                            </Badge>
                                        {/if}
                                    </div>
                                    <p class="text-muted-foreground mt-1 line-clamp-2 text-sm">
                                        {skill.description}
                                    </p>
                                    <p class="text-muted-foreground mt-1 text-xs">
                                        更新于 {formatDateTime(
                                            skill.updatedAt,
                                            data.user.configuration,
                                        )}
                                    </p>
                                </div>
                                <div
                                    class="invisible ml-4 flex shrink-0 items-center gap-1 group-hover:visible">
                                    <Tooltip>
                                        <TooltipTrigger>
                                            <Button
                                                variant="ghost"
                                                size="icon"
                                                class="cursor-pointer"
                                                onclick={() => openEdit(skill)}>
                                                <Pencil class="h-4 w-4" />
                                            </Button>
                                        </TooltipTrigger>
                                        <TooltipContent>编辑</TooltipContent>
                                    </Tooltip>
                                    <Tooltip>
                                        <TooltipTrigger>
                                            <Button
                                                variant="ghost"
                                                size="icon"
                                                class="cursor-pointer text-red-500 hover:text-red-600"
                                                onclick={() => openDelete(skill)}>
                                                <Trash2 class="h-4 w-4" />
                                            </Button>
                                        </TooltipTrigger>
                                        <TooltipContent>删除</TooltipContent>
                                    </Tooltip>
                                </div>
                            </Card.Content>
                        </Card.Root>
                    {/each}
                </div>
            {/if}
        </Tabs.Content>

        <!-- 公共Skill 库 tab -->
        <Tabs.Content value="public">
            {#if publicSkills.length === 0}
                <div
                    class="flex flex-col items-center justify-center rounded-lg border border-dashed p-12 text-center">
                    <BookOpen class="text-muted-foreground mb-4 h-12 w-12" />
                    <h3 class="mb-2 text-lg font-medium">暂无公开 Skill</h3>
                    <p class="text-muted-foreground text-sm">
                        这里会显示其他员工公开的 Skill，你可以将其复制为私有 Skill。
                    </p>
                </div>
            {:else}
                <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {#each publicSkills as skill (skill.id)}
                        <Card.Root class="group hover:border-indigo-500/50 transition-colors">
                            <Card.Content class="flex items-start justify-between">
                                <div class="min-w-0 flex-1">
                                    <div class="flex items-center gap-2">
                                        <span class="shrink-0 rounded-lg bg-indigo-100 p-2 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300"><BookOpen class="size-4" aria-hidden="true" /></span>
                                        <h3 class="font-medium">{skill.name}</h3>
                                        <Badge variant="outline">
                                            <Globe class="mr-1 h-3 w-3" />
                                            公开
                                        </Badge>
                                        <Badge variant="secondary">共享</Badge>
                                    </div>
                                    <p class="text-muted-foreground mt-1 line-clamp-2 text-sm">
                                        {skill.description}
                                    </p>
                                    <p class="text-muted-foreground mt-1 text-xs">
                                        ID: library:{skill.id}
                                    </p>
                                </div>
                                <div class="invisible ml-4 shrink-0 group-hover:visible">
                                    <Button
                                        variant="outline"
                                        size="sm"
                                        class="cursor-pointer"
                                        disabled={cloningIds.includes(skill.id)}
                                        onclick={() => handleClone(skill.id)}>
                                        <Copy class="mr-1 h-3 w-3" />
                                        {cloningIds.includes(skill.id) ? '正在复制…' : '复制'}
                                    </Button>
                                </div>
                            </Card.Content>
                        </Card.Root>
                    {/each}
                </div>
            {/if}
        </Tabs.Content>
    </Tabs.Root>
</div>

<!-- Delete confirmation dialog -->
<AlertDialog.Root
    open={showDeleteConfirm}
    onOpenChange={(open) => {
        if (!open) {
            showDeleteConfirm = false
            deletingSkill = null
        }
    }}>
    <AlertDialog.Content>
        <AlertDialog.Header>
            <AlertDialog.Title>删除 Skill</AlertDialog.Title>
            <AlertDialog.Description>
                将永久删除「{deletingSkill?.name}」，此操作无法撤销。
            </AlertDialog.Description>
        </AlertDialog.Header>
        <AlertDialog.Footer>
            <AlertDialog.Cancel>取消</AlertDialog.Cancel>
            <AlertDialog.Action onclick={confirmDelete}>删除</AlertDialog.Action>
        </AlertDialog.Footer>
    </AlertDialog.Content>
</AlertDialog.Root>
