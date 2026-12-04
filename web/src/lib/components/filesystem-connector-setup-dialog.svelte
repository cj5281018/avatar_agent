<script lang="ts">
    import * as Dialog from '$lib/components/ui/dialog'
    import FilesystemConnectorSetup from '$lib/components/filesystem-connector-setup.svelte'

    interface Props {
        open: boolean
        onSuccess?: () => void
        onCancel?: () => void
    }

    let { open = false, onSuccess, onCancel }: Props = $props()

    function handleSuccess() {
        open = false
        if (onSuccess) {
            onSuccess()
        }
    }

    function handleCancel() {
        if (onCancel) {
            onCancel()
        }
    }
</script>

<Dialog.Root {open} onOpenChange={(o) => !o && handleCancel()}>
    <Dialog.Content class="max-w-2xl">
        <Dialog.Header>
            <Dialog.Title>连接本地目录</Dialog.Title>
            <Dialog.Description>
                选择要建立索引的本地目录，接入后即可搜索其中的文件。
            </Dialog.Description>
        </Dialog.Header>

        <FilesystemConnectorSetup onSuccess={handleSuccess} onCancel={handleCancel} />
    </Dialog.Content>
</Dialog.Root>
