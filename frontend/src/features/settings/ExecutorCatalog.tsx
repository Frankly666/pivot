/** Catalog Drawer: Multica CompactRuntimeRow chrome; portal to document.body (in-viewport). */
import { Alert, Button, Drawer, ScrollArea, Text } from '@mantine/core'
import ExecutorAgentIcon from './ExecutorAgentIcon'
import { CATALOG_GROUPS, EXECUTOR_CATALOG, type ExecutorCatalogEntry } from './executorCatalog'

interface Props {
  readonly opened: boolean
  readonly added: readonly string[]
  readonly onClose: () => void
  readonly onJoin: (entry: ExecutorCatalogEntry) => void
  readonly onSelect: (id: string) => void
}

export default function ExecutorCatalog({ opened, added, onClose, onJoin, onSelect }: Props) {
  return (
    <Drawer
      opened={opened}
      onClose={onClose}
      title="选择其他工具类"
      className="worker-catalog settings-exec-catalog"
      position="right"
      size={440}
      withinPortal
      portalProps={{ target: typeof document !== 'undefined' ? document.body : undefined }}
      zIndex={400}
      closeButtonProps={{ 'aria-label': '关闭目录' }}
      transitionProps={{ duration: 0 }}
      trapFocus={false}
      lockScroll={false}
      withCloseButton
    >
      <ScrollArea.Autosize mah="calc(100dvh - 72px)" type="auto" aria-label="工具类目录">
        {CATALOG_GROUPS.map((group) => (
          <section className="worker-catalog__group settings-exec-catalog__group" key={group.key} aria-label={group.label}>
            <Text className="worker-catalog__group-title settings-exec-catalog__group-title" size="xs" c="dimmed">{group.label}</Text>
            {EXECUTOR_CATALOG.filter((entry) => entry.group === group.key).map((entry) => {
              const isAdded = added.includes(entry.id)
              const isSoon = group.key === 'magpie-soon'
              return (
                <div
                  className={`worker-catalog-row settings-exec-catalog__row${isSoon ? ' is-soon' : ''}${isAdded ? ' is-added' : ''}`}
                  key={entry.id}
                  data-class={entry.id}
                  role="button"
                  aria-pressed={isAdded}
                >
                  <ExecutorAgentIcon executorClass={entry.iconKey} size={20} className="worker-mark-20" />
                  <span className="worker-catalog-row__text settings-exec-catalog__row-text">
                    <b>{entry.label}</b>
                    <span>{isSoon ? 'worker 适配准备中' : (isAdded ? '已加入' : '可接入 worker')}</span>
                  </span>
                  {isSoon ? (
                    <Button variant="default" size="xs" disabled>即将支持</Button>
                  ) : isAdded ? (
                    <Button variant="subtle" size="xs" onClick={() => { onSelect(entry.id); onClose() }}>查看</Button>
                  ) : (
                    <Button variant="light" size="xs" onClick={() => onJoin(entry)}>加入</Button>
                  )}
                </div>
              )
            })}
          </section>
        ))}
        <Alert color="gray" variant="light" className="worker-catalog__note settings-exec-catalog__note">
          加入后可用「一键配置本机」写入 Magpie 并登记 worker；「即将支持」的类不会登记 worker。
        </Alert>
      </ScrollArea.Autosize>
    </Drawer>
  )
}
