/**
 * R14 a11y：Element Plus 分页内置「每页条数」下拉缺少可访问名。
 *
 * 实测（Lighthouse aria/label）：`el-pagination` 的 layout 含 `sizes` 时，
 * 内部 `ElSelect` 渲染的 input[role=combobox] 既没有 aria-label，也没有
 * 关联 `<label>`；Element Plus 2.14 未暴露可传入该 select 的属性。
 * 这里在分页挂载后给内部 combobox 补 aria-label，并保留调用方原有行为。
 *
 * 边界：只改无障碍属性，不动值与事件；找不到节点时静默返回（不阻断渲染）。
 * 若未来 Element Plus 提供原生属性，应删除本函数并改用官方属性。
 */
export function labelPageSizeSelect(pagination: unknown, label: string): void {
  const root = (pagination as { $el?: HTMLElement } | null)?.$el
  if (!root) return
  const input = root.querySelector<HTMLInputElement>('.el-pagination__sizes .el-select__input')
  input?.setAttribute('aria-label', label)
}
