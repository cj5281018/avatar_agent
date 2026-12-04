<script lang="ts">
    import type { PageProps } from './$types'
    import { ArrowUpRight, BookOpen, ClipboardPen, History, Search } from '@lucide/svelte'
    import { onMount } from 'svelte'
    import { goto, beforeNavigate } from '$app/navigation'
    import UserInput, { type InputMode } from '$lib/components/user-input.svelte'
    import UploadChip from '$lib/components/upload-chip.svelte'
    import { themeStore } from '$lib/themes/store.svelte'
    import type { MentionedDocument } from '$lib/types/message'
    import { resolvePreferredModelId, setPreferredModelId, userPreferences } from '$lib/preferences'
    import { toast } from 'svelte-sonner'

    let { data }: PageProps = $props()

    type PluginSummary = {
        id: string
        displayName: string
        version: string
        actionCount: number
        skills: { id: string; title: string; description: string }[]
    }

    const scenarios = [
        { title: '查年休假制度', prompt: '请帮我查一下公司的年休假制度，包括适用条件和申请流程。', icon: BookOpen, tone: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300' },
        { title: '起草请假申请', prompt: '我想起草一份请假申请，请先帮我核对需要提供的信息。', icon: ClipboardPen, tone: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300' },
        { title: '查看我的请假记录', prompt: '请查询我的请假记录，并告诉我最新一笔申请的状态。', icon: History, tone: 'bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300' },
    ]

    let plugins = $state<PluginSummary[]>([])
    let selectedDepartment = $state<string | null>(null)
    let activeDepartment = $derived(plugins.find((plugin) => plugin.id === selectedDepartment))
    let composer: { focus: () => void } | undefined = $state()

    let searchQuery = $state('')
    let mentionedDocs = $state<MentionedDocument[]>([])
    let popoverOpen = $state(false)
    let isSearching = $state(false)
    let inputMode = $state<InputMode>(userPreferences.get('inputMode'))

    type PendingUpload = { id: string; filename: string; sizeBytes: number; uploading: boolean }
    type UploadResponse = {
        id: string
        filename: string
        content_type: string
        size_bytes: number
        created_at: string
    }
    let pendingUploads = $state<PendingUpload[]>([])
    let uploadInputEl: HTMLInputElement | undefined = $state()

    const hasUnsubmittedUploads = $derived(pendingUploads.length > 0 && !isSearching)

    beforeNavigate(({ cancel }) => {
        if (
            false &&
            hasUnsubmittedUploads &&
            !confirm('还有附件未发送，确定离开吗？')
        ) {
            cancel()
        }
    })

    onMount(() => {
        const controller = new AbortController()
        void fetch('/api/avatar2/catalog', { signal: controller.signal })
            .then(async (response) => {
                if (!response.ok) return
                const body = (await response.json()) as { plugins: PluginSummary[] }
                if (!controller.signal.aborted && Array.isArray(body.plugins)) plugins = body.plugins
            })
            .catch(() => {})
        const handler = (e: BeforeUnloadEvent) => {
            if (hasUnsubmittedUploads) e.preventDefault()
        }
        window.addEventListener('beforeunload', handler)
        return () => {
            controller.abort()
            window.removeEventListener('beforeunload', handler)
        }
    })

    async function handleFilesSelected(files: FileList | null) {
        if (!files) return
        for (const file of Array.from(files)) {
            const placeholder: PendingUpload = {
                id: crypto.randomUUID(),
                filename: file.name,
                sizeBytes: file.size,
                uploading: true,
            }
            pendingUploads.push(placeholder)
            try {
                const fd = new FormData()
                fd.append('file', file)
                const resp = await fetch('/api/uploads', { method: 'POST', body: fd })
                if (!resp.ok) throw new Error('upload failed')
                const data = (await resp.json()) as UploadResponse
                const idx = pendingUploads.findIndex((u) => u.id === placeholder.id)
                if (idx >= 0) {
                    pendingUploads[idx] = {
                        id: data.id,
                        filename: data.filename,
                        sizeBytes: data.size_bytes,
                        uploading: false,
                    }
                }
            } catch (err) {
                console.error(err)
                pendingUploads = pendingUploads.filter((u) => u.id !== placeholder.id)
                toast.error(`上传失败：${file.name}`, {
                    classes: { title: 'break-all' },
                })
            }
        }
        if (uploadInputEl) uploadInputEl.value = ''
    }

    function removePendingUpload(id: string) {
        pendingUploads = pendingUploads.filter((u) => u.id !== id)
    }

    const models = $derived(data.models)

    const initialModelId = $derived(resolvePreferredModelId(models))
    let selectedModelId = $state<string | null>(null)
    $effect(() => {
        selectedModelId = initialModelId
    })

    $effect(() => {
        userPreferences.set('inputMode', inputMode)
    })

    async function submitQuery() {
        const trimmed = searchQuery.trim()
        const readyAttachments = pendingUploads.filter((u) => !u.uploading)
        if (pendingUploads.some((u) => u.uploading)) return
        if (
            inputMode === 'chat' &&
            !trimmed &&
            readyAttachments.length === 0 &&
            mentionedDocs.length === 0
        )
            return
        if (inputMode === 'search' && !trimmed && readyAttachments.length === 0) return

        if (isSearching) return
        isSearching = true

        if (inputMode === 'search') {
            if (!trimmed) return
            await goto(`/search?q=${encodeURIComponent(trimmed)}`)
            isSearching = false
            return
        }

        try {
            const response = await fetch(`/api/chat`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({ modelId: selectedModelId }),
            })

            if (!response.ok) {
                console.error('Failed to create chat session')
                return
            }

            const { chatId } = await response.json()

            const msgResponse = await fetch(`/api/chat/${chatId}/messages`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    content: trimmed,
                    role: 'user',
                    attachmentIds: readyAttachments.map((u) => u.id),
                    mentionedDocuments: mentionedDocs,
                }),
            })

            if (!msgResponse.ok) {
                console.error('Failed to send message to chat session')
                return
            }

            const { messageId } = await msgResponse.json()

            popoverOpen = false

            await goto(`/chat/${chatId}`, {
                invalidateAll: true,
                state: {
                    stream: true,
                },
            })
        } catch (err) {
            console.error('Failed to create chat or send message', err)
            // Composer state preserved on failure
        } finally {
            isSearching = false
        }
    }

    function selectSuggestion(query: string) {
        searchQuery = query
        popoverOpen = false
    }

    function selectScenario(query: string) {
        inputMode = 'chat'
        selectSuggestion(query)
        composer?.focus()
    }

    // Map recent searches to popover items format
    const popoverItems = $derived(
        data.recentSearches?.map((query) => ({
            label: query,
            icon: Search,
            onClick: () => selectSuggestion(query),
        })) || [],
    )
</script>

<svelte:head>
    <title>Avatar</title>
</svelte:head>

<div class="relative isolate min-h-full px-4">
    <div class="pointer-events-none absolute inset-x-0 top-0 -z-10 h-[26rem] bg-gradient-to-b from-primary/[0.08] via-accent/35 to-transparent"
        aria-hidden="true"></div>
    <div class="mx-auto flex w-full max-w-3xl flex-col items-center pb-12 pt-12 sm:pt-[11vh]">
        <div class="mb-7 text-center">
            <div class="flex items-center justify-center gap-3">
                <img src={themeStore.current.omniLogoLight} alt="" class="omni-logo-light size-10 rounded-xl" />
                <img src={themeStore.current.omniLogoDark} alt="" class="omni-logo-dark size-10 rounded-xl" />
                <h1 class="text-foreground text-4xl font-semibold tracking-tight">Avatar</h1>
            </div>
            <p class="text-muted-foreground mt-3 text-sm sm:text-base">企业内部可插拔业务助手</p>
        </div>

        {#snippet uploadChips()}
            {#if pendingUploads.length > 0 && inputMode === 'chat'}
                <div class="flex flex-wrap gap-2">
                    {#each pendingUploads as up (up.id)}
                        <UploadChip
                            filename={up.filename}
                            uploading={up.uploading}
                            onRemove={() => removePendingUpload(up.id)} />
                    {/each}
                </div>
            {/if}
        {/snippet}

        <!-- Search Box -->
        <div class="w-full max-w-2xl rounded-2xl shadow-md ring-1 ring-border/50 transition-shadow focus-within:shadow-lg focus-within:ring-indigo-500/40">
            <input
                bind:this={uploadInputEl}
                type="file"
                multiple
                class="hidden"
                onchange={(e) => handleFilesSelected((e.target as HTMLInputElement).files)} />
            <UserInput
                bind:this={composer}
                bind:value={searchQuery}
                bind:inputMode
                bind:mentionedDocs
                onSubmit={submitQuery}
                onInput={(v) => (searchQuery = v)}
                onAttachClick={() => uploadInputEl?.click()}
                onFilesDropped={(files) => handleFilesSelected(files)}
                attachments={uploadChips}
                modeSelectorEnabled={true}
                isLoading={isSearching}
                canSubmit={inputMode === 'search'
                    ? searchQuery.trim().length > 0
                    : !isSearching &&
                      !pendingUploads.some((u) => u.uploading) &&
                      (searchQuery.trim().length > 0 ||
                          mentionedDocs.length > 0 ||
                          pendingUploads.filter((u) => !u.uploading).length > 0)}
                {popoverItems}
                showPopover={popoverOpen}
                onPopoverChange={(open) => (popoverOpen = open)}
                maxWidth="max-w-2xl"
                {models}
                {selectedModelId}
                onModelChange={(id) => {
                    selectedModelId = id
                    setPreferredModelId(id)
                }} />
        </div>

        {#if plugins.length}
            <section class="mt-5 w-full max-w-2xl" aria-label="已接入部门能力">
                <h2 class="text-muted-foreground mb-2 text-xs font-medium">已接入部门能力</h2>
                <div class="flex flex-wrap gap-2">
                    {#each plugins as plugin (plugin.id)}
                        <button type="button" aria-expanded={selectedDepartment === plugin.id}
                            class={'flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs transition-colors ' +
                                (selectedDepartment === plugin.id ? 'border-primary/35 bg-primary/10'
                                    : 'border-transparent bg-muted/70 hover:border-indigo-500/30 hover:bg-indigo-500/10')}
                            onclick={() => (selectedDepartment = selectedDepartment === plugin.id ? null : plugin.id)}>
                            <span class="size-2 rounded-full bg-emerald-500" aria-label="在线" role="img"></span>
                            <span class="font-medium">{plugin.displayName}</span>
                            <span class="text-muted-foreground">{plugin.actionCount} 项能力 · {plugin.skills.length} 项 Skill</span>
                        </button>
                    {/each}
                </div>
                {#if activeDepartment}
                    <div class="border-border bg-card mt-2 rounded-xl border px-4 py-3 text-sm">
                        <h3 class="font-medium">{activeDepartment.displayName} Skill</h3>
                        {#if activeDepartment.skills.length}
                            <ul class="mt-2 space-y-2">
                                {#each activeDepartment.skills as skill (skill.id)}
                                    <li>
                                        <p class="text-xs font-medium">{skill.title}</p>
                                        {#if skill.description}<p class="text-muted-foreground text-xs">{skill.description}</p>{/if}
                                    </li>
                                {/each}
                            </ul>
                        {:else}
                            <p class="text-muted-foreground mt-1 text-xs">暂无已挂载 Skill</p>
                        {/if}
                    </div>
                {/if}
            </section>
        {/if}

        <section class="mt-6 grid w-full max-w-2xl gap-2 sm:grid-cols-3" aria-label="常用办事场景">
            {#each scenarios as scenario (scenario.title)}
                <button type="button" onclick={() => selectScenario(scenario.prompt)}
                    class="border-border bg-card hover:border-indigo-500/50 hover:shadow-sm group flex items-center gap-2.5 rounded-xl border px-3 py-3 text-left text-sm transition-colors">
                    <span class={'shrink-0 rounded-lg p-2 ' + scenario.tone}>
                        <scenario.icon class="size-4" />
                    </span>
                    <span class="flex-1 leading-snug font-medium">{scenario.title}</span>
                    <ArrowUpRight class="text-muted-foreground group-hover:text-primary size-3.5 shrink-0" />
                </button>
            {/each}
        </section>

        <!-- Suggested Questions -->
        {#if data.suggestedQuestions && data.suggestedQuestions.length > 0}
            <div class="mt-8 w-full max-w-2xl">
                <div class="flex flex-col items-start gap-2">
                    <p class="text-muted-foreground text-xs font-medium uppercase">试试这样问</p>
                    {#each data.suggestedQuestions as suggestion}
                        <button
                            class="hover:border-primary/20 hover:bg-muted border-border bg-background text-foreground w-full cursor-pointer rounded-full border px-4 py-2 text-left text-xs transition-colors"
                            onclick={() => selectSuggestion(suggestion.question)}>
                            {suggestion.question}
                        </button>
                    {/each}
                </div>
            </div>
        {/if}
    </div>
</div>
