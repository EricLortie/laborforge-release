import { describe, it, expect } from 'vitest'

import {
  buttonToken,
  tokenToDirection,
  isButtonPressed,
  stickDirection,
  gamepadLabel,
} from '../gamepad'

describe('gamepad token grammar', () => {
  it('maps standard button indices to tokens', () => {
    expect(buttonToken(0)).toBe('button:a')
    expect(buttonToken(4)).toBe('button:lb')
    expect(buttonToken(12)).toBe('button:dpad-up')
    expect(buttonToken(99)).toBeUndefined()
  })

  it('maps d-pad tokens to nav directions', () => {
    expect(tokenToDirection('button:dpad-up')).toBe('up')
    expect(tokenToDirection('button:dpad-right')).toBe('right')
    expect(tokenToDirection('button:a')).toBeUndefined()
  })

  it('detects pressed buttons (boolean or analog threshold)', () => {
    expect(isButtonPressed({ pressed: true, touched: true, value: 1 } as GamepadButton)).toBe(true)
    expect(isButtonPressed({ pressed: false, touched: true, value: 0.6 } as GamepadButton)).toBe(true)
    expect(isButtonPressed({ pressed: false, touched: false, value: 0.1 } as GamepadButton)).toBe(false)
    expect(isButtonPressed(undefined)).toBe(false)
  })

  it('resolves stick direction with a deadzone', () => {
    expect(stickDirection(0, 0)).toBeNull()
    expect(stickDirection(0.3, 0.3)).toBeNull() // inside deadzone
    expect(stickDirection(0.9, 0)).toBe('right')
    expect(stickDirection(-0.9, 0)).toBe('left')
    expect(stickDirection(0, 0.9)).toBe('down')
    expect(stickDirection(0, -0.9)).toBe('up')
  })

  it('produces readable labels', () => {
    expect(gamepadLabel('button:lb')).toBe('LB')
    expect(gamepadLabel('button:dpad-up')).toBe('D-pad ↑')
    expect(gamepadLabel('button:a')).toBe('A')
  })
})
