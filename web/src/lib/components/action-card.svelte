<script lang="ts">
    import { Building2, ShieldCheck } from '@lucide/svelte'
    import { formatBusinessStatus } from '$lib/utils/action-card-protocol'

    type CardRow = { label: string; value: string }
    type CardButton = { id: string; label: string; disabled?: boolean }

    let {
        title, subtitle = '', rows, buttons, note = '', label = title,
        departmentName, status, badge, onaction,
    }: {
        title: string
        label?: string
        subtitle?: string
        rows: CardRow[]
        buttons: CardButton[]
        note?: string
        departmentName?: string
        status?: string | null
        badge?: string
        onaction: (id: string) => void
    } = $props()

    const businessStatus = $derived(formatBusinessStatus(status))
    const statusAccent = {
        green: 'bg-emerald-500', indigo: 'bg-indigo-500', amber: 'bg-amber-500',
        red: 'bg-rose-500', neutral: 'bg-border',
    }
</script>

<section class="border-border bg-card my-3 overflow-hidden rounded-xl border shadow-sm"
    aria-label={label} data-testid="generic-action-card">
    <div class={'h-[3px] ' + statusAccent[businessStatus.tone]} aria-hidden="true"></div>
    <header class="border-border bg-muted/35 flex flex-wrap items-start justify-between gap-3 border-b px-4 py-3">
        <div class="flex min-w-0 items-start gap-3">
            <div class="bg-primary/10 text-primary rounded-lg p-2"><Building2 class="size-4" /></div>
            <div class="min-w-0">
                {#if departmentName}<p class="text-muted-foreground text-xs">{departmentName}</p>{/if}
                <h3 class="text-foreground break-words font-semibold">{title}</h3>
                {#if subtitle}<p class="text-muted-foreground text-xs">{subtitle}</p>{/if}
            </div>
        </div>
        <div class="flex flex-wrap gap-1.5">
            {#if badge}
                <span class="bg-primary/10 text-primary inline-flex items-center gap-1 rounded-full px-2 py-1 text-xs">
                    <ShieldCheck class="size-3" />{badge}
                </span>
            {/if}
            {#if status}
                <span class={'rounded-full px-2 py-1 text-xs font-medium ' + businessStatus.className}>
                    {businessStatus.label}
                </span>
            {/if}
        </div>
    </header>
    <div class="space-y-3 px-4 py-3">
        <dl class="grid grid-cols-[minmax(4rem,auto)_minmax(0,1fr)] gap-x-4 gap-y-2 rounded-xl bg-muted/45 p-3 text-sm">
            {#each rows as row}
                <dt class="text-muted-foreground">{row.label}</dt>
                <dd class="text-foreground break-words">{row.value}</dd>
            {/each}
        </dl>
        {#if buttons.length > 0}
            <div class="border-border flex flex-wrap gap-2 border-t pt-3">
                {#each buttons as button (button.id)}
                    <button
                        type="button"
                        class={'rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ' +
                            (button.id === 'confirm' ? 'border-indigo-600 bg-indigo-600 text-white hover:bg-indigo-700'
                                : 'border-border bg-background text-foreground hover:bg-accent')}
                        disabled={button.disabled}
                        data-action={button.id}
                        onclick={() => onaction(button.id)}>
                        {button.label}
                    </button>
                {/each}
            </div>
        {/if}
        {#if note}<p class="bg-muted text-foreground rounded-md px-3 py-2 text-xs" role="status">{note}</p>{/if}
    </div>
</section>
