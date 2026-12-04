<script lang="ts">
    import { Button } from '$lib/components/ui/button'
    import { Input } from '$lib/components/ui/input'
    import { Label } from '$lib/components/ui/label'
    import * as Collapsible from '$lib/components/ui/collapsible'
    import { X, ChevronDown, ChevronRight } from '@lucide/svelte'

    interface Props {
        name?: string
        basePath?: string
        fileExtensions?: string[]
        excludePatterns?: string[]
        maxFileSizeMb?: number
        disabled?: boolean
    }

    let {
        name = $bindable(''),
        basePath = $bindable(''),
        fileExtensions = $bindable([]),
        excludePatterns = $bindable([]),
        maxFileSizeMb = $bindable(10),
        disabled = false,
    }: Props = $props()

    let advancedOpen = $state(false)
    let extensionInput = $state('')
    let patternInput = $state('')

    function addExtension() {
        const ext = extensionInput.trim().replace(/^\./, '')
        if (ext && !fileExtensions.includes(ext)) {
            fileExtensions = [...fileExtensions, ext]
            extensionInput = ''
        }
    }

    function removeExtension(ext: string) {
        fileExtensions = fileExtensions.filter((e) => e !== ext)
    }

    function addPattern() {
        const pattern = patternInput.trim()
        if (pattern && !excludePatterns.includes(pattern)) {
            excludePatterns = [...excludePatterns, pattern]
            patternInput = ''
        }
    }

    function removePattern(pattern: string) {
        excludePatterns = excludePatterns.filter((p) => p !== pattern)
    }
</script>

<div class="space-y-6">
    <!-- Name -->
    <div class="space-y-2">
        <Label for="name">名称 *</Label>
        <Input
            id="name"
            name="name"
            bind:value={name}
            placeholder="企业制度知识库"
            {disabled}
            required />
        <p class="text-muted-foreground text-sm">便于辨识此数据源的显示名称</p>
    </div>

    <!-- Base Path -->
    <div class="space-y-2">
        <Label for="basePath">目录路径 *</Label>
        <Input
            id="basePath"
            name="basePath"
            bind:value={basePath}
            placeholder="/knowledge"
            {disabled}
            required />
        <p class="text-muted-foreground text-sm">
            填写服务端可访问的绝对路径。容器内置试用知识目录为 /knowledge。
        </p>
    </div>

    <!-- 高级设置 -->
    <Collapsible.Root bind:open={advancedOpen}>
        <Collapsible.Trigger
            class="flex w-full items-center gap-2 text-left text-sm font-medium hover:underline disabled:opacity-50"
            {disabled}>
            {#if advancedOpen}
                <ChevronDown class="h-4 w-4" />
            {:else}
                <ChevronRight class="h-4 w-4" />
            {/if}
            高级设置
        </Collapsible.Trigger>

        <Collapsible.Content>
            <div class="space-y-6 pt-4">
                <!-- 文件扩展名 -->
                <div class="space-y-3">
                    <Label>文件扩展名</Label>
                    <p class="text-muted-foreground text-sm">
                        仅索引指定扩展名的文件。留空时索引所有文本文件。
                    </p>

                    <div class="flex gap-2">
                        <Input
                            bind:value={extensionInput}
                            placeholder="例如：txt、md、json"
                            {disabled}
                            class="flex-1"
                            onkeydown={(e) => {
                                if (e.key === 'Enter') {
                                    e.preventDefault()
                                    addExtension()
                                }
                            }} />
                        <Button
                            type="button"
                            variant="secondary"
                            onclick={addExtension}
                            disabled={disabled || !extensionInput.trim()}>
                            添加
                        </Button>
                    </div>

                    {#if fileExtensions.length > 0}
                        <div class="flex flex-wrap gap-2">
                            {#each fileExtensions as ext}
                                <div
                                    class="bg-secondary text-secondary-foreground hover:bg-secondary/80 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium transition-colors">
                                    <span>.{ext}</span>
                                    <button
                                        type="button"
                                        onclick={() => removeExtension(ext)}
                                        class="hover:bg-secondary-foreground/20 ml-1 rounded-full p-0.5 transition-colors"
                                        aria-label="移除 {ext}">
                                        <X class="h-3 w-3" />
                                    </button>
                                </div>
                            {/each}
                        </div>
                    {/if}
                </div>

                <!-- 排除规则 -->
                <div class="space-y-3">
                    <Label>排除规则</Label>
                    <p class="text-muted-foreground text-sm">
                        用 Glob 通配模式排除文件或目录。
                    </p>

                    <div class="flex gap-2">
                        <Input
                            bind:value={patternInput}
                            placeholder="例如：node_modules、*.log、.git"
                            {disabled}
                            class="flex-1"
                            onkeydown={(e) => {
                                if (e.key === 'Enter') {
                                    e.preventDefault()
                                    addPattern()
                                }
                            }} />
                        <Button
                            type="button"
                            variant="secondary"
                            onclick={addPattern}
                            disabled={disabled || !patternInput.trim()}>
                            添加
                        </Button>
                    </div>

                    {#if excludePatterns.length > 0}
                        <div class="flex flex-wrap gap-2">
                            {#each excludePatterns as pattern}
                                <div
                                    class="bg-secondary text-secondary-foreground hover:bg-secondary/80 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium transition-colors">
                                    <span>{pattern}</span>
                                    <button
                                        type="button"
                                        onclick={() => removePattern(pattern)}
                                        class="hover:bg-secondary-foreground/20 ml-1 rounded-full p-0.5 transition-colors"
                                        aria-label="移除 {pattern}">
                                        <X class="h-3 w-3" />
                                    </button>
                                </div>
                            {/each}
                        </div>
                    {/if}
                </div>

                <!-- Max File Size and Scan Interval -->
                <div class="grid grid-cols-2 gap-4">
                    <div class="space-y-2">
                        <Label for="maxFileSizeMb">文件大小上限（MB）</Label>
                        <Input
                            id="maxFileSizeMb"
                            name="maxFileSizeMb"
                            type="number"
                            min="1"
                            bind:value={maxFileSizeMb}
                            {disabled}
                            placeholder="10" />
                        <p class="text-muted-foreground text-sm">跳过超过此大小的文件</p>
                    </div>
                </div>
            </div>
        </Collapsible.Content>
    </Collapsible.Root>

    <!-- Hidden inputs for form submission -->
    {#each fileExtensions as ext}
        <input type="hidden" name="fileExtensions" value={ext} />
    {/each}
    {#each excludePatterns as pattern}
        <input type="hidden" name="excludePatterns" value={pattern} />
    {/each}
</div>
