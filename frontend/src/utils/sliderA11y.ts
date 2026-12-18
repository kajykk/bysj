/**
 * R14 a11y：Element Plus `el-slider` 的 `show-input` 内部数字输入框缺少可访问名。
 *
 * 实测（Lighthouse label）：`el-slider` 的 aria-label 只作用于滑块手柄，
 * 由 show-input 渲染的 `ElInputNumber` 内部 input 无 label/aria-label，
 * Element Plus 2.14 未提供向该内部输入框透传标签的属性。
 * 这里在挂载后补 aria-label，只影响无障碍属性。
 */
export function labelSliderNumberInput(slider: unknown, label: string): void {
  const root = (slider as { $el?: HTMLElement } | null)?.$el
  if (!root) return
  root.querySelectorAll<HTMLInputElement>('.el-input-number input').forEach((input) => {
    input.setAttribute('aria-label', label)
  })
}
