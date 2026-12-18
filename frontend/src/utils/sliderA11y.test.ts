import { describe, expect, it } from 'vitest'
import { labelSliderNumberInput } from './sliderA11y'

/**
 * R14 回归：el-slider 的 show-input 内部数字输入框无标签。
 */
function buildSlider() {
  const root = document.createElement('div')
  root.innerHTML = `
    <div class="el-input-number">
      <div class="el-input"><input class="el-input__inner" role="spinbutton" /></div>
    </div>
  `
  return root
}

describe('labelSliderNumberInput', () => {
  it('给滑块数字输入框补 aria-label', () => {
    const root = buildSlider()
    labelSliderNumberInput({ $el: root }, '训练集比例')
    const input = root.querySelector<HTMLInputElement>('.el-input-number input')
    expect(input?.getAttribute('aria-label')).toBe('训练集比例')
  })

  it('结构缺失或实例为空时静默返回', () => {
    expect(() => labelSliderNumberInput({ $el: document.createElement('div') }, 'x')).not.toThrow()
    expect(() => labelSliderNumberInput(null, 'x')).not.toThrow()
  })
})
