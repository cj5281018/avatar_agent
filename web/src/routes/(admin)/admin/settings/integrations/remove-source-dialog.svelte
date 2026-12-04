<script lang="ts">
    import * as AlertDialog from '$lib/components/ui/alert-dialog'
    import { Button } from '$lib/components/ui/button'
    import { Loader2 } from '@lucide/svelte'
    import { goto } from '$app/navigation'
    import { toast } from 'svelte-sonner'

    let {
        open = $bindable(false),
        sourceId,
        sourceName,
    }: {
        open: boolean
        sourceId: string
        sourceName: string
    } = $props()

    let isRemoving = $state(false)

    async function handleRemove() {
        isRemoving = true
        try {
            const response = await fetch(`/api/sources/${sourceId}`, {
                method: 'DELETE',
            })

            if (!response.ok) {
                const data = await response.json().catch(() => null)
                throw new Error(data?.message || '删除数据源失败')
            }

            toast.success(`${sourceName} has been removed`)
            open = false
            goto('/admin/settings/integrations')
        } catch (err) {
            toast.error(err instanceof Error ? err.message : '删除数据源失败')
        } finally {
            isRemoving = false
        }
    }
</script>

<AlertDialog.Root bind:open>
    <AlertDialog.Content>
        <AlertDialog.Header>
            <AlertDialog.Title>Remove {sourceName}?</AlertDialog.Title>
            <AlertDialog.Description>
                将永久删除此连接及关联的同步数据，包括文档、搜索索引条目和同步记录。此操作无法撤销。
            </AlertDialog.Description>
        </AlertDialog.Header>
        <AlertDialog.Footer>
            <AlertDialog.Cancel disabled={isRemoving} class="cursor-pointer"
                >取消</AlertDialog.Cancel>
            <Button
                variant="destructive"
                class="cursor-pointer"
                onclick={handleRemove}
                disabled={isRemoving}>
                {#if isRemoving}
                    <Loader2 class="mr-2 h-4 w-4 animate-spin" />
                {/if}
                移除
            </Button>
        </AlertDialog.Footer>
    </AlertDialog.Content>
</AlertDialog.Root>
