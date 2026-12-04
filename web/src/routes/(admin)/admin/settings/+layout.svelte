<script lang="ts">
    import * as Sidebar from '$lib/components/ui/sidebar'
    import SidebarNavigationClose from '$lib/components/sidebar-navigation-close.svelte'
    import type { Snippet } from 'svelte'
    import { page } from '$app/state'
    import {
        ArrowLeft,
        BadgeCheck,
        Plug,
        Cable,
        Users,
        Shield,
        Cpu,
        ArrowUpRight,
        Bot,
        Mail,
        FileText,
        Brain,
        Globe,
    } from '@lucide/svelte'
    import Button from '$lib/components/ui/button/button.svelte'
    import SidebarUserMenu from '$lib/components/sidebar-user-menu.svelte'
    import type { LayoutData } from './$types.js'

    interface Props {
        data: LayoutData
        children: Snippet
    }

    let { data, children }: Props = $props()

    function isCurrent(path: string) {
        return page.url.pathname === path || page.url.pathname.startsWith(path + '/')
    }
</script>

<Sidebar.Provider>
    <SidebarNavigationClose />
    <Sidebar.Root variant="floating" collapsible="offcanvas" class="h-svh shrink-0 border-r">
        <Sidebar.Header class="flex justify-start">
            <Button
                variant="ghost"
                href="/"
                class="text-muted-foreground flex w-fit cursor-pointer justify-start text-sm">
                <ArrowLeft class="h-4 w-4" />
                返回工作台
            </Button>
        </Sidebar.Header>
        <Sidebar.Content>
            <Sidebar.Group>
                <Sidebar.GroupLabel>系统管理</Sidebar.GroupLabel>
                <Sidebar.GroupContent>
                    <Sidebar.Menu>
                        <Sidebar.MenuItem>
                            <Sidebar.MenuButton
                                isActive={isCurrent('/admin/settings/integrations')}>
                                {#snippet child({ props })}
                                    <a href="/admin/settings/integrations" {...props}>
                                        <Cable class="h-4 w-4" />
                                        <span>数据源集成</span>
                                    </a>
                                {/snippet}
                            </Sidebar.MenuButton>
                        </Sidebar.MenuItem>
                        <Sidebar.MenuItem>
                            <Sidebar.MenuButton
                                isActive={isCurrent('/admin/settings/user-management')}>
                                {#snippet child({ props })}
                                    <a href="/admin/settings/user-management" {...props}>
                                        <Users class="h-4 w-4" />
                                        <span>用户管理</span>
                                    </a>
                                {/snippet}
                            </Sidebar.MenuButton>
                        </Sidebar.MenuItem>
                        <Sidebar.MenuItem>
                            <Sidebar.MenuButton
                                isActive={isCurrent('/admin/settings/authentication')}>
                                {#snippet child({ props })}
                                    <a href="/admin/settings/authentication" {...props}>
                                        <Shield class="h-4 w-4" />
                                        <span>登录认证</span>
                                    </a>
                                {/snippet}
                            </Sidebar.MenuButton>
                        </Sidebar.MenuItem>
                        <Sidebar.MenuItem>
                            <Sidebar.MenuButton
                                isActive={isCurrent('/admin/settings/llm')}>
                                {#snippet child({ props })}
                                    <a href="/admin/settings/llm" {...props}>
                                        <Cpu class="h-4 w-4" />
                                        <span>对话模型</span>
                                    </a>
                                {/snippet}
                            </Sidebar.MenuButton>
                        </Sidebar.MenuItem>
                        <Sidebar.MenuItem>
                            <Sidebar.MenuButton
                                isActive={isCurrent('/admin/settings/embeddings')}>
                                {#snippet child({ props })}
                                    <a href="/admin/settings/embeddings" {...props}>
                                        <ArrowUpRight class="h-4 w-4" />
                                        <span>向量模型</span>
                                    </a>
                                {/snippet}
                            </Sidebar.MenuButton>
                        </Sidebar.MenuItem>
                        <Sidebar.MenuItem>
                            <Sidebar.MenuButton
                                isActive={isCurrent('/admin/settings/email')}>
                                {#snippet child({ props })}
                                    <a href="/admin/settings/email" {...props}>
                                        <Mail class="h-4 w-4" />
                                        <span>邮件服务</span>
                                    </a>
                                {/snippet}
                            </Sidebar.MenuButton>
                        </Sidebar.MenuItem>
                        <Sidebar.MenuItem>
                            <Sidebar.MenuButton
                                isActive={isCurrent('/admin/settings/web-search')}>
                                {#snippet child({ props })}
                                    <a href="/admin/settings/web-search" {...props}>
                                        <Globe class="h-4 w-4" />
                                        <span>联网搜索</span>
                                    </a>
                                {/snippet}
                            </Sidebar.MenuButton>
                        </Sidebar.MenuItem>
                        {#if data.doclingEnabled}
                            <Sidebar.MenuItem>
                                <Sidebar.MenuButton
                                    isActive={isCurrent('/admin/settings/document-conversion')}>
                                    {#snippet child({ props })}
                                        <a href="/admin/settings/document-conversion" {...props}>
                                            <FileText class="h-4 w-4" />
                                            <span>文档解析</span>
                                        </a>
                                    {/snippet}
                                </Sidebar.MenuButton>
                            </Sidebar.MenuItem>
                        {/if}
                        {#if data.memoryEnabled}
                            <Sidebar.MenuItem>
                                <Sidebar.MenuButton
                                    isActive={isCurrent('/admin/settings/memory')}>
                                    {#snippet child({ props })}
                                        <a href="/admin/settings/memory" {...props}>
                                            <Brain class="h-4 w-4" />
                                            <span>记忆设置</span>
                                        </a>
                                    {/snippet}
                                </Sidebar.MenuButton>
                            </Sidebar.MenuItem>
                        {/if}
                        {#if data.agentsEnabled}
                            <Sidebar.MenuItem>
                                <Sidebar.MenuButton
                                    isActive={isCurrent('/admin/settings/agents')}>
                                    {#snippet child({ props })}
                                        <a href="/admin/settings/agents" {...props}>
                                            <Bot class="h-4 w-4" />
                                            <span>定时智能体</span>
                                        </a>
                                    {/snippet}
                                </Sidebar.MenuButton>
                            </Sidebar.MenuItem>
                        {/if}
                        <Sidebar.MenuItem>
                            <Sidebar.MenuButton isActive={isCurrent('/admin/settings/mcp')}>
                                {#snippet child({ props })}
                                    <a href="/admin/settings/mcp" {...props}>
                                        <Plug class="h-4 w-4" />
                                        <span>MCP 服务</span>
                                    </a>
                                {/snippet}
                            </Sidebar.MenuButton>
                        </Sidebar.MenuItem>
                        <Sidebar.MenuItem>
                            <Sidebar.MenuButton isActive={isCurrent('/admin/settings/hr-directory')}>
                                {#snippet child({ props })}
                                    <a href="/admin/settings/hr-directory" {...props}>
                                        <BadgeCheck class="h-4 w-4" />
                                        <span>HR 身份关联</span>
                                    </a>
                                {/snippet}
                            </Sidebar.MenuButton>
                        </Sidebar.MenuItem>
                    </Sidebar.Menu>
                </Sidebar.GroupContent>
            </Sidebar.Group>
        </Sidebar.Content>
        <Sidebar.Footer>
            <SidebarUserMenu
                email={data.user.email}
                isAdmin={data.user.role === 'admin'}
                memoryEnabled={data.memoryEnabled} />
        </Sidebar.Footer>
    </Sidebar.Root>

    <!-- Main content area -->
    <div class="flex max-h-[100svh] min-h-screen w-full flex-col">
        <header
            class="bg-background sticky top-0 z-50 flex h-14 items-center border-b px-4 md:hidden">
            <Sidebar.Trigger class="size-11 cursor-pointer" />
            <span class="ml-2 text-sm font-medium">系统设置</span>
        </header>
        <main class="min-h-0 flex-1 overflow-y-auto">
            {@render children()}
        </main>
    </div>
</Sidebar.Provider>
