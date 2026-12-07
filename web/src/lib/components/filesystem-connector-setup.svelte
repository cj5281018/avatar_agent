<script lang="ts">
    import { Button } from '$lib/components/ui/button'
    import { toast } from 'svelte-sonner'
    import type { FilesystemSourceConfig } from '$lib/types'
    import FilesystemConnectorForm from '$lib/components/filesystem-connector-form.svelte'

    interface Props {
        onSuccess?: () => void
        onCancel?: () => void
    }

    let { onSuccess, onCancel }: Props = $props()

    let name = $state('')
    let basePath = $state('')
    let fileExtensions = $state<string[]>([])
    let excludePatterns = $state<string[]>([])
    let maxFileSizeMb = $state(10)
    let isSubmitting = $state(false)

    function validatePath(path: string): boolean {
        return path.startsWith('/')
    }

    async function handleSubmit() {
        if (!name.trim()) {
            toast.error('请填写名称')
            return
        }

        if (!basePath.trim()) {
            toast.error('请填写目录路径')
            return
        }

        if (!validatePath(basePath)) {
            toast.error('目录路径必须是以 / 开头的绝对路径')
            return
        }

        if (maxFileSizeMb < 1) {
            toast.error('文件大小上限不能小于 1 MB')
            return
        }

        isSubmitting = true
        try {
            const config: FilesystemSourceConfig = {
                base_path: basePath.trim(),
                file_extensions: fileExtensions.length > 0 ? fileExtensions : undefined,
                exclude_patterns: excludePatterns.length > 0 ? excludePatterns : undefined,
                max_file_size_bytes: maxFileSizeMb * 1024 * 1024,
            }

            const sourceResponse = await fetch('/api/sources', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    scope: 'org',
                    name: name.trim(),
                    sourceType: 'local_files',
                    isActive: true,
                    config: config,
                }),
            })

            if (!sourceResponse.ok) {
                const error = await sourceResponse.text()
                throw new Error(error || '创建文件系统数据源失败')
            }

            const source = await sourceResponse.json()

            const syncResponse = await fetch('/api/sources/' + source.id + '/sync', {
                method: 'POST',
                headers: { 'content-type': 'application/json' },
                body: JSON.stringify({}),
            }).catch(() => null)

            if (syncResponse?.ok) {
                toast.success('文件系统数据源已启用，首次同步已提交')
            } else {
                toast.warning('文件系统数据源已启用，首次同步未启动，请在数据源列表重试')
            }
            onSuccess?.()
        } catch (error: any) {
            console.error('Error setting up filesystem connector:', error)
            toast.error(error.message || '配置文件系统连接失败')
        } finally {
            isSubmitting = false
        }
    }
</script>

<div class="space-y-4">
    <FilesystemConnectorForm
        bind:name
        bind:basePath
        bind:fileExtensions
        bind:excludePatterns
        bind:maxFileSizeMb
        disabled={isSubmitting} />

    <p class="text-muted-foreground text-xs">连接后自动启用，并尝试启动首次同步。</p>

    <!-- Actions -->
    <div class="flex justify-end gap-2 pt-4">
        <Button
            variant="outline"
            onclick={() => onCancel?.()}
            disabled={isSubmitting}
            class="cursor-pointer">
            取消
        </Button>
        <Button onclick={handleSubmit} disabled={isSubmitting} class="cursor-pointer">
            {isSubmitting ? '正在连接…' : '连接'}
        </Button>
    </div>
</div>
