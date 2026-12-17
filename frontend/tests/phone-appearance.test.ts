import { describe, expect, it } from 'vitest'
import { fitAppearanceMenu } from '../src/features/settings/appearanceControls'

const trigger = { top: 112, bottom: 156, right: 296, width: 270 }
const phone = { width: 320, height: 640, offsetLeft: 0, offsetTop: 0 }

describe('portalled appearance menus', () => {
  it('keeps the 320px CJK menu inside a narrow phone, clear of both edges', () => {
    expect(fitAppearanceMenu(trigger, 320, phone)).toEqual({
      left: 8, width: 304, top: 160, maxHeight: 472, transform: undefined,
    })
  })
  it('opens above a low trigger instead of placing choices under the keyboard', () => {
    const rect = { ...trigger, top: 357, bottom: 401 }
    const keyboard = { ...phone, height: 340, offsetTop: 96, offsetLeft: 20 }
    expect(fitAppearanceMenu(rect, 320, keyboard)).toEqual({
      left: 28, width: 304, top: 353, maxHeight: 249, transform: 'translateY(-100%)',
    })
  })
  it('preserves desktop end alignment and allows a menu wider than its trigger', () => {
    const desktop = { ...phone, width: 1440, height: 900 }
    expect(fitAppearanceMenu({ ...trigger, right: 800 }, 320, desktop)).toMatchObject({
      left: 480, width: 320, top: 160, transform: undefined,
    })
  })
})
