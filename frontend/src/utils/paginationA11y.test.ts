import { describe, expect, it } from 'vitest'
import { labelPageSizeSelect } from './paginationA11y'

/**
 * R14 回归：Element Plus 分页内置「每页条数」下拉没有可访问名。
 * 该工具在分页挂载后给内部 input 补 aria-label，需保证：
 *  - 命中时只补属性，不破坏原节点；
 *  - 结构缺失/传入空值时静默返回，不抛异常。
 */
function buildPagination() {
  const root = document.createElement('div')
  root.innerHTML = `
    <span class="el-pagination__sizes">
      <div class="el-select">
        <input class="el-select__input" role="combobox" />
      </div>
    </span>
  `
  return root
}

describe('labelPageSizeSelect', () => {
  it('为每页条数下拉补 aria-label', () => {
    const root = buildPagination()
    labelPageSizeSelect({ $el: root }, '每页条数')
    const input = root.querySelector<HTMLInputElement>('.el-select__input')
    expect(input?.getAttribute('aria-label')).toBe('每页条数')
    expect(input?.getAttribute('role')).toBe('combobox')
  })

  it('结构缺失时静默返回（不抛异常）', () => {
    const root = document.createElement('div')
    expect(() => labelPageSizeSelect({ $el: root }, '每页条数')).not.toThrow()
  })

  it('分页实例为空时静默返回', () => {
    expect(() => labelPageSizeSelect(null, '每页条数')).not.toThrow()
    expect(() => labelPageSizeSelect(undefined, '每页条数')).not.toThrow()
  })
})
