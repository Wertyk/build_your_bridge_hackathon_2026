import { FileText, Inbox, Layers, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from '@/components/ui/sidebar'
import { AppModeNotice } from '@/features/demo/AppModeNotice'

type Section = 'inbox' | 'batches' | 'passports'

const navigation: { id: Section; label: string; Icon: LucideIcon; href: string }[] = [
  { id: 'inbox', label: 'Inbox', Icon: Inbox, href: '/app/' },
  { id: 'batches', label: 'Batches', Icon: Layers, href: '/app/batches' },
  { id: 'passports', label: 'Passports', Icon: FileText, href: '/app/passports' },
]

export function AppShell({ children, current }: { children: ReactNode; current?: Section }) {
  return (
    <div className="flex min-h-svh flex-col lg:flex-row print:block print:min-h-0">
      <a href="#main-content" className="sr-only z-50 focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:rounded-md focus:border focus:bg-background focus:px-3 focus:py-2 print:hidden">
        Skip to content
      </a>
      <Sidebar className="shrink-0 bg-shell text-shell-foreground max-lg:grid max-lg:w-full max-lg:grid-cols-[1fr_auto] max-lg:items-center lg:sticky lg:top-0 lg:h-svh print:hidden">
        <SidebarHeader className="p-4 lg:px-6 lg:pt-6">
          <span className="font-heading text-lg leading-tight font-bold tracking-[-0.02em]">Countersign</span>
        </SidebarHeader>
        <SidebarContent className="overflow-visible px-3 max-lg:col-span-2 max-lg:pb-3 lg:px-4">
          <nav aria-label="Main navigation">
            <SidebarMenu className="gap-1 max-lg:flex-row max-lg:flex-wrap">
              {navigation.map(({ id, label, Icon, href }) => {
                const active = id === current
                return (
                  <SidebarMenuItem key={id}>
                    <SidebarMenuButton
                      isActive={active}
                      render={<a href={href} aria-current={active ? 'page' : undefined} />}
                    >
                      <Icon aria-hidden />
                      <span>{label}</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                )
              })}
            </SidebarMenu>
          </nav>
        </SidebarContent>
        <SidebarFooter className="p-4 text-xs text-shell-foreground/70 max-lg:col-start-2 max-lg:row-start-1 lg:border-t lg:border-sidebar-border lg:px-6">
          Stellar testnet · sandbox
        </SidebarFooter>
      </Sidebar>
      <SidebarInset id="main-content" tabIndex={-1} className="min-w-0 print:block">
        <AppModeNotice />
        {children}
      </SidebarInset>
    </div>
  )
}
