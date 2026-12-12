import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  createHashHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Link,
  Outlet,
  RouterProvider,
  useRouterState,
} from '@tanstack/react-router'
import {
  Activity,
  Cable,
  ChartNoAxesColumnIncreasing,
  ChevronDown,
  ChevronRight,
  LayoutDashboard,
  Menu,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
} from 'lucide-react'
import { Popover } from 'radix-ui'
import { type ReactNode, useContext, useEffect, useMemo, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { type Device, useDashboard, useDevices } from './api'
import DeviceEditor from './components/DeviceEditor'
import { DeviceContext } from './components/DeviceIdentity'
import {
  Button,
  MobileSidebar,
  Separator,
  Sidebar,
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from './components/ui'
import { time } from './device-format'
import { listenForDeviceChanges } from './device-sync'
import { useRefresh } from './preferences'
import Devices from './views/Devices'
import Links, { ProbeAction } from './views/Links'
import Overview from './views/Overview'
import SettingsPage from './views/Settings'
import Traffic from './views/Traffic'
import './theme.css'

const pages = [
  { path: '/', label: '总览', title: '网络总览', icon: LayoutDashboard },
  { path: '/devices', label: '子网设备', title: '子网设备', icon: Network },
  {
    path: '/traffic',
    label: '流量统计',
    title: '流量统计',
    icon: ChartNoAxesColumnIncreasing,
  },
  { path: '/links', label: '链路与主机', title: '链路与主机', icon: Cable },
  { path: '/settings', label: '设置', title: '设置', icon: Settings },
] as const

function Tip({ label, children, active }: { label: string; children: ReactNode; active: boolean }) {
  return active ? (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  ) : (
    children
  )
}
function OpenEditor({ device, close }: { device: Device; close: () => void }) {
  const latest = useContext(DeviceContext).devices.get(device.device_id)
  return <DeviceEditor device={latest ?? device} onClose={close} />
}
function useSamplingStatus({ data, dataUpdatedAt, isError, isPaused }: ReturnType<typeof useDashboard>) {
  const refresh = useRefresh()
  const updated = time(dataUpdatedAt / 1000)
  const detail = [
    refresh ? `页面每 ${refresh} 秒刷新` : '自动刷新已暂停',
    data && `主机每 ${data.poll_seconds} 秒采样`,
    data && `最近采样 ${time(data.sampled_at)}`,
  ]
    .filter(Boolean)
    .join('，')
  let state = '采样正常'
  let color = 'bg-emerald-500'
  if (!refresh || isPaused) {
    state = refresh ? '网络离线' : '刷新已暂停'
    color = 'bg-muted-foreground'
  } else if (isError) {
    state = '刷新失败'
    color = 'bg-destructive'
  } else if (!data?.sampled_at || !data.timeline.length) {
    state = '等待采样'
    color = 'bg-muted-foreground'
  } else if (dataUpdatedAt - data.sampled_at * 1000 > 45000) {
    state = '采样异常'
    color = 'bg-amber-500'
  } else if (!data.connections_ok) {
    state = 'Mihomo 未连接'
    color = 'bg-amber-500'
  }
  return { state, color, updated, detail }
}
function Layout() {
  const [collapsed, collapse] = useState(() => localStorage.getItem('lanpulse-sidebar') === 'small')
  const [mobile, setMobile] = useState(false)
  const [device, edit] = useState<Device | null>(null)
  const inventory = useDevices().data
  const directory = useMemo(
    () => ({
      edit,
      devices: new Map(
        [...(inventory?.devices ?? []), ...(inventory?.remote_devices ?? [])].map((d) => [d.device_id, d]),
      ),
    }),
    [inventory],
  )
  const path = useRouterState({ select: (s) => s.location.pathname })
  const page = pages.find((item) => item.path === path) ?? pages[0]
  const dashboard = useDashboard()
  const status = useSamplingStatus(dashboard)
  useEffect(() => {
    document.title = `${page.title} - LanPulse`
    window.scrollTo(0, 0)
  }, [page])
  function nav(compact: boolean, mobileNav = false) {
    const navClass =
      'flex min-h-10 items-center rounded-lg text-sm transition-colors hover:bg-muted hover:text-foreground ' +
      (compact ? 'justify-center' : 'gap-3 px-3')
    return (
      <>
        <div
          className={`flex h-topbar shrink-0 items-center border-b ${compact ? 'justify-center' : 'gap-2 px-4'}`}
        >
          {!compact && (
            <>
              <Activity aria-hidden className="size-[18px] shrink-0 text-primary" />
              <span className="text-base font-semibold tracking-tight">LanPulse</span>
            </>
          )}
          {!mobileNav && (
            <Tip active={compact} label="展开侧栏">
              <Button
                size="icon-sm"
                variant="ghost"
                aria-label={compact ? '展开侧栏' : '收起侧栏'}
                className={compact ? 'group' : 'ml-auto'}
                onClick={() => {
                  collapse(!compact)
                  localStorage.setItem('lanpulse-sidebar', compact ? 'full' : 'small')
                }}
              >
                {compact ? (
                  <>
                    <Activity className="text-primary group-hover:hidden group-focus-visible:hidden" />
                    <PanelLeftOpen className="hidden group-hover:block group-focus-visible:block" />
                  </>
                ) : (
                  <PanelLeftClose />
                )}
              </Button>
            </Tip>
          )}
        </div>
        <nav
          aria-label="主导航"
          className={`flex min-h-0 flex-col gap-1.5 overflow-y-auto py-4 ${compact ? 'px-2' : 'px-3'}`}
        >
          {pages
            .filter((p) => p.path !== '/settings')
            .map(({ path: to, label, icon: Icon }) => (
              <Tip key={to} active={compact} label={label}>
                <Link
                  to={to}
                  aria-label={label}
                  aria-current={to === path ? 'page' : undefined}
                  onClick={() => setMobile(false)}
                  className={
                    navClass +
                    (to === path
                      ? ' bg-accent font-semibold text-accent-foreground'
                      : ' text-muted-foreground')
                  }
                >
                  <Icon className="size-[18px]" />
                  {!compact && label}
                </Link>
              </Tip>
            ))}
        </nav>
        <div className="mt-auto" />
        <Separator />
        <footer
          className={`flex min-h-16 shrink-0 items-center justify-between ${compact ? 'px-1.5' : 'px-4'}`}
        >
          <Tip active label={compact ? `${status.state}，上次刷新 ${status.updated}` : status.detail}>
            <span data-slot="sampling-status" className="flex items-center gap-2 py-2 text-xs">
              <span
                aria-hidden
                className={`size-2 shrink-0 rounded-full ${compact ? 'mx-1' : ''} ${status.color}`}
              />
              <span className={compact ? 'sr-only' : 'grid gap-1'}>
                <span className="font-medium">{status.state}</span>
                <span className="text-muted-foreground">
                  上次刷新 <time>{status.updated}</time>
                </span>
              </span>
            </span>
          </Tip>
          <Tip active label="设置">
            <Link
              aria-label="设置"
              to="/settings"
              aria-current={path === '/settings' ? 'page' : undefined}
              onClick={() => setMobile(false)}
              className={
                'grid size-8 place-items-center rounded-lg hover:bg-muted ' +
                (path === '/settings' ? 'bg-accent text-primary' : 'text-muted-foreground')
              }
            >
              <Settings className="size-[18px]" />
            </Link>
          </Tip>
        </footer>
      </>
    )
  }
  return (
    <DeviceContext.Provider value={directory}>
      <Sidebar collapsed={collapsed}>{nav(collapsed)}</Sidebar>
      <MobileSidebar open={mobile} onOpenChange={setMobile}>
        {nav(false, true)}
      </MobileSidebar>
      <div className={`min-h-dvh min-w-0 ${collapsed ? 'lg:pl-16' : 'lg:pl-56'}`}>
        <header className="sticky top-0 z-20 h-topbar border-b bg-card/95 backdrop-blur">
          <div className="mx-auto flex h-full max-w-[1550px] items-center gap-1.5 px-4 sm:gap-3 sm:px-7">
            <Button
              size="icon-sm"
              variant="ghost"
              aria-label="打开导航"
              className="lg:hidden"
              onClick={() => setMobile(true)}
            >
              <Menu />
            </Button>
            <nav aria-label="面包屑" className="-ml-1 flex items-center gap-1 sm:gap-2">
              {path !== '/' && (
                <>
                  <Link
                    to="/"
                    className="inline-flex h-8 items-center rounded px-1 text-sm text-muted-foreground hover:bg-muted hover:text-foreground"
                  >
                    网络总览
                  </Link>
                  <ChevronRight aria-hidden className="size-4 text-muted-foreground" />
                </>
              )}
              <Popover.Root key={path}>
                <h1 aria-label={page.title} className="flex text-sm font-semibold">
                  <Popover.Trigger asChild>
                    <button
                      type="button"
                      aria-label={`切换页面，当前为${page.title}`}
                      className="inline-flex h-8 items-center gap-1 rounded px-1 hover:bg-muted"
                    >
                      {page.title}
                      <ChevronDown aria-hidden className="size-3.5 text-muted-foreground" />
                    </button>
                  </Popover.Trigger>
                </h1>
                <Popover.Portal>
                  <Popover.Content
                    align="start"
                    sideOffset={6}
                    className="z-50 min-w-40 rounded-xl border bg-popover p-1.5 shadow-lg"
                  >
                    <nav aria-label="页面切换">
                      {pages.map(({ path: to, title, icon: Icon }) => (
                        <Popover.Close asChild key={to}>
                          <Link
                            to={to}
                            aria-current={to === path ? 'page' : undefined}
                            className={
                              'flex items-center gap-2 rounded-md px-3 py-2 text-sm hover:bg-muted ' +
                              (to === path ? 'bg-accent text-accent-foreground' : '')
                            }
                          >
                            <Icon className="size-4" />
                            {title}
                          </Link>
                        </Popover.Close>
                      ))}
                    </nav>
                  </Popover.Content>
                </Popover.Portal>
              </Popover.Root>
            </nav>
            {path === '/links' && dashboard.data && <ProbeAction data={dashboard.data} />}
          </div>
        </header>
        <main className="mx-auto max-w-[1550px] px-4 pt-4 pb-8 sm:px-7 sm:pt-5">
          <Outlet />
        </main>
      </div>
      {device && <OpenEditor key={device.device_id} device={device} close={() => edit(null)} />}
    </DeviceContext.Provider>
  )
}
function OverviewRoute() {
  const onEdit = useContext(DeviceContext).edit
  return <Overview onEdit={onEdit} />
}
function DevicesRoute() {
  const onEdit = useContext(DeviceContext).edit
  return <Devices onEdit={onEdit} />
}
const rootRoute = createRootRoute({
  component: Layout,
  notFoundComponent: () => (
    <Link to="/" className="text-primary">
      返回网络总览
    </Link>
  ),
})
const tree = rootRoute.addChildren([
  createRoute({ getParentRoute: () => rootRoute, path: '/', component: OverviewRoute }),
  createRoute({ getParentRoute: () => rootRoute, path: '/devices', component: DevicesRoute }),
  createRoute({ getParentRoute: () => rootRoute, path: '/traffic', component: Traffic }),
  createRoute({ getParentRoute: () => rootRoute, path: '/links', component: Links }),
  createRoute({ getParentRoute: () => rootRoute, path: '/settings', component: SettingsPage }),
])
const router = createRouter({ routeTree: tree, history: createHashHistory() })
declare module '@tanstack/react-router' {
  interface Register {
    router: typeof router
  }
}
const client = new QueryClient({
  defaultOptions: {
    queries: { refetchIntervalInBackground: false, retry: 1, staleTime: 1800 },
    mutations: { retry: false },
  },
})
listenForDeviceChanges(client)
const root = document.getElementById('root')
if (!root) throw new Error('Missing application root')
createRoot(root).render(
  <QueryClientProvider client={client}>
    <TooltipProvider>
      <RouterProvider router={router} />
    </TooltipProvider>
  </QueryClientProvider>,
)
